"""v2-L9: fills -> trades, history load, broker reconcile (no stale positions), calls taken or not, paper score."""

import pytest

import test_v2_l9_helpers as h
from woden_data.ledger import calls, fills, history, trades


def _sync(conn, txs, positions=None, asof="2026-11-23T20:00:00-06:00"):
    new_fills, new_flows, notes = fills.parse_transactions(txs)
    fills.store_fills(conn, new_fills, new_flows)
    history.mark_superseded(conn)
    trades.rebuild(conn)
    if positions is not None:
        trades.apply_portfolio(conn, positions, asof)
    return notes


def _trade(conn, ikey):
    return conn.execute("SELECT * FROM trades WHERE ikey = ? ORDER BY id", (ikey,)).fetchall()


def test_entries_open_add_cut_close_and_pnl_net_of_fees(tmp_path):
    conn = h.new_db(tmp_path)
    _sync(conn, [
        h.stock_tx("1", "2026-11-02", "Bought", 10, 25.0),
        h.stock_tx("2", "2026-11-03", "Bought", 10, 26.0, fee=1.0),
        h.stock_tx("3", "2026-11-05", "Sold", 5, 28.0),
        h.stock_tx("4", "2026-11-09", "Sold", 15, 30.0, fee=2.0),
        h.ach_tx("5", "2026-11-04", 300.0),
    ])
    (t,) = _trade(conn, "GME")
    events = [e["kind"] for e in conn.execute("SELECT kind FROM trade_events WHERE trade_id = ? ORDER BY seq", (t["id"],))]
    assert events == ["open", "add", "cut", "close"]  # decision 2: one buy, then add, cut or close
    assert t["status"] == "closed" and t["cost"] == 511.0 and t["proceeds"] == 140.0 + 448.0
    assert t["pnl"] == 77.0 and t["pnl_known"] == 1  # 588 - 511, net of both fees
    assert conn.execute("SELECT amount FROM flows").fetchone()[0] == 300.0
    assert conn.execute("SELECT COUNT(*) FROM exits").fetchone()[0] == 2  # the cut and the close


def test_sell_with_no_known_buy_is_an_orphan_with_missing_pnl_never_zero(tmp_path):
    conn = h.new_db(tmp_path)
    _sync(conn, [h.opt_tx("1", "2026-11-02", "Sold To Close", 1, 0.84), h.opt_tx("2", "2026-11-02", "Sold To Close", 4, 0.84)])
    (t,) = _trade(conn, "GME 2027-01-15 C 30")  # two sells of one day are one orphan row
    assert t["pnl_known"] == 0 and t["pnl"] is None and t["cost"] is None
    assert "MISSING" in t["note"]
    assert conn.execute("SELECT qty FROM exits").fetchone()[0] == 5


def test_history_loads_the_7_past_trades_and_the_broker_fill_wins(tmp_path):
    conn = h.new_db(tmp_path)
    counts = history.load_history(conn, history.read_history(h.make_woden_db(tmp_path / "woden.db")))
    trades.rebuild(conn)
    assert counts["trades"] == 7 and counts["plays"] == 2 and counts["marks_new"] == 1  # the DROP play is not a call
    rows = conn.execute("SELECT * FROM trades ORDER BY id").fetchall()
    assert len(rows) == 7 and {r["origin"] for r in rows} == {"pre-rebuild"}
    assert round(sum(r["pnl"] for r in rows), 2) == -675.0
    # the broker list has the EQNR round trip (net of fees): it replaces the two synthetic fills
    _sync(conn, [h.opt_tx("9", "2026-10-26", "Bought To Open", 1, 1.45, "EQNR", "CALL", 50.0, (26, 11, 20), fee=0.51),
                 h.opt_tx("10", "2026-10-28", "Sold To Close", 1, 0.9, "EQNR", "CALL", 50.0, (26, 11, 20), fee=0.52)])
    (eqnr,) = _trade(conn, "EQNR 2026-11-20 C 50")
    assert eqnr["origin"] == "broker" and eqnr["pnl"] == -56.03
    assert conn.execute("SELECT COUNT(*) FROM trades").fetchone()[0] == 7  # still 7: no double count
    history.load_history(conn, history.read_history(tmp_path / "woden.db"))  # a second load adds nothing
    trades.rebuild(conn)
    assert conn.execute("SELECT COUNT(*) FROM trades").fetchone()[0] == 7


