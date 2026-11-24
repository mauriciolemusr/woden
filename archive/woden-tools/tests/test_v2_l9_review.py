"""v2-L9: cut review (saved or missed, with dollars), account vs SPY hand check, weekly review, lessons, scale, no order path."""

import json
import re
import time
from pathlib import Path

import pytest

import test_v2_l9_helpers as h
from woden_data import cli
from woden_data.ledger import calls, exits, fills, history, review, shadow, trades


def _load(conn, txs):
    new_fills, new_flows, _ = fills.parse_transactions(txs)
    fills.store_fills(conn, new_fills, new_flows)
    trades.rebuild(conn)


def test_test_cut_shows_saved_or_missed_with_dollars(tmp_path):
    conn = h.new_db(tmp_path)
    # AAA: 10 shares bought at 25, cut at 24 on 11/05. BBB: same, then the stock comes back. CCC: a small bounce under the entry.
    txs = []
    for i, sym in enumerate(("AAA", "BBB", "CCC")):
        txs += [h.stock_tx(f"b{i}", "2026-11-02", "Bought", 10, 25.0, sym), h.stock_tx(f"s{i}", "2026-11-05", "Sold", 10, 24.0, sym)]
    _load(conn, txs)
    table = {"AAA": h.bars_of("2026-11-06", [23.5, 23, 22.5, 22.2, 22.0, 21.5, 21, 21, 20.5, 20.0]),  # keeps falling
             "BBB": h.bars_of("2026-11-06", [24.5, 25, 25.5, 26, 26.0, 26.5, 27, 27, 27.5, 28.0]),  # back above the entry 25
             "CCC": h.bars_of("2026-11-06", [24.2, 24.3, 24.4, 24.5, 24.5, 24.4, 24.3, 24.2, 24.2, 24.1])}  # up, still under 25
    stats = exits.run_follow(conn, h.closes_of(table))
    assert stats["stored"] == 6 and stats["pending"] == 3  # 5 and 10 sessions done, 20 pending
    by = {r["symbol"]: r for r in exits.exit_rows(conn)}
    aaa, bbb, ccc = (by[s]["follow"] for s in ("AAA", "BBB", "CCC"))
    assert (aaa["5"]["verdict"], aaa["5"]["dollars"]) == ("saved", 20.0)  # 24 -> 22.0 on 10 shares
    assert (bbb["5"]["verdict"], bbb["5"]["dollars"]) == ("missed", 20.0)  # 24 -> 26.0, past the entry 25
    assert (ccc["5"]["verdict"], ccc["5"]["dollars"]) == ("rebound", 5.0)  # 24 -> 24.5, entry not regained
    assert aaa["20"] == {"status": "pending"}
    assert by["AAA"]["under_source"] == "broker fill price"


def test_option_cut_uses_the_stock_dollars_only_with_a_delta_and_target_and_hold_rows(tmp_path):
    conn = h.new_db(tmp_path)
    _load(conn, [h.opt_tx("1", "2026-11-02", "Bought To Open", 2, 3.0, "AAA", "CALL", 30.0), h.opt_tx("2", "2026-11-05", "Sold To Close", 2, 1.0, "AAA", "CALL", 30.0),
                 h.stock_tx("3", "2026-11-02", "Bought", 10, 25.0, "BBB")])
    table = {"AAA": h.bars_of("2026-11-02", [28, 28.5, 29, 29.5, 29.5, 29.0, 28.5, 27, 27, 27, 27]), "BBB": h.bars_of("2026-11-02", [25] * 12)}
    prices = h.closes_of(table)
    exits.run_follow(conn, prices)
    row = next(r for r in exits.exit_rows(conn) if r["symbol"] == "AAA")
    five = row["follow"]["5"]  # stock 29.5 at exit (11/05 close), 27 five sessions later
    assert five["verdict"] == "saved" and five["dollars"] == "MISSING" and five["stock_move_dollars"] == 100 * 2 * 2.5  # an upper bound, shown apart
    exits.set_exit(conn, row["exit_id"], reason="cut", woden_call="cut at the level", delta=0.4)
    assert next(r for r in exits.exit_rows(conn) if r["symbol"] == "AAA")["follow"]["5"]["dollars"] == 200.0  # 500 x 0.4
    # a hold past the cut level and a target exit use their own verdict names
    exits.log_hold_past_cut(conn, "BBB", "2026-11-04", 24.0, 24.5, "hold: new fact since entry")
    exits.run_follow(conn, prices)
    hold = next(r for r in exits.exit_rows(conn) if r["exit_kind"] == "held_past_cut")
    assert hold["follow"]["5"]["verdict"] == "hold_paid" and hold["follow"]["5"]["dollars"] == 10.0  # 24 -> 25 on 10 shares
    assert exits.verdict({"direction": 1, "under_px": 20.0, "qty": 10, "mult": 1, "kind": "EQ", "exit_kind": "close", "reason": "target"}, 25.0)["verdict"] == "kept_going"
    with pytest.raises(ValueError):
        exits.set_exit(conn, row["exit_id"], reason="because")


