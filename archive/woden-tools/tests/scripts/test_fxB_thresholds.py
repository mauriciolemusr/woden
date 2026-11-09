"""Lane fxB: scout_data.py enforces every configured threshold (SCOUT-FIX-4) and small-cap option liquidity (SCOUT-FIX-5-DATA).
Offline: woden-data and woden-etrade are faked. Config = the real scout_config.json (skipped when absent)."""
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
    spec = importlib.util.spec_from_file_location("scout_data_fxB", need("scout_data.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    ws = tmp_path / "ws"
    for d in ("state", "regime", "radar", "data/cache/screens"):
        (ws / d).mkdir(parents=True)
    monkeypatch.setattr(m, "WS", str(ws))
    monkeypatch.setattr(m, "SCOUT_ROOT", str(ws / "research" / "scout"))
    m.FAKE, m.ET = {}, {}

    def fake_wd(args, timeout):
        if args[0] not in m.FAKE:
            return None, f"no fake for {args[0]}"
        return {"ok": True, "data": m.FAKE[args[0]], "warnings": []}, None

    def fake_et(args, timeout):
        key = args[0]
        if key not in m.ET:
            return None, f"no et fake for {key}"
        v = m.ET[key]
        return {"ok": True, "data": v(args) if callable(v) else v}, None

    monkeypatch.setattr(m, "run_wd", fake_wd)
    monkeypatch.setattr(m, "run_et", fake_et)
    monkeypatch.setattr(m, "swing_results", lambda c, cap=300: {"hits": [], "stats": {}})
    return m


def cfg():
    if not os.path.exists(STATE):
        pytest.skip("scout_config.json not found")
    return json.load(open(STATE, encoding="utf-8"))


def run(sd, angle):
    return sd.run_angle(angle, cfg(), "2026-11-09", "0800", sd.Shared(), NOW)


def flag(r, sym, name):
    return next((f for f in r["flags"] if f["symbol"] == sym and f["flag"].startswith(name)), None)


def uv(sym, gap=6.0, cap=1e9, rv=4.0, price=10.0):
    return {"symbol": sym, "relativeVolume": rv, "change": 8.0, "gap": gap, "price": price, "marketCap": cap,
            "averageVolume": 900000, "asOf": "t"}


def si(sym):
    return {"symbol": sym, "si_pct_float": 30.0, "days_to_cover": 6.0, "price": 10.0, "stale": False, "source": "x", "asOf": "t"}


# ---- defect 4: squeeze --------------------------------------------------------------------------


@pytest.mark.parametrize("path", ["short_interest", "proxy"])
def test_squeeze_gap_below_min_gap_pct_is_dropped_and_flagged(sd, path):
    sd.FAKE["universe"] = {"symbols": ["GOOD", "LOWG"]}
    sd.FAKE["unusual-volume"] = {"rows": [uv("GOOD", gap=9.0), uv("LOWG", gap=1.0)], "asOf": {}}
    sd.FAKE["quote"] = {"rows": [{"symbol": "GOOD", "sharesOutstanding": 20e6}]}
    if path == "short_interest":
        sd.FAKE["short-interest"] = {"rows": [si("GOOD"), si("LOWG")]}
    r = run(sd, "squeeze")
    assert [c["symbol"] for c in r["candidates"]] == ["GOOD"]
    f = flag(r, "LOWG", "gap_pct")
    assert f["passed"] is False and f["value"] == 1.0 and f["threshold"] == 5.0


@pytest.mark.parametrize("path", ["short_interest", "proxy"])
def test_squeeze_market_cap_below_min_is_dropped_and_flagged(sd, path):
    sd.FAKE["universe"] = {"symbols": ["GOOD", "TINY"]}
    sd.FAKE["unusual-volume"] = {"rows": [uv("GOOD"), uv("TINY", cap=150e6)], "asOf": {}}
    sd.FAKE["quote"] = {"rows": [{"symbol": "GOOD", "sharesOutstanding": 20e6}]}
    if path == "short_interest":
        sd.FAKE["short-interest"] = {"rows": [si("GOOD"), si("TINY")]}
    r = run(sd, "squeeze")
    assert [c["symbol"] for c in r["candidates"]] == ["GOOD"]
    f = flag(r, "TINY", "market_cap_min_usd")
    assert f["passed"] is False and f["value"] == 150e6 and f["threshold"] == 300e6


def test_squeeze_short_interest_name_with_no_unusual_volume_row_is_dropped(sd):
    sd.FAKE["universe"] = {"symbols": ["NOROW"]}
    sd.FAKE["unusual-volume"] = {"rows": [], "asOf": {}}
    sd.FAKE["short-interest"] = {"rows": [si("NOROW")]}
    r = run(sd, "squeeze")
    assert r["candidates"] == [] and flag(r, "NOROW", "gap_pct")["passed"] is False  # a missing value fails the check


# ---- defect 4: earnings -------------------------------------------------------------------------


def test_earnings_min_num_estimates_holds_even_for_the_most_anticipated_list(sd):
    row = lambda s, n: {"symbol": s, "date": "2026-11-10", "time": "AMC", "marketCap": 50e9, "numEstimates": n, "epsEstimate": 1.0}
    sd.FAKE["earnings-window"] = {"rows": [row("OK5", 5), row("FEW4", 4), row("ANT4", 4)], "asOf": "t"}
    sd.FAKE["earnings"] = {"rows": []}
    with open(os.path.join(sd.WS, "radar", "scan-latest.json"), "w", encoding="utf-8") as f:
        json.dump({"earningsAhead": {"names": [{"sym": "ANT4", "anticipatedRank": 1}]}, "candidatesTop": []}, f)
    r = run(sd, "earnings")
    assert [c["symbol"] for c in r["candidates"]] == ["OK5"]  # NU case: 4 estimates, on the anticipated list, still dropped
    f = flag(r, "FEW4", "num_estimates")
    assert f["passed"] is False and f["value"] == 4 and f["threshold"] == 5


# ---- defect 4: unusual_options ------------------------------------------------------------------


def test_unusual_options_contract_under_min_dte_is_dropped_and_flagged(sd):
    exp = lambda d: (NOW.date() + dt.timedelta(days=d)).isoformat()
    k = lambda d: {"type": "CALL", "strike": 100, "expiry": exp(d), "volume": 2000, "openInterest": 100, "volOiRatio": 20.0, "mid": 2.0}
    sd.FAKE["unusual-options"] = {"rows": [
        {"symbol": "NEAR", "status": "ok", "contracts": [k(7)], "expiries": []},
        {"symbol": "FAR", "status": "ok", "contracts": [k(7), k(14)], "expiries": []}]}
    sd.FAKE["universe"] = {"symbols": ["NEAR", "FAR"]}
    sd.FAKE["unusual-volume"] = {"rows": [uv("NEAR"), uv("FAR")], "asOf": {}}
    r = run(sd, "unusual_options")
    assert [c["symbol"] for c in r["candidates"]] == ["FAR"]
    assert r["candidates"][0]["values"]["top_contract"]["dte"] == 14 and r["candidates"][0]["values"]["n_unusual_contracts"] == 1
    f = flag(r, "NEAR", "min_dte")
    assert f["passed"] is False and f["value"] == 7 and f["threshold"] == 10


# ---- defect 4 audit: ipo watch rows -------------------------------------------------------------


def test_ipo_watch_row_with_an_old_filing_is_dropped_and_flagged(sd):
    day = lambda d: (NOW.date() - dt.timedelta(days=d)).isoformat()
    sd.FAKE["ipo-watch"] = {"asOf": "t", "ipoCalendar": [], "ipoUpcoming": [],
                            "watch": [{"key": "fresh", "name": "Fresh Co"}, {"key": "stale", "name": "Stale Co"}],
                            "filings": [{"key": "fresh", "company": "Fresh Co", "form": "S-1", "filed": day(5)},
                                        {"key": "stale", "company": "Stale Co", "form": "S-1", "filed": day(90)}]}
    sd.FAKE["recent-ipos"] = {"rows": []}
    r = run(sd, "ipo")
    assert [c["symbol"] for c in r["candidates"]] == ["FRESH"]
    f = flag(r, "stale", "recent_filing_days")
    assert f["passed"] is False and f["value"] == 90 and f["threshold"] == 30


# ---- defect 5 (data side): smallcap option liquidity --------------------------------------------


def smallcap_fakes(sd, oi_by_symbol):
    names = list(oi_by_symbol)
    sd.FAKE.update({"universe": {"symbols": names}, "earnings-window": {"rows": [], "asOf": "t"}, "technicals": {"asOf": "d"},
                    "unusual-volume": {"rows": [uv(s, cap=1e9, rv=5.0) for s in names], "asOf": {}},
                    "unusual-options": {"rows": [{"symbol": s, "expiries": [{"callOpenInterest": o // 2, "putOpenInterest": o // 2}]}
                                                 for s, o in oi_by_symbol.items()]}})


def chain(strikes_oi):
    """E*TRADE chains fake: {strike: openInterest}, call side only."""
    pairs = [{"Call": {"strikePrice": s, "openInterest": o}, "Put": {"strikePrice": s, "openInterest": 0}} for s, o in strikes_oi.items()]
    return lambda args: {"pairs": pairs}


def exps(sd):
    sd.ET["expirations"] = {"expirations": [{"date": (NOW.date() + dt.timedelta(days=d)).isoformat()} for d in (5, 12, 19, 47)]}


def test_smallcap_total_option_oi_below_min_is_dropped_and_flagged(sd):
    smallcap_fakes(sd, {"DEEP": 9000, "THIN": 2000})
    exps(sd)
    sd.ET["chains"] = chain({10.0: 300})
    r = run(sd, "smallcap")
    assert [c["symbol"] for c in r["candidates"]] == ["DEEP"]
    f = flag(r, "THIN", "option_open_interest")
    assert f["passed"] is False and f["value"] == 2000 and f["threshold"] == 5000


def test_smallcap_near_money_strike_oi_below_min_is_dropped_and_flagged(sd):
    smallcap_fakes(sd, {"GOOD": 9000, "ARDL": 9000})
    exps(sd)
    calls = []

    def chains(args):
        calls.append(args)
        # spot 10: closest 2 strikes are 10 and 9.5; far strikes hold the OI (the ARDT shape)
        oi = {"GOOD": {10.0: 150, 9.5: 20, 15.0: 5000}, "ARDL": {10.0: 12, 9.5: 20, 15.0: 5000}}[args[1]]
        return chain(oi)(args)
    sd.ET["chains"] = chains
    r = run(sd, "smallcap")
    assert [c["symbol"] for c in r["candidates"]] == ["GOOD"]
    assert r["candidates"][0]["values"]["near_money_strike_oi"] == 150
    f = flag(r, "ARDL", "near_money_strike_oi")
    assert f["passed"] is False and f["value"] == 20 and f["threshold"] == 100
    # nearest expiry >= 14 DTE is the 19-day one, never the 5 or 12 day one
    assert all(a[a.index("--expiry") + 1] == (NOW.date() + dt.timedelta(days=19)).isoformat() for a in calls)


def test_smallcap_chain_checks_only_the_top_candidates(sd):
    names = ["A" + chr(65 + i) for i in range(20)]
    smallcap_fakes(sd, {n: 9000 for n in names})
    exps(sd)
    sd.ET["chains"] = chain({10.0: 500})
    r = run(sd, "smallcap")
    assert r["counts"]["near_money_checked"] == 15 and len(r["candidates"]) == 15
    assert sum(1 for f in r["flags"] if f["flag"] == "near_money_strike_oi" and f["value"] is None and f["passed"] is False) == 5


def test_smallcap_chain_failure_is_an_error_row_and_drops_the_name(sd):
    smallcap_fakes(sd, {"AAA": 9000})
    exps(sd)  # no fake for chains -> error
    r = run(sd, "smallcap")
    assert r["candidates"] == [] and any("woden-etrade chains" in e["tool"] for e in r["errors"])


def test_squeeze_short_interest_name_off_the_unusual_volume_list_uses_quote_gap(sd):
    sd.FAKE["universe"] = {"symbols": ["GAPR", "FLAT"]}
    sd.FAKE["unusual-volume"] = {"rows": [], "asOf": {}}
    sd.FAKE["short-interest"] = {"rows": [si("GAPR"), si("FLAT")]}
    q = lambda s, o: {"symbol": s, "open": o, "previousClose": 10.0, "marketCap": 8e8, "avgVolume3m": 500000, "relativeVolume3m": 3.5, "changePct": 4.0}
    sd.FAKE["quote"] = {"rows": [q("GAPR", 10.8), q("FLAT", 10.1)]}
    r = run(sd, "squeeze")
    assert [c["symbol"] for c in r["candidates"]] == ["GAPR"] and r["candidates"][0]["values"]["gap_pct"] == 8.0
    assert flag(r, "FLAT", "gap_pct")["value"] == 1.0
