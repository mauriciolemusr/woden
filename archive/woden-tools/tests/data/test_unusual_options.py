"""`unusual-options`: per-contract volume / open interest / IV as measured, totals, optional cuts, no picks."""

import sqlite3

import pytest

from woden_data import etrade_bridge

STAMP = 1793739601  # a fixed E*TRADE time stamp


def opt(strike, kind, volume, oi, iv, bid=1.0, ask=1.2, delta=0.5):
    return {
        "strikePrice": strike, "osiKey": f"TST---261120{kind[0]}{int(strike * 1000):08d}", "volume": volume,
        "openInterest": oi, "bid": bid, "ask": ask, "lastPrice": 1.1, "inTheMoney": "n", "timeStamp": STAMP,
        "OptionGreeks": {"iv": iv, "delta": delta},
    }


def chain(date="2026-10-16", near=100.0):
    return {
        "date": date, "expiryType": "WEEKLY", "nearPrice": near, "quoteType": "REALTIME", "timeStamp": STAMP,
        "pairs": [
            {"Call": opt(95.0, "CALL", 900, 100, 0.55), "Put": opt(95.0, "PUT", 50, 400, 0.58)},
            {"Call": opt(100.0, "CALL", 3000, 1000, 0.50), "Put": opt(100.0, "PUT", 100, 0, 0.52)},
            {"Call": opt(105.0, "CALL", 10, 0, 0.47), "Put": opt(105.0, "PUT", 600, 150, 0.49)},
        ],
    }


@pytest.fixture
def fake(monkeypatch):
    calls = []

    def option_chains(symbol, expiries, max_dte, today, seconds):
        calls.append((symbol, expiries, max_dte, str(today)))
        return etrade_bridge.ChainReply("ok", [chain()], None, 2)

    monkeypatch.setattr(etrade_bridge, "token_state", lambda: etrade_bridge.ACTIVE)
    monkeypatch.setattr(etrade_bridge, "option_chains", option_chains)
    return calls


def test_contract_rows_and_totals_are_measured_values(fake, run):
    code, out, err = run("unusual-options", "--symbols", "tst")
    assert code == 0 and err is None
    data = out["data"]
    assert fake == [("TST", 3, None, "2026-10-10")] and data["source"] == "etrade_chains" and data["fallback"] is None
    row = data["rows"][0]
    assert row["symbol"] == "TST" and row["status"] == "ok" and row["nearPrice"] == 100.0 and row["contractsRead"] == 6
    e = row["expiries"][0]
    assert (e["callVolume"], e["putVolume"], e["callOpenInterest"], e["putOpenInterest"]) == (3910, 750, 1100, 550)
    assert e["putCallVolumeRatio"] == round(750 / 3910, 2) and e["callVolumeShare"] == round(3910 / 4660, 3) and e["dte"] == 6
    assert e["atm"] == {"strike": 100.0, "callIvPct": 50.0, "putIvPct": 52.0, "meanIvPct": 51.0}
    big = next(c for c in row["contracts"] if c["type"] == "CALL" and c["strike"] == 100.0)
    assert big["volume"] == 3000 and big["openInterest"] == 1000 and big["volOiRatio"] == 3.0 and big["ivPct"] == 50.0
    assert big["mid"] == 1.1 and big["spreadPct"] == round(0.2 / 1.1 * 100, 2) and big["strikeVsPricePct"] == 0.0
    zero = next(c for c in row["contracts"] if c["type"] == "PUT" and c["strike"] == 100.0)
    assert zero["oiZero"] is True and zero["volOiRatio"] is None  # no division by zero, row kept
    assert len(row["contracts"]) == 6  # nothing dropped without a flag
    assert row["asOf"] and row["source"] == "etrade_chains" and big["quoteTime"]