def test_account_vs_spy_line_matches_a_hand_check():
    marks = [("2026-11-02", 1000.0), ("2026-11-03", 1100.0), ("2026-11-04", 2150.0), ("2026-11-05", 2100.0)]
    flows = [("2026-11-04", 1000.0)]
    spy = h.closes_of({"SPY": [{"date": d, "open": c, "high": c, "low": c, "close": c} for d, c in
                               zip(("2026-11-02", "2026-11-03", "2026-11-04", "2026-11-05"), (100.0, 102.0, 101.0, 103.0))]})
    r = shadow.compute(marks, flows, spy, "2026-11-02", "2026-11-05")
    # hand: day returns 1100/1000, (2150-1000)/1100, 2100/2150 -> 1.1 x 1.045454.. x 0.976744.. = 1.123256 -> +12.33%
    assert r["account_return_pct"] == 12.33 and r["account_gain"] == 100.0 and r["deposits"] == 1000.0
    # shadow: 1000/100 + 1000/101 = 19.90099 SPY shares x 103 = 2049.80; gain 2049.80 - 1000 - 1000 = 49.80; SPY +3.00%
    assert r["spy_return_pct"] == 3.0 and r["shadow_value"] == 2049.8 and r["shadow_gain"] == 49.8 and r["ahead_points"] == 9.33
    assert r["line"].endswith("ahead of SPY by 9.33 points") and "$+100.00 without $1,000.00 deposits" in r["line"]
    spans = shadow.periods(marks + [("2026-11-10", 2200.0)])
    assert spans["since_start"] == ("2026-11-02", "2026-11-10") and spans["week"] == ("2026-11-03", "2026-11-10")
    assert any("repeats 3 times" in w for w in shadow.mark_warnings([("a", 1.0), ("b", 1.0), ("c", 1.0)], []))
    assert any("no deposit" in w for w in shadow.mark_warnings([("2026-11-02", 100.0), ("2026-11-03", 120.0)], []))
    assert shadow.compute(marks, flows, h.closes_of({}), "2026-11-02", "2026-11-05")["status"] == "MISSING"  # no SPY bars: MISSING, not 0


def test_weekly_review_tables_text_and_lessons(tmp_path):
    conn = h.new_db(tmp_path)
    history.load_history(conn, history.read_history(h.make_woden_db(tmp_path / "w.db")))
    _load(conn, [h.stock_tx("1", "2026-11-09", "Bought", 10, 25.0, "GME"), h.stock_tx("2", "2026-11-11", "Sold", 10, 24.0, "GME"), h.ach_tx("3", "2026-11-10", 100.0)])
    for day, value in (("2026-11-05", 1000.0), ("2026-11-12", 1100.0)):
        conn.execute("INSERT OR REPLACE INTO account_marks VALUES(?,?,?,?)", (day, value, "test", day))
    calls.add_call(conn, "GME", "buy", "shares", made_date="2026-11-09", entry_px=25.0, target=30.0, cut=23.0, size_usd=250.0, setup="pullback", bucket="growth", ref="g")
    calls.add_call(conn, "NEW", "buy", "shares", made_date="2026-11-10", entry_px=50.0, target=60.0, cut=45.0, size_usd=500.0, setup="breakout", bucket="aggressive", ref="n")
    trades.link_calls(conn)
    table = {"SPY": h.bars_of("2026-11-05", [100, 101, 102, 103, 104, 105, 106, 107]), "GME": h.bars_of("2026-11-06", [25, 24.5, 24, 23.5, 23, 22.5, 22, 21.5, 21, 20.5, 20, 19.5]),
             "NEW": h.bars_of("2026-11-11", [52, 55, 61, 62])}
    prices = h.closes_of(table)
    exits.run_follow(conn, prices)
    review.add_lesson(conn, "2026-W46", "A cut under the 50-day was right on GME", "GME", "2026-11-13")
    data = review.build(conn, prices, "2026-11-13")
    assert data["score"]["since_start"]["status"] == "ok"
    assert data["record"]["all_closed"]["n"] == 8 and data["record"]["week"]["n"] == 1  # 7 past trades + the GME round trip; GME closed in the window
    assert data["record"]["week"]["total"] == -10.0 and data["record"]["week"]["losses"] == 1
    paper = {r["symbol"]: r for r in data["calls"]["paper"]}
    assert paper["NEW"]["status"] == "target" and paper["NEW"]["dollars"] == 110.0  # untaken; the bar opens at 61, past the target 60, so it fills at 61: 500 x 22%
    assert {g["key"]: g["n"] for g in data["by_setup"]["real_dollars"]}["pullback"] == 1 and data["by_setup"]["paper_pct"][0]["n"] == 1  # counts on each line
    assert data["market_read"]["status"] == "MISSING"
    assert data["cut_review"]["by_sessions"]["5"]["saved"]["dollars"] == 30.0  # 24 -> 21.0 five sessions after the cut, 10 shares
    text = review.render_text(data)
    assert "behind SPY" in text and "saved 1" in text and "Lesson 1: A cut under the 50-day" in text
    review.add_lesson(conn, "2026-W46", "two", None, "x")
    review.add_lesson(conn, "2026-W46", "three", None, "x")
    with pytest.raises(ValueError):  # at most 3 lessons a week
        review.add_lesson(conn, "2026-W46", "four", None, "x")


