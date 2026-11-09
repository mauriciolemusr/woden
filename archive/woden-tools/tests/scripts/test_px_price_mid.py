"""px lane (2026-11-09): PRICE-MID-RULE. One helper, gov_common.price_for_checks, and every script that reads a price for a decision uses it.

The MCHP case: overnight 11/08-11/09 E*TRADE quoted bid 58.34 / ask 58.35 (the real 11/06 close 58.35) with quoteStatus CLOSING,
ahFlag true, but lastTrade 64.85 and previousClose 64.85. A "touch 63.0-65.3" trigger would have fired on 64.85.
Offline: every quote is a fixture dict, nothing reaches E*TRADE.
"""
import datetime as dt
import importlib.util
import json
import sys

import pytest

from _woden_scripts import SCRIPTS, need

need("gov_common.py")
need("watch_reader.py")
need("memory_register.py")
sys.path.insert(0, str(SCRIPTS))
import gov_common as g  # noqa: E402

CT = g._CT
MON_OPEN = dt.datetime(2026, 11, 9, 10, 0, tzinfo=CT)       # Monday 10:00 CT
MON_PRE = dt.datetime(2026, 11, 9, 2, 45, tzinfo=CT)
SAT = dt.datetime(2026, 11, 7, 11, 0, tzinfo=CT)
FRI_POST = "2026-11-06T15:30:00-06:00"
MON_OPEN_S = "2026-11-09T10:00:00-06:00"


def mchp(**over):
    """The live MCHP CLOSING quote of 2026-11-09 02:41 ET (trimmed)."""
    al = {"bid": 58.34, "ask": 58.35, "lastTrade": 64.85, "previousClose": 64.85, "changeClose": 0.0, "low": 0.0, "high": 0.0}
    al.update(over)
    return {"symbol": "MCHP", "quoteStatus": "CLOSING", "ahFlag": "true", "delayed": False,
            "dateTimeUTC": dt.datetime.now().timestamp() - 5, "All": al}


def realtime(bid, ask, **over):
    al = {"bid": bid, "ask": ask, "lastTrade": 999.0, "previousClose": 999.0, "low": bid - 1, "high": ask + 1}
    al.update(over)
    return {"symbol": "X", "quoteStatus": "REALTIME", "ahFlag": "false", "delayed": False,
            "dateTimeUTC": dt.datetime.now().timestamp() - 5, "All": al}


# ------------------------------------------------------------------ the helper
def test_mchp_closing_quote_prices_at_the_mid_not_the_last():
    r = g.price_for_checks(mchp(), MON_PRE)
    assert r["px"] == pytest.approx(58.345) and r["basis"] == "mid"
    assert (r["bid"], r["ask"], r["session"], r["reason"]) == (58.34, 58.35, "closed", None)
    assert "58.345" in g.price_basis_line(r) and "64.85" not in g.price_basis_line(r)


def test_in_session_quote_uses_the_mid_too():
    r = g.price_for_checks(realtime(100.0, 100.2), MON_OPEN)
    assert r["px"] == pytest.approx(100.1) and r["basis"] == "mid" and r["session"] == "regular"


@pytest.mark.parametrize("bid,ask", [(0, 0), (58.34, 0), (58.40, 58.30)])
def test_no_valid_bid_ask_gives_no_price_and_a_reason(bid, ask):
    r = g.price_for_checks(mchp(bid=bid, ask=ask), MON_OPEN)
    assert r["px"] is None and r["basis"] is None and r["reason"]          # last 64.85 is NOT a fallback


def test_last_fields_are_never_the_price_even_without_a_bid_ask():
    r = g.price_for_checks({"quoteStatus": "REALTIME", "All": {f: 64.85 for f in g.STALE_PRICE_FIELDS}}, MON_OPEN)
    assert r["px"] is None and "no bid/ask" in r["reason"]
    assert g.price_for_checks(None, MON_OPEN)["px"] is None