def test_flags_cut_contract_rows_but_not_totals(fake, run):
    _, out, _ = run("unusual-options", "--symbols", "TST", "--min-volume", "500", "--min-ratio", "3")
    row = out["data"]["rows"][0]
    assert [(c["type"], c["strike"]) for c in row["contracts"]] == [("CALL", 95.0), ("CALL", 100.0), ("PUT", 105.0)]  # 900/100, 3000/1000, 600/150
    assert row["contractsRead"] == 6 and row["expiries"][0]["callVolume"] == 3910  # totals are not cut
    assert out["data"]["filters"] == {"expiries": 3, "maxDte": None, "minVolume": 500, "minRatio": 3.0, "summaryOnly": False}
    _, out, _ = run("unusual-options", "--symbols", "TST", "--summary-only", "--expiries", "1", "--max-dte", "30")
    assert out["data"]["rows"][0]["contracts"] == [] and out["data"]["rows"][0]["expiries"][0]["contracts"] == 6
    assert fake[-1] == ("TST", 1, 30, "2026-10-10")


def test_a_dead_token_stops_before_any_call(monkeypatch, run):
    monkeypatch.setattr(etrade_bridge, "token_state", lambda: "DEAD")
    monkeypatch.setattr(etrade_bridge, "option_chains", lambda *a: pytest.fail("must not be called"))
    code, out, err = run("unusual-options", "--symbols", "TST")
    assert code == 5 and out is None and "DEAD" in err["reason"] and "never logs in" in err["reason"]


def test_a_failed_symbol_is_partial_and_named(monkeypatch, run):
    monkeypatch.setattr(etrade_bridge, "token_state", lambda: etrade_bridge.ACTIVE)
    monkeypatch.setattr(
        etrade_bridge, "option_chains",
        lambda s, *a: etrade_bridge.ChainReply("ok", [chain()], None, 2) if s == "AAA"
        else etrade_bridge.ChainReply("error", [], "E*TRADE rate limit", 1))
    code, out, _ = run("unusual-options", "--symbols", "AAA,BBB")
    assert code == 10 and out["complete"] is False
    assert out["missing"] == [{"symbol": "BBB", "source": "etrade_chains", "reason": "E*TRADE rate limit"}]
    assert [r["status"] for r in out["data"]["rows"]] == ["ok", "error"]


def test_iv_history_rows_come_from_the_local_table(fake, run, tmp_path):
    db = tmp_path / "w.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE iv_history(symbol TEXT, date TEXT, atm_iv REAL, expiry TEXT, dte INTEGER, strike REAL, near_px REAL,"
                " event_in_expiry INTEGER, method TEXT, source TEXT, as_of TEXT, fetched_at TEXT)")
    con.executemany("INSERT INTO iv_history VALUES('TST',?,?,?,?,?,?,?,?,?,?,?)",
                    [("2026-10-08", 48.0, "2026-10-16", 8, 100, 99, 0, "m", "s", "a1", "f"),
                     ("2026-10-09", 50.5, "2026-10-16", 7, 100, 100, 1, "m", "s", "a2", "f")])
    con.commit(); con.close()
    _, out, _ = run("unusual-options", "--symbols", "TST", "--iv-history-db", str(db))
    h = out["data"]["rows"][0]["ivHistory"]
    assert h["source"] == "iv_history" and h["count"] == 2 and h["unit"] == "percent"
    assert h["rows"][0] == {"date": "2026-10-09", "atmIvPct": 50.5, "expiry": "2026-10-16", "dte": 7, "eventInExpiry": True, "asOf": "a2"}
    _, out, _ = run("unusual-options", "--symbols", "TST", "--iv-history-db", str(tmp_path / "missing.db"))
    assert out["data"]["rows"][0]["ivHistory"]["rows"] == [] and "error" in out["data"]["rows"][0]["ivHistory"]


def test_usage_errors(run):
    assert run("unusual-options")[0] == 2
    assert run("unusual-options", "--symbols", "bad symbol")[0] == 2
    assert run("unusual-options", "--symbols", "A", "--expiries", "0")[0] == 2
