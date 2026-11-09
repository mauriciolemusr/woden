"""Lane gC (acceptance r2 fix 5 + earnings CT times). Offline: tools faked, woden.db is a temp file."""
import datetime as dt
import importlib.util
import json
import os
import sqlite3

import pytest

from _woden_scripts import SCRIPTS, need

CT6 = dt.timezone(dt.timedelta(hours=-6))
SUNDAY = dt.datetime(2026, 11, 8, 20, 0, tzinfo=CT6)    # market closed (weekend)
MON_OPEN = dt.datetime(2026, 11, 9, 10, 0, tzinfo=CT6)  # market open
LAST_SESSION = "2026-11-06"
ASOF = f"{LAST_SESSION}T15:00:00-06:00"
OVERVIEWS = ["overview-0755.md", "overview-1200.md", "overview-1700.md"]


@pytest.fixture()
def sd(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("scout_data_gC", need("scout_data.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    ws = tmp_path / "ws"
    for d in ("state", "regime", "radar", "data/cache/screens"):
        (ws / d).mkdir(parents=True)
    monkeypatch.setattr(m, "WS", str(ws))
    monkeypatch.setattr(m, "SCOUT_ROOT", str(ws / "research" / "scout"))
    monkeypatch.setattr(m, "DB_PATH", str(tmp_path / "woden.db"))
    m.FAKE = {}

    def fake_wd(args, timeout):
        if args[0] not in m.FAKE:
            return None, f"no fake for {args[0]}"
        v = m.FAKE[args[0]]
        return {"ok": True, "data": v, "warnings": []}, None
    monkeypatch.setattr(m, "run_wd", fake_wd)
    return m


def cfg_for(angle_over=None):
    real = SCRIPTS.parent / "workspace" / "state" / "scout_config.json"
    if not real.exists():
        pytest.skip("scout_config.json not found")
    return json.loads(real.read_text(encoding="utf-8"))


def make_db(path):
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE options_activity(id INTEGER PRIMARY KEY, scan_id TEXT, symbol TEXT, expiry TEXT, row_type TEXT, side TEXT,"
                " strike REAL, osi TEXT, volume INTEGER, oi INTEGER, vol_oi REAL, mid REAL, otm_pct REAL, call_vol INTEGER, put_vol INTEGER,"
                " otm_call_vol INTEGER, otm_put_vol INTEGER, flow TEXT, near_px REAL, source TEXT, as_of TEXT, fetched_at TEXT)")
    ins = ("INSERT INTO options_activity(scan_id,symbol,expiry,row_type,side,strike,volume,oi,vol_oi,mid,otm_pct,call_vol,put_vol,near_px,"
           "source,as_of,fetched_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)")
    rows = [  # AAA passes every filter (prem 400k, DTE 14+); BBB premium 30k; CCC 0DTE-like (DTE < min_dte)
        ("s1", "AAA", "2026-11-20", "unusual", "CALL", 10.0, 2000, 100, 20.0, 2.0, 3.0, None, None, 10.0),
        ("s1", "AAA", "2026-11-20", "summary", None, None, 2100, None, None, None, None, 2000, 100, 10.0),
        ("s2", "AAA", "2026-11-20", "unusual", "CALL", 10.0, 2000, 100, 20.0, 2.0, 3.0, None, None, 10.0),  # duplicate scan: one contract
        ("s1", "BBB", "2026-11-20", "unusual", "CALL", 10.0, 600, 100, 6.0, 0.5, 3.0, None, None, 10.0),
        ("s1", "CCC", "2026-11-10", "unusual", "PUT", 10.0, 9000, 100, 90.0, 5.0, 3.0, None, None, 10.0),
    ]
    for r in rows:
        con.execute(ins, r + ("etrade chain", ASOF, "2026-11-09T00:03:46-06:00"))
    con.execute(ins, ("old", "ZZZ", "2026-12-18", "unusual", "CALL", 10.0, 9000, 100, 90.0, 5.0, 3.0, None, None, 10.0,
                      "etrade chain", "2026-11-05T15:00:00-06:00", "x"))  # an older session: not read
    con.commit()
    con.close()


def run(sd, angle, cfg, now):
    return sd.run_angle(angle, cfg, now.strftime("%Y-%m-%d"), "0000", sd.Shared(), now)


def test_closed_market_unusual_options_reads_last_session_rows(sd):
    make_db(sd.DB_PATH)
    sd.FAKE["unusual-options"] = {"rows": [{"symbol": "AAA", "status": "ok", "contracts": []}]}  # live chain: zero volume, must not be used
    r = run(sd, "unusual_options", cfg_for(), SUNDAY)
    assert [c["symbol"] for c in r["candidates"]] == ["AAA"]
    v = r["candidates"][0]["values"]
    assert v["session"] == "last" and v["session_date"] == LAST_SESSION
    assert v["call_volume"] == 2000 and v["n_unusual_contracts"] == 1
    assert v["top_contract"]["premium_usd"] == 400000 and v["skew"] == "calls"
    assert "session: last" in r["candidates"][0]["source"]
    assert r["counts"]["market_closed"] is True


def test_open_market_all_zero_volume_live_chain_falls_back_to_last_session(sd):
    make_db(sd.DB_PATH)
    zero = {"symbol": "AAA", "status": "ok", "nearPrice": 10, "expiries": [],
            "contracts": [{"type": "CALL", "expiry": "2026-11-20", "strike": 10, "volume": 0, "openInterest": 100, "volOiRatio": 0, "mid": 2.0}]}
    sd.FAKE.update({"universe": {"symbols": ["AAA"]}, "unusual-volume": {"rows": [], "asOf": {}}, "earnings-window": {"rows": [], "asOf": "t"},
                    "news-scan": {"rows": []}, "unusual-options": {"rows": [zero]}})
    with open(os.path.join(sd.WS, "radar", "scan-latest.json"), "w") as f:
        json.dump({"unusualFlow": {"names": {"AAA": {}}}, "candidatesTop": []}, f)
    for n in ("s1", "s4"):
        with open(os.path.join(sd.WS, "data", "cache", "screens", f"{n}-latest.json"), "w") as f:
            json.dump({"asOf": MON_OPEN.isoformat(), "rows": []}, f)
    r = run(sd, "unusual_options", cfg_for(), MON_OPEN)
    assert r["counts"]["market_closed"] is False
    assert [c["symbol"] for c in r["candidates"]] == ["AAA"] and r["candidates"][0]["values"]["session"] == "last"


@pytest.mark.parametrize("name", OVERVIEWS)
def test_overview_prompt_has_the_blind_line_and_keeps_its_checks(name):
    p = SCRIPTS / "prompts" / name
    if not p.exists():
        pytest.skip(f"{p} not found")
    t = p.read_text(encoding="utf-8")
    assert "No data from:" in t and "never the words BLIND or rows" in t  # fC: plain English
    for keep in ("send_checked" if "send_checked" in t else "format_check", "[SILENT]", "format_check", "Radar"):
        assert keep in t
    if name == "overview-0755.md":
        assert "market-headlines" in t


def test_blind_bullet_passes_format_check():
    p = SCRIPTS / "format_check.py"
    if not p.exists():
        pytest.skip("format_check.py not found")
    spec = importlib.util.spec_from_file_location("fc_gC", p)
    fc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fc)
    msg = ("**☀️ Morning · 07:55 AM CT**\n**DEFEND · still SELLING**\n\n**Radar**\n"
           "• NVDA (NVIDIA): 3 screens · insiders, news · 3 insider buys\n"
           "• No data from: unusual options, squeeze")
    res = fc.check(msg)
    assert res["ok"], res["failures"]


def test_earnings_times_are_in_ct_never_et(sd):
    f = sd.earnings_time_ct
    assert f("BMO") == "before open (~07:00 CT)" and f("AMC") == "after close (~15:30 CT)"
    assert f("time-after-hours") == "after close (~15:30 CT)"
    assert f("09:30 AM ET") == "08:30 CT" and f("16:00") == "15:00 CT" and f("8:00 AM CT") == "08:00 CT"
    assert f(None) is None
    assert sd.ct_stamp("2026-11-09T00:37:57-05:00") == "2026-11-08T23:37:57-06:00"  # the r2 defect 9c example
    sd.FAKE.update({"earnings-window": {"asOf": "2026-11-09T00:37:57-05:00", "rows": [
        {"symbol": "NVDA", "date": "2026-11-17", "time": "AMC", "epsEstimate": 2.49, "numEstimates": 13, "marketCap": 4.3e12, "name": "NVIDIA"}]},
        "earnings": {"rows": []}})
    sd.FAKE["radar-none"] = {}
    r = run(sd, "earnings", cfg_for(), SUNDAY)
    row = r["candidates"][0]
    assert row["values"]["time"] == "after close (~15:30 CT)" and row["values"]["time_code"] == "AMC"
    assert row["asOf"].endswith("-06:00") and "-05:00" not in json.dumps(r["candidates"])