@pytest.mark.parametrize("t,session", [
    (SAT, "closed"), (dt.datetime(2026, 11, 9, 8, 30, tzinfo=CT), "regular"), (dt.datetime(2026, 11, 9, 15, 0, tzinfo=CT), "closed"),
])
def test_session_follows_the_ct_clock(t, session):
    assert g.price_for_checks(realtime(10.0, 10.1), t)["session"] == session


def test_a_closing_or_ah_flag_quote_is_closed_even_inside_the_hours():
    assert g.price_for_checks(mchp(), MON_OPEN)["session"] == "closed"
    q = realtime(10.0, 10.1)
    q["ahFlag"] = "true"
    assert g.price_for_checks(q, MON_OPEN)["session"] == "closed"


# ------------------------------------------------------------------ watch_reader
@pytest.fixture
def wr():
    spec = importlib.util.spec_from_file_location("watch_reader_px", SCRIPTS / "watch_reader.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def put_armed(root, trig, day="2026-11-06"):
    d = root / "workspace" / "research" / "daily" / day
    d.mkdir(parents=True)
    v = {"sym": "MCHP", "status": "ARMED", "trigger": dict(trig, expires="2026-11-20")}
    (d / "MCHP.md").write_text("# MCHP\n\n## 8. Verdict\n```json\n%s\n```\n" % json.dumps(v), encoding="utf-8")


def run_reader(wr, root, when, q):
    return wr.run_pass(wr.paths(str(root)), wr.now_ct(when), quotes_fn=lambda syms: ({"MCHP": q}, None),
                       bars_fn=lambda s: (None, "no bars"))


def events(root):
    p = root / "workspace" / "state" / "events.jsonl"
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


ZONE = {"type": "touch", "zone": [63.0, 65.3]}


@pytest.fixture
def root(tmp_path):
    r = tmp_path / "woden"
    (r / "workspace" / "state").mkdir(parents=True)
    return r


def test_touch_zone_63_65_does_not_hit_on_the_mchp_closing_quote(wr, root):
    put_armed(root, ZONE)
    for when, q in ((FRI_POST, mchp()), (MON_OPEN_S, mchp(low=63.5, high=65.0))):       # after the close; stale low/high in a CLOSING quote
        rc, lines = run_reader(wr, root, when, q)
        assert rc == 0 and events(root) == [] and not any(x.startswith("HIT") for x in lines), lines


def test_touch_fails_closed_with_no_bid_ask_and_prints_the_reason(wr, root):
    put_armed(root, ZONE)
    rc, lines = run_reader(wr, root, MON_OPEN_S, realtime(0, 0, low=63.5, high=65.0, lastTrade=64.0))
    assert rc == 0 and events(root) == []
    assert "no live bid/ask price" in " ".join(lines) and "no two-sided market" in " ".join(lines)


def test_touch_hit_in_session_reports_the_mid_as_px(wr, root):
    put_armed(root, ZONE)
    rc, lines = run_reader(wr, root, MON_OPEN_S, realtime(64.0, 64.2, low=63.5, high=65.0))
    ev = events(root)
    assert rc == 0 and len(ev) == 1 and ev[0]["px"] == pytest.approx(64.1)
    assert ev[0]["trigger"]["zone"] == [63.0, 65.3]


# ------------------------------------------------------------------ iv_rank
@pytest.fixture
def ivr(monkeypatch, tmp_path):
    path = need("iv_rank.py")
    monkeypatch.syspath_prepend(str(SCRIPTS))
    spec = importlib.util.spec_from_file_location("iv_rank_px", path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m.CAL_JSON = str(tmp_path / "no-calendar.json")
    days = [d for d in (dt.date(2026, 5, 1) + dt.timedelta(days=i) for i in range(400)) if d.weekday() < 5 and d <= dt.date(2026, 11, 5)]
    m.get_bars = lambda sym: ([{"date": d.isoformat(), "close": 64.85} for d in days], "fake", "2026-11-05")
    m.get_expirations = lambda sym: ([{"date": "2026-11-13", "expiryType": "WEEKLY"}, {"date": "2026-12-18", "expiryType": "MONTHLY"}], "2026-11-09T02:41:00-05:00")
    # the chain's own nearPrice is the stale 64.85 (the live defect); strikes straddle the real mid 58.345
    chain = {"nearPrice": 64.85, "timeStamp": 1793991377, "pairs": [
        {"Call": {"strikePrice": k, "bid": 2.0, "ask": 2.2, "OptionGreeks": {"iv": 0.40}},
         "Put": {"strikePrice": k, "bid": 1.8, "ask": 2.0, "OptionGreeks": {"iv": 0.42}}} for k in (57.5, 58.0, 60.0, 62.5, 65.0)]}
    m.get_chain = lambda sym, ex, spot=None: (chain, "2026-11-09T02:41:00-05:00")
    m.get_earnings_nasdaq = lambda syms, a, b: {}
    import woden_store as ws
    return m, ws.connect(str(tmp_path / "t.db"))


def test_iv_rank_spot_is_the_mid_not_the_stale_last(ivr):
    m, con = ivr
    m.get_quote = lambda sym: mchp()
    r = m.analyze(con, "MCHP", dt.date(2026, 11, 9), write=False)
    assert r["price"] == pytest.approx(58.345) and r["priceInfo"]["basis"] == "mid"
    assert r["ivNow"]["strike"] == 58.0 and r["ivNow"]["price"] == pytest.approx(58.345)   # not the 65.0 strike nearest 64.85
    assert r["moves"][0]["price"] == pytest.approx(58.345)
    assert "price 58.345 [mid bid 58.34 / ask 58.35, session closed]" in m.render(r)


def test_iv_rank_with_no_bid_ask_computes_no_atm_and_says_why(ivr):
    m, con = ivr
    m.get_quote = lambda sym: mchp(bid=0.0, ask=0.0)
    r = m.analyze(con, "MCHP", dt.date(2026, 11, 9), write=False)
    assert r["ok"] and r["ivNow"] is None and r["moves"][0]["impliedMovePct"] is None
    assert any("no spot price" in n and "no two-sided market" in n for n in r["notes"])


# ------------------------------------------------------------------ position_watch, scout_data, woden_store
def test_position_watch_et_quotes_returns_mids_and_skips_a_name_without_bid_ask(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["position_watch.py"])
    spec = importlib.util.spec_from_file_location("position_watch_px", need("position_watch.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    ok, bad = mchp(), mchp(bid=0.0, ask=0.0)
    bad["symbol"] = "ZZZ"
    m.run_json = lambda args, timeout=60: {"data": {"quotes": [ok, bad]}}
    assert m.et_quotes(["MCHP", "ZZZ"]) == {"MCHP": pytest.approx(58.345)}
    assert any(n.startswith("ZZZ: no E*TRADE mid") for n in m.ET_PX_NOTES)


def test_scout_data_etrade_backup_row_price_becomes_the_mid():
    spec = importlib.util.spec_from_file_location("scout_data_px", need("scout_data.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)

    class C:
        def tool(self, name, args, timeout):
            return {"rows": [{"symbol": "MCHP", "quoteSource": "E*TRADE", "marketState": "CLOSING", "price": 64.85, "bid": 58.34, "ask": 58.35},
                             {"symbol": "NOQ", "quoteSource": "E*TRADE", "marketState": "CLOSING", "price": 64.85, "bid": 0, "ask": 0},
                             {"symbol": "YHO", "quoteSource": "Yahoo", "price": 12.5}]}
    rows = m.quotes(C(), ["MCHP", "NOQ", "YHO"])
    assert rows["MCHP"]["price"] == pytest.approx(58.345) and rows["MCHP"]["price_basis"] == "mid"
    assert rows["NOQ"]["price"] is None and "no two-sided market" in rows["NOQ"]["price_basis"]
    assert rows["YHO"]["price"] == 12.5                          # Yahoo regular price: untouched


def test_woden_store_live_price_is_the_mid(monkeypatch):
    import subprocess
    sys.path.insert(0, str(SCRIPTS))
    import woden_store as ws
    out = json.dumps({"data": {"quotes": [mchp(dateTimeUTC=1793998800)]}})
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: type("P", (), {"stdout": out})())
    px, as_of, src = ws.live_price("MCHP")
    assert px == pytest.approx(58.345) and "mid" in src