def test_commands_sync_from_files_then_weekly_review_offline(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("WODEN_LEDGER_DB", str(tmp_path / "ledger.sqlite"))
    monkeypatch.setenv("WODEN_DATA_DB", str(tmp_path / "data.sqlite"))
    tx = tmp_path / "tx.json"
    tx.write_text(json.dumps({"ok": True, "data": {"transactions": [h.stock_tx("1", "2026-11-16", "Bought", 20, 25.835, "GME"), h.ach_tx("2", "2026-11-19", 300.0)]}}))
    pf = tmp_path / "pf.json"
    pf.write_text(json.dumps({"ok": True, "data": {"totals": {"totalMarketValue": 546.0, "cashBalance": 100.0}, "positions": [
        {"positionId": 1, "positionType": "LONG", "quantity": 20, "pricePaid": 25.835, "totalCost": 516.7, "marketValue": 546.0, "Product": {"symbol": "GME", "securityType": "EQ"}}]}}))

    def call(*argv):
        code = cli.main(list(argv))
        out = capsys.readouterr()
        return code, json.loads(out.out) if out.out.strip() else None

    code, body = call("ledger", "sync", "--no-history", "--tx-file", str(tx), "--pf-file", str(pf))
    assert code == 0 and body["data"]["open_positions"][0]["ikey"] == "GME" and body["data"]["transactions"]["new_flows"] == 1
    code, body = call("ledger", "call-add", "--symbol", "GME", "--side", "buy", "--vehicle", "shares", "--made-date", "2026-11-14", "--entry-px", "25.8",
                      "--target", "32", "--cut", "23", "--size-usd", "500")
    assert code == 0 and body["data"]["status"] == "taken"
    code, body = call("ledger", "call-add", "--symbol", "GME", "--side", "call", "--vehicle", "option", "--entry-px", "25.8", "--cut", "27")
    assert code == 2  # wrong side of the entry: a usage error, nothing stored
    code, body = call("weekly-review", "--offline", "--end", "2026-11-23")
    assert code == 0 and body["data"]["score"]["status"] == "MISSING"  # no bars in the cache: MISSING with a reason, not a crash
    assert "Weekly review to 2026-11-23" in body["data"]["text"] and body["data"]["record"]["open"][0]["unrealized"] == 29.3


def test_scale_2000_fills_200_symbols_builds_and_reviews_fast(tmp_path):
    conn = h.new_db(tmp_path)
    txs = []
    for s in range(200):
        sym = f"S{s:03d}"
        for k in range(5):
            day = h.weekdays_from("2026-01-05", 60)[k * 10]
            txs += [h.stock_tx(f"{sym}-b{k}", day, "Bought", 10, 20.0 + k, sym), h.stock_tx(f"{sym}-s{k}", h.weekdays_from("2026-01-05", 60)[k * 10 + 3], "Sold", 10, 21.0 + k, sym)]
    t0 = time.perf_counter()
    new_fills, new_flows, _ = fills.parse_transactions(txs)
    fills.store_fills(conn, new_fills, new_flows)
    out = trades.rebuild(conn)
    for i in range(300):
        calls.add_call(conn, f"S{i % 200:03d}", "buy", "shares", made_date="2026-01-06", entry_px=20.0, target=30.0, cut=15.0, size_usd=100.0, ref=f"c{i}")
    trades.link_calls(conn)
    conn.execute("INSERT INTO account_marks VALUES('2026-01-05',1000,'t','t'),('2026-03-20',1200,'t','t')")
    bars = h.bars_of("2026-01-05", [20.0 + (i % 7) for i in range(80)])
    table = {f"S{i:03d}": bars for i in range(200)} | {"SPY": bars}
    prices = h.closes_of(table)
    exits.run_follow(conn, prices)
    data = review.build(conn, prices, "2026-03-20")
    seconds = time.perf_counter() - t0
    assert out["trades"] == 1000 and len(data["cut_review"]["exits"]) == 1000 and seconds < 30  # measured about 0.1 s; the bound is loose on purpose
    print(f"SCALE rows: fills={len(txs)} trades=1000 exits=1000 calls=300 symbols=200 seconds={seconds:.2f}")


def test_ledger_has_no_order_path():
    root = Path(__file__).resolve().parents[1] / "src" / "woden_data"
    text = "\n".join(p.read_text(encoding="utf-8") for p in [*(root / "ledger").glob("*.py"), root / "commands" / "ledger.py", root / "commands" / "weekly_review.py"])
    assert set(re.findall(r'_call\(\["(\w+)"', text)) == {"transactions", "portfolio"}  # the only broker commands the ledger can run
    assert not re.search(r"\b(place|preview|cancel)\b\s*[\"']", text) and "import woden_etrade" not in text and "from woden_etrade" not in text