def test_only_real_holdings_stale_row_is_not_held_and_missing_buy_is_added(tmp_path):
    conn = h.new_db(tmp_path)
    shares = {"positionId": 1, "positionType": "LONG", "quantity": 20, "pricePaid": 25.835, "totalCost": 516.7, "marketValue": 546.0,
              "dateAcquired": h.ms("2026-11-16"), "Product": {"symbol": "GME", "securityType": "EQ"}}
    call = {"positionId": 2, "positionType": "LONG", "quantity": 4, "pricePaid": 1.58, "totalCost": 634.05, "marketValue": 584.0,
            "osiKey": "GME---270115C00030000", "dateAcquired": h.ms("2026-11-19"), "Product": {"symbol": "GME", "securityType": "OPTN"}}
    # the ledger thinks AMZN is open (a buy and no sell), the broker does not hold it
    _sync(conn, [h.stock_tx("1", "2026-11-10", "Bought", 3, 200.0, "AMZN")], [shares, call])
    amzn = _trade(conn, "AMZN")[0]
    assert amzn["status"] == "not_held" and "stale" in amzn["note"]
    gme = _trade(conn, "GME")[0]  # not in the fills: added from the portfolio
    assert gme["status"] == "open" and gme["qty_open"] == 20 and gme["mark_value"] == 546.0 and gme["mark_px"] == 27.3
    opt = _trade(conn, "GME 2027-01-15 C 30")[0]
    assert opt["status"] == "open" and opt["mark_px"] == 1.46  # 584 / (4 x 100)
    # a second sync keeps the same state (the snapshot is applied after each rebuild)
    trades.rebuild(conn)
    assert _trade(conn, "AMZN")[0]["status"] == "not_held"


def test_calls_taken_or_not_and_levels_must_sit_on_the_right_side(tmp_path):
    conn = h.new_db(tmp_path)
    taken, _ = calls.add_call(conn, "GME", "buy", "shares", made_date="2026-11-14", entry_px=25.8, target=32.0, cut=23.0, size_usd=500, ref="a")
    untaken, warns = calls.add_call(conn, "XOM", "put", "option", made_date="2026-11-14", entry_px=157.0, cut=165.0, ref="b")
    assert any("target is MISSING" in w for w in warns)
    again, note = calls.add_call(conn, "XOM", "put", "option", made_date="2026-11-14", ref="b")
    assert again == untaken and "exists already" in note[0]
    for bad in ({"cut": 27.0}, {"target": 20.0}):  # a long call needs cut < entry < target; the option cut is a stock level too
        with pytest.raises(ValueError):
            calls.add_call(conn, "GME", "call", "option", entry_px=25.8, **bad)
    with pytest.raises(ValueError):
        calls.add_call(conn, "GME", "put", "shares")
    _sync(conn, [h.stock_tx("1", "2026-11-16", "Bought", 20, 25.835, "GME")])
    link = trades.link_calls(conn)
    assert link == {"taken": 1, "untaken": 1}
    assert conn.execute("SELECT taken, trade_id FROM calls WHERE id = ?", (taken,)).fetchone()["taken"] == 1
    assert conn.execute("SELECT taken FROM calls WHERE id = ?", (untaken,)).fetchone()["taken"] == 0  # a paper trade


def test_paper_score_cut_target_gap_and_same_day_touch(tmp_path):
    base = {"symbol": "ABC", "side": "buy", "vehicle": "shares", "made_date": "2026-11-02", "entry_px": 100.0, "target": 110.0, "cut": 95.0, "size_usd": 1000.0}

    def score(rows, **over):
        return calls.paper_result({**base, **over}, h.closes_of({"ABC": rows, "PUT": rows}))

    rise = [{"date": d, "open": 100 + i, "high": 101 + i, "low": 99 + i, "close": 100 + i} for i, d in enumerate(h.weekdays_from("2026-11-03", 4))]
    assert score(rise)["status"] == "open" and score(rise)["pct"] == 3.0  # last close 103
    hit = rise + [{"date": "2026-11-09", "open": 104, "high": 112, "low": 103, "close": 111}]
    r = score(hit)
    assert (r["status"], r["exit"], r["pct"], r["dollars"]) == ("target", 110.0, 10.0, 100.0)
    gap = rise + [{"date": "2026-11-09", "open": 90, "high": 91, "low": 88, "close": 89}]
    assert score(gap)["exit"] == 90 and score(gap)["status"] == "cut"  # a gap through the cut fills at the open
    both = rise + [{"date": "2026-11-09", "open": 100, "high": 115, "low": 90, "close": 100}]
    assert score(both)["status"] == "cut"  # worse case first
    down = [{"date": "2026-11-03", "open": 100, "high": 101, "low": 94, "close": 96}]
    assert score(down, side="put", vehicle="option", entry_px=100.0, target=90.0, cut=105.0)["pct"] == 4.0  # stock fell 4%: the put idea is up
    opt = score(hit, vehicle="option")
    assert opt["dollars"] == "MISSING" and "stock level" in opt["basis"]  # no option marks: no invented dollars
    assert score(rise, entry_px=None)["status"] == "no_entry"
