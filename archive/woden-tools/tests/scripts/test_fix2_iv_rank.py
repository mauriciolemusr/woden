"""iv_rank.py (T10): math, IV history stats, history write, --force-fallback. Offline: every tool call is faked."""
import datetime as dt
import importlib.util
import sqlite3

import pytest

from _woden_scripts import SCRIPTS, need

TODAY = dt.date(2026, 11, 6)


@pytest.fixture
def ivr(monkeypatch, tmp_path):
    path = need("iv_rank.py")
    monkeypatch.syspath_prepend(str(SCRIPTS))
    spec = importlib.util.spec_from_file_location("iv_rank_under_test", path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m.CAL_JSON = str(tmp_path / "no-calendar.json")
    days = [(dt.date(2026, 5, 1) + dt.timedelta(days=i)) for i in range(400)]
    days = [d for d in days if d.weekday() < 5 and d <= dt.date(2026, 11, 5)]
    closes = [100 * 1.001 ** i for i in range(len(days))]
    m.get_bars = lambda sym: ([{"date": d.isoformat(), "close": c} for d, c in zip(days, closes)], "fake_bars", "2026-11-05")
    m.get_expirations = lambda sym: ([{"date": "2026-11-13", "expiryType": "WEEKLY"}, {"date": "2026-11-20", "expiryType": "MONTHLY"},
                                      {"date": "2026-11-27", "expiryType": "WEEKLY"}, {"date": "2026-12-18", "expiryType": "MONTHLY"}],
                                     "2026-11-06T10:00:00-06:00")
    chain = {"nearPrice": 100.2, "timeStamp": 1793991377, "pairs": [
        {"Call": {"strikePrice": k, "bid": 2.0, "ask": 2.2, "OptionGreeks": {"iv": 0.30}},
         "Put": {"strikePrice": k, "bid": 1.8, "ask": 2.0, "OptionGreeks": {"iv": 0.32}}} for k in (99.0, 100.0, 101.0)]}
    m.get_chain = lambda sym, ex, spot=None: (chain, "2026-11-06T10:00:00-06:00")
    m.get_quote = lambda sym: {"quoteStatus": "REALTIME", "All": {"bid": 100.1, "ask": 100.3, "lastTrade": 100.2}}   # px lane: spot = bid/ask mid
    m.get_earnings_nasdaq = lambda syms, a, b: {}
    db = tmp_path / "t.db"
    import woden_store as ws
    con = ws.connect(str(db))
    return m, con, db


def hist(con, sym, vals, event=0):
    for i, v in enumerate(vals):
        con.execute("INSERT INTO iv_history VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                    (sym, f"2026-10-{i + 1:02d}", v, "2026-12-18", 40, 100, 100, event, "m", "t", "2026-10-01", "2026-10-01"))
    con.commit()


def test_math_helpers(ivr):
    m, _, _ = ivr
    st = m.iv_stats([30.0, 20.0, 40.0], 35.0)
    assert (st["rank"], st["percentile"], st["n"]) == (75.0, 66.7, 3)
    assert m.iv_stats([20.0, 30.0], 50.0)["rank"] == 100.0 and m.iv_stats([20.0, 30.0], 50.0)["outsideRange"]
    assert m.iv_stats([], 30.0)["rank"] is None
    assert m.hist_abs_move([100, 110, 99], 1) == (10.0, 2) and m.hist_abs_move([100], 1) == (None, 0)
    assert m.realized_vol([100] * 5, 20) is None
    assert m.event_inside({"date": "2026-11-20", "time": "AMC"}, "2026-11-20") is False   # AMC on expiry day: after expiry
    assert m.event_inside({"date": "2026-11-20", "time": "BMO"}, "2026-11-20") is True
    assert m.event_inside(None, "2026-11-20") is False


def test_atm_implied_move_from_chain(ivr):
    m, _, _ = ivr
    chain = m.get_chain("X", "2026-11-13")[0]
    a = m.atm_from_chain(chain, 100.2)
    assert a["strike"] == 100.0 and a["iv"] == 31.0
    assert a["straddleMid"] == pytest.approx(4.0)       # (2.0+2.2)/2 + (1.8+2.0)/2
    assert round(a["straddleMid"] / a["price"] * 100, 2) == 3.99


def test_analyze_rows_have_source_asof_stale_and_thin_flag(ivr):
    m, con, _ = ivr
    hist(con, "AAA", [20.0, 25.0, 30.0])
    r = m.analyze(con, "AAA", TODAY, write=False)
    assert r["ok"] and not r["fallback"]
    assert r["ivNow"]["iv"] == 31.0 and r["ivNow"]["expiry"] == "2026-12-18"        # nearest monthly >= 20 days
    assert r["ivHistory"]["thin_history"] is True and r["ivHistory"]["n"] == 3
    assert r["ivHistory"]["rank"] == 100.0 and r["ivHistory"]["outsideRange"]
    assert [x["expiry"] for x in r["moves"]] == ["2026-11-13", "2026-11-20", "2026-11-27"]
    assert r["moves"][0]["impliedMovePct"] == 3.99 and r["moves"][0]["sessions"] == 5
    for blk in (r["ivNow"], r["ivHistory"], r["rv"], r["moves"][0]):
        assert {"source", "asOf", "stale"} <= set(blk)


def test_writes_one_row_only_when_the_name_has_no_history(ivr):
    m, con, db = ivr
    hist(con, "HAS", [20.0])
    assert m.analyze(con, "HAS", TODAY)["wroteHistory"] is False
    r = m.analyze(con, "NEW", TODAY)
    assert r["wroteHistory"] is True
    rows = sqlite3.connect(db).execute("SELECT symbol, atm_iv, expiry FROM iv_history WHERE symbol='NEW'").fetchall()
    assert rows == [("NEW", 31.0, "2026-12-18")]
    assert m.analyze(con, "NEW", TODAY)["wroteHistory"] is False       # second run: history exists, no second row


def test_force_fallback_names_the_backup_and_never_writes(ivr):
    m, con, db = ivr
    hist(con, "BBB", [28.0, 30.0])
    r = m.analyze(con, "BBB", TODAY, force_fallback=True)
    assert r["ok"] and r["fallback"]
    assert r["ivNow"]["source"].startswith("BACKUP woden.db iv_history") and "--force-fallback" in r["ivNow"]["source"]
    assert r["ivNow"]["stale"] is True
    assert all(x["method"].startswith("IV approximation") for x in r["moves"])
    assert r["moves"][0]["impliedMovePct"] == pytest.approx(0.7979 * 30.0 * (7 / 365) ** 0.5, abs=0.01)   # newest stored IV = 30
    # no stored IV at all -> a clear error, not a made-up number
    r2 = m.analyze(con, "NONE", TODAY, force_fallback=True)
    assert not r2["ok"] and "no backup" in r2["error"]
    assert sqlite3.connect(db).execute("SELECT COUNT(*) FROM iv_history WHERE symbol='NONE'").fetchone()[0] == 0
