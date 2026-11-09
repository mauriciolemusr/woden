"""Lane scF item 5: scout_data.py `squeeze` and `ipo` call woden-data short-interest and recent-ipos. Offline: tools are faked."""
import datetime as dt
import importlib.util
import json
import os

import pytest

from _woden_scripts import need

NOW = dt.datetime(2026, 11, 9, 8, 0, tzinfo=dt.timezone(dt.timedelta(hours=-6)))
STATE = r"C:\Users\you\AppData\Local\hermes\profiles\woden\workspace\state\scout_config.json"


@pytest.fixture()
def sd(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("scout_data_scF", need("scout_data.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    ws = tmp_path / "ws"
    for d in ("state", "regime", "radar", "data/cache/screens"):
        (ws / d).mkdir(parents=True)
    monkeypatch.setattr(m, "WS", str(ws))
    monkeypatch.setattr(m, "SCOUT_ROOT", str(ws / "research" / "scout"))
    m.FAKE, m.CALLS = {}, []

    def fake_wd(args, timeout):
        m.CALLS.append(list(args))
        cmd = args[0]
        if cmd not in m.FAKE:
            return None, f"no fake for {cmd}"
        v = m.FAKE[cmd]
        return {"ok": True, "data": v, "warnings": []}, None

    monkeypatch.setattr(m, "run_wd", fake_wd)
    return m


def cfg():
    if not os.path.exists(STATE):
        pytest.skip("scout_config.json not found")
    return json.load(open(STATE, encoding="utf-8"))


def run(sd, angle):
    return sd.run_angle(angle, cfg(), "2026-11-09", "0800", sd.Shared(), NOW)


def si_row(sym, si, dtc=6.0, price=10.0):
    return {"symbol": sym, "si_pct_float": si, "days_to_cover": dtc, "short_volume_ratio": 0.5, "short_interest_shares": 1000000,
            "si_change_pct": 5.0, "float_shares": 5000000, "price": price, "sector": "Technology", "stale": False,
            "source": "finra_regsho_daily+finra_short_interest+finviz_short_float", "asOf": "2026-11-09"}


def test_squeeze_uses_short_interest_rows_and_keeps_the_gates(sd):
    sd.FAKE["universe"] = {"symbols": ["AAA", "BBB", "CCC"]}
    uvr = lambda s: {"symbol": s, "relativeVolume": 4.0, "change": 3.0, "gap": 6.0, "price": 10, "marketCap": 1e9, "averageVolume": 900000}  # fxB: the squeeze gates need these
    sd.FAKE["unusual-volume"] = {"rows": [uvr("AAA"), uvr("BBB"), uvr("CCC")], "asOf": {}}
    sd.FAKE["short-interest"] = {"rows": [si_row("BBB", 60.0), si_row("AAA", 25.0), si_row("ZZZ", 90.0), si_row("CCC", 40.0, price=0.5)]}
    r = run(sd, "squeeze")
    assert [c["symbol"] for c in r["candidates"]] == ["BBB", "AAA"]  # ZZZ not optionable, CCC under the price floor; highest short float first
    v = r["candidates"][0]["values"]
    assert v["si_pct_float"] == 60.0 and v["days_to_cover"] == 6.0 and "short interest" in v["basis"] and "proxy" not in v["basis"]
    assert r["candidates"][1]["values"]["rel_volume"] == 4.0  # volume ratio joins from unusual-volume
    assert any(f["flag"] == "days_to_cover" for f in r["flags"]) and r["candidates"][0]["source"].startswith("woden-data short-interest")
    assert not any("proxy" in s for s in r["source_tools"])
    call = next(a for a in sd.CALLS if a[0] == "short-interest")
    assert "--min-si-pct" in call and "--limit" in call


def test_squeeze_falls_back_to_the_proxy_and_names_the_failed_tool(sd):
    sd.FAKE.update({"universe": {"symbols": ["AAA"]}, "quote": {"rows": [{"symbol": "AAA", "sharesOutstanding": 20e6}]},
                    "unusual-volume": {"rows": [{"symbol": "AAA", "relativeVolume": 8, "price": 5, "averageVolume": 900000,
                                                 "marketCap": 1e9, "change": 30, "gap": 12, "asOf": "t"}], "asOf": {}}})
    r = run(sd, "squeeze")  # no fake for short-interest
    assert any("short-interest" in e["tool"] for e in r["errors"])  # never a silent fallback
    assert r["candidates"][0]["values"]["float_proxy_small"] is True and any("proxy" in s for s in r["source_tools"])


def test_ipo_adds_upcoming_deals_and_recent_listings_above_the_ipo_price(sd):
    sd.FAKE["ipo-watch"] = {"asOf": "t", "watch": [], "filings": [], "ipoCalendar": [],
                            "ipoUpcoming": [{"symbol": "RZRA", "company": "Rezera Inc.", "date": "2026-11-12", "price": "11.00-13.00", "amount": "$249M"}]}
    row = lambda s, days, pct: {"symbol": s, "name": s + " Inc", "pricedDate": "2026-08-01", "ipoPrice": 10.0, "currentPrice": 10 * (1 + pct / 100),
                                "pctVsIpo": pct, "daysSinceListing": days, "priceStale": False, "asOf": "t"}
    sd.FAKE["recent-ipos"] = {"rows": [row("NEWU", 10, 20.0), row("OLDUP", 90, 15.0), row("OLDDN", 120, -30.0), row("MIDUP", 50, 5.0)]}
    r = run(sd, "ipo")
    kinds = {c["symbol"]: c["values"]["kind"] for c in r["candidates"]}
    assert kinds == {"RZRA": "upcoming", "MIDUP": "recent_listing", "OLDUP": "recent_listing"}  # NEWU: under 35 days; OLDDN: below the IPO price
    assert [c["symbol"] for c in r["candidates"]][1:] == ["MIDUP", "OLDUP"]  # most recent first
    assert {"flag": "pct_vs_ipo_price", "symbol": "OLDDN", "value": -30.0, "threshold": 0, "passed": False} in r["flags"]
    assert next(a for a in sd.CALLS if a[0] == "recent-ipos")[1:] == ["--months", "12"]
    assert r["errors"] == []
