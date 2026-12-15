"""scout_data.py (lane scA): angle families, the --all runner, the --as-scout fallback. Offline: tools are faked."""
import datetime as dt
import importlib.util
import json
import os

import pytest

from _woden_scripts import need

NOW = dt.datetime(2026, 11, 9, 8, 0, tzinfo=dt.timezone(dt.timedelta(hours=-6)))


@pytest.fixture()
def sd(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("scout_data_under_test", need("scout_data.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    ws = tmp_path / "ws"
    for d in ("state", "regime", "radar", "data/cache/screens"):
        (ws / d).mkdir(parents=True)
    monkeypatch.setattr(m, "WS", str(ws))
    monkeypatch.setattr(m, "SCOUT_ROOT", str(ws / "research" / "scout"))
    m.FAKE = {}

    def fake_wd(args, timeout):
        cmd = args[0]
        if cmd not in m.FAKE:
            return None, f"no fake for {cmd}"
        v = m.FAKE[cmd]
        return (v if isinstance(v, dict) and "ok" in v else {"ok": True, "data": v, "warnings": []}), None
    monkeypatch.setattr(m, "run_wd", fake_wd)
    return m


def cfg_for(sd, **over):
    """A small config: the real file when present, else a minimal one for the angle under test."""
    real = os.path.join(r"C:\Users\you\AppData\Local\hermes\profiles\woden\workspace\state", "scout_config.json")
    if not os.path.exists(real):
        pytest.skip("scout_config.json not found")
    cfg = json.load(open(real, encoding="utf-8"))
    for angle, vals in over.items():
        cfg["angles"][angle]["thresholds"].update(vals)
    return cfg


def write(sd, rel, obj):
    p = os.path.join(sd.WS, *rel.split("/"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(obj, f)


def run(sd, angle, cfg):
    return sd.run_angle(angle, cfg, "2026-11-09", "0800", sd.Shared(), NOW)


def test_config_has_all_15_angles_with_named_thresholds(sd):
    cfg = cfg_for(sd)
    assert sorted(cfg["angles"]) == sorted(sd.ANGLES) and len(sd.ANGLES) == 15
    assert cfg["merge"]["max_picks"] == 15 and cfg["pitch"]["min_angles_agree"] == 2
    for a, v in cfg["angles"].items():
        assert v["thresholds"] and v["threshold_sources"].keys() >= v["thresholds"].keys() - {"seed_from_radar"}, a


def test_unusual_volume_filters_log_flags_and_carry_provenance(sd):
    row = lambda s, rv, px=20.0: {"symbol": s, "relativeVolume": rv, "price": px, "averageVolume": 900000, "marketCap": 5e9,
                                  "change": 4.0, "gap": 1.0, "volume": 5000000, "asOf": "2026-11-09T01:00:00-05:00"}
    sd.FAKE["universe"] = {"symbols": ["AAA", "BBB"], "count": 2}
    sd.FAKE["unusual-volume"] = {"rows": [row("AAA", 6.0), row("BBB", 1.2), row("ZZZ", 9.0)], "asOf": {"finviz_screener": "t"}}
    r = run(sd, "unusual_volume", cfg_for(sd))
    assert [c["symbol"] for c in r["candidates"]] == ["AAA"]  # BBB low rel volume, ZZZ not optionable
    c = r["candidates"][0]
    assert c["values"]["rel_volume"] == 6.0 and c["source"] and c["asOf"]
    assert {"flag": "rel_volume", "symbol": "BBB", "value": 1.2, "threshold": 2.0, "passed": False} in r["flags"]
    assert r["errors"] == [] and r["thresholds"]["min_rel_volume"] == 2.0


def test_tool_failure_is_an_errors_row_not_a_silent_empty_list(sd):
    r = run(sd, "ipo", cfg_for(sd))  # no fake for ipo-watch
    assert r["candidates"] == [] and any("ipo-watch" in e["tool"] and "no fake" in e["error"] for e in r["errors"])


def test_insiders_cluster_from_db_rows(sd, monkeypatch):
    rows = [{"symbol": "AAA", "issuer": "A Inc", "insider": f"P{i}", "title": "Director", "txn_date": "2026-11-05", "code": "P",
             "shares": 100, "price": 10, "value": 50000.0, "filed_at": "2026-11-06T10:00:00-05:00", "url": "u", "source": "s", "as_of": "x"}
            for i in range(2)]
    rows.append(dict(rows[0], symbol="BBB", insider="Q", value=20000.0))  # one small buy: no cluster, under 100k total
    monkeypatch.setattr(sd, "db_insiders", lambda c, cutoff: (rows, "2026-11-09T07:00:00-06:00", None))
    sd.FAKE["universe"] = {"symbols": ["AAA", "BBB"]}
    r = run(sd, "insiders", cfg_for(sd))
    assert [c["symbol"] for c in r["candidates"]] == ["AAA"]
    v = r["candidates"][0]["values"]
    assert v["n_insiders"] == 2 and v["total_value_usd"] == 100000 and v["cluster"] is True


def test_unusual_options_premium_dte_and_mid_filters(sd):
    exp = lambda d: (NOW.date() + dt.timedelta(days=d)).isoformat()
    k = lambda typ, d, vol, oi, mid: {"type": typ, "expiry": exp(d), "strike": 10, "volume": vol, "openInterest": oi,
                                      "volOiRatio": round(vol / oi, 2), "mid": mid, "ivPct": 50}
    chain = {"symbol": "AAA", "status": "ok", "nearPrice": 10, "expiries": [{"callVolume": 9000, "putVolume": 100}],
             "contracts": [k("CALL", 14, 2000, 100, 2.0),    # premium 400k, DTE 14: passes
                           k("CALL", 0, 9000, 100, 5.0),     # 0DTE: dropped
                           k("PUT", 14, 900, 100, 0.03)]}    # mid < 0.05: dropped
    low = {"symbol": "BBB", "status": "ok", "nearPrice": 10, "expiries": [], "contracts": [k("CALL", 14, 600, 100, 0.5)]}  # premium 30k
    sd.FAKE.update({"universe": {"symbols": ["AAA", "BBB"]}, "unusual-volume": {"rows": [], "asOf": {}},
                    "earnings-window": {"rows": [], "asOf": "t"}, "news-scan": {"rows": []}, "unusual-options": {"rows": [chain, low]}})
    cfg = cfg_for(sd)
    write(sd, "radar/scan-latest.json", {"unusualFlow": {"names": {"AAA": {}, "BBB": {}}}, "candidatesTop": []})
    write(sd, "data/cache/screens/s1-latest.json", {"asOf": NOW.isoformat(), "rows": []})
    write(sd, "data/cache/screens/s4-latest.json", {"asOf": NOW.isoformat(), "rows": []})
    r = run(sd, "unusual_options", cfg)
    assert [c["symbol"] for c in r["candidates"]] == ["AAA"]
    top = r["candidates"][0]["values"]["top_contract"]
    assert top["premium_usd"] == 400000 and top["dte"] == 14 and r["candidates"][0]["values"]["skew"] == "calls"


def test_chart_joins_s1_rows_with_radar_and_swing_hits(sd, monkeypatch):
    write(sd, "data/cache/screens/s1-latest.json", {"asOf": NOW.isoformat(), "rows": [
        {"sym": "AAA", "px": 10, "rs20": 3.0, "rs60": 5.0, "above200": True, "distToZoneAtr": 0.2, "nearZone": ["SMA20"]},
        {"sym": "BBB", "px": 10, "rs20": -1.0, "rs60": 5.0, "above200": True, "distToZoneAtr": 0.2}]})
    write(sd, "radar/scan-latest.json", {"asOfCT": "t", "candidatesTop": [
        {"sym": "AAA", "side": "CALL", "setup": "breakout", "score": 8.0, "tags": []}]})
    sd.FAKE["technicals"] = {"rsi14": 55, "trend": {"label": "up"}, "volume": {"ratio": 1.1}, "range52w": {}, "breakout": {}, "asOf": "d"}
    monkeypatch.setattr(sd, "swing_results", lambda c, cap=300: {"hits": [], "stats": {}})
    r = run(sd, "chart", cfg_for(sd))
    assert [c["symbol"] for c in r["candidates"]] == ["AAA"]
    v = r["candidates"][0]["values"]
    assert v["radar_setup"] == "breakout" and v["rsi14"] == 55
    assert any(f["symbol"] == "BBB" and f["flag"] == "s1_rs20" and not f["passed"] for f in r["flags"])


def test_value_screen_thresholds(sd):
    write(sd, "data/cache/screens/value-latest.json", {"asOf": NOW.isoformat(), "rows": [
        {"sym": "AAA", "fcfYieldPct": 9.0, "netDebtEbitda": 1.0, "revenueGrowthPct": 4.0, "marketCap": 5e9, "fyEndAgeDays": 100},
        {"sym": "BBB", "fcfYieldPct": 9.0, "netDebtEbitda": None, "revenueGrowthPct": 4.0, "marketCap": 5e9, "fyEndAgeDays": 100}]})
    sd.FAKE["universe"] = {"symbols": ["AAA", "BBB"]}
    r = run(sd, "value", cfg_for(sd))
    assert [c["symbol"] for c in r["candidates"]] == ["AAA"]  # missing net debt fails its check


def test_sector_units_and_leaders(sd):
    write(sd, "regime/regime-latest.json", {"asOf": NOW.isoformat(), "sectorMap": {
        "XLV": {"label": "LEADING", "rs20": 10, "turning": False}, "XLK": {"label": "LAGGING", "rs20": -9, "turning": False},
        "XLU": {"label": "NEUTRAL", "rs20": 0, "turning": False}}})
    write(sd, "data/cache/screens/s1-latest.json", {"asOf": NOW.isoformat(), "rows": [
        {"sym": "LLY", "sector": "XLV", "rs20": 12.0, "rs60": 9, "px": 800}]})
    r = run(sd, "sector", cfg_for(sd))
    got = {c["symbol"]: c["values"] for c in r["candidates"]}
    assert set(got) == {"XLV", "XLK", "LLY"} and got["XLK"]["side_hint"] == "puts" and got["LLY"]["kind"] == "sector_leader"


def test_smallcap_band_oi_and_swing_hit(sd, monkeypatch):
    fv = lambda s, cap, rv: {"symbol": s, "marketCap": cap, "price": 10, "averageVolume": 500000, "relativeVolume": rv,
                             "change": 5, "gap": 1, "volume": 1, "asOf": "t"}
    sd.FAKE.update({"universe": {"symbols": ["SML", "BIG", "THN"]},
                    "unusual-volume": {"rows": [fv("SML", 1e9, 4.0), fv("BIG", 9e9, 4.0), fv("THN", 1e9, 5.0)], "asOf": {}},
                    "earnings-window": {"rows": [], "asOf": "t"},
                    "unusual-options": {"rows": [{"symbol": "SML", "expiries": [{"callOpenInterest": 4000, "putOpenInterest": 3500}]},
                                                 {"symbol": "THN", "expiries": [{"callOpenInterest": 10, "putOpenInterest": 5}]}]},
                    "technicals": {"asOf": "d"}})
    monkeypatch.setattr(sd, "swing_results", lambda c, cap=300: {"hits": [], "stats": {}})
    monkeypatch.setattr(sd, "near_money_oi", lambda c, items, **k: {s: {"oi": 500, "expiry": "2026-12-18"} for s, _ in items})  # fxB: chains faked
    r = run(sd, "smallcap", cfg_for(sd))
    assert [c["symbol"] for c in r["candidates"]] == ["SML"]  # BIG over $5B, THN has no real OI
    assert r["candidates"][0]["values"]["option_open_interest"] == 7500


def test_squeeze_says_it_is_a_proxy(sd):
    sd.FAKE.update({"universe": {"symbols": ["AAA"]}, "quote": {"rows": [{"symbol": "AAA", "sharesOutstanding": 20e6}]},
                    "unusual-volume": {"rows": [{"symbol": "AAA", "relativeVolume": 8, "price": 5, "averageVolume": 900000,
                                                 "marketCap": 1e9, "change": 30, "gap": 12, "asOf": "t"}], "asOf": {}}})
    r = run(sd, "squeeze", cfg_for(sd))
    v = r["candidates"][0]["values"]
    assert v["float_proxy_small"] is True and "no short-interest" in v["basis"]
    assert any("proxy" in s for s in r["source_tools"])


def test_puts_breakdown_form_from_bars(sd, monkeypatch):
    bars = [{"date": f"d{i:03d}", "open": 100, "high": 101, "low": 99, "close": 100.0, "volume": 1000} for i in range(260)]
    bars[-1] = {"date": "d260", "open": 99, "high": 99, "low": 97, "close": 98.0, "volume": 3000}  # 1% under the 10d low, 3x volume
    write(sd, "regime/spdr-sector-map.json", {"symbols": {"AAA": "XLK"}})
    write(sd, "radar/scan-latest.json", {"candidatesTop": []})
    monkeypatch.setattr(sd, "bars_cache_scan", lambda syms, t: ([{"symbol": "AAA", "rows": bars}], 0))
    monkeypatch.setattr(sd, "swing_results", lambda c, cap=300: {"hits": [], "stats": {}})
    r = run(sd, "puts", cfg_for(sd))
    v = r["candidates"][0]["values"]
    assert r["candidates"][0]["symbol"] == "AAA" and v["form"] == "breakdown" and v["volume_ratio"] == 3.0


def test_macro_rows_and_bottom_row_flags(sd):
    sd.FAKE["bottom-pack"] = {"asOf": "t", "indexes": [{"symbol": "SPY", "price": 700, "pctToday": 1.5, "vsSma200Pct": 1.0}],
                              "drivers": [], "crossAsset": [], "volumePace": [{"symbol": "SPY", "pace": 2.6, "basis": "last_session"}],
                              "putCall": [{"symbol": "SPY", "expiries": [{"callVolume": 100, "putVolume": 130, "putCallVolume": 1.3, "expiry": "e"}]}],
                              "vix": {"vix": {"close": 20}, "vix3m": {"close": 22}, "vixVix3m": 0.9}, "breadth": {}}
    sd.FAKE["macro"] = {"treasury": {"y2": 4.5, "y10": 4.8, "spread10y2y": 0.3, "asOf": "d"}, "vixRegime": {"regime": "contango"}}
    write(sd, "regime/regime-latest.json", {"asOf": NOW.isoformat(), "sectors": [{"etf": "XLK", "px": 1, "rs20": 2}]})
    r = run(sd, "macro", cfg_for(sd))
    syms = [c["symbol"] for c in r["candidates"]]
    assert {"SPY", "^VIX", "US10Y", "XLK"} <= set(syms)
    flags = {(f["symbol"], f["flag"]): f["passed"] for f in r["flags"]}
    assert flags[("SPY", "B2_capitulation_volume_pace")] and flags[("^VIX", "B6_vix_vix3m_below")]


def test_run_all_writes_15_raw_files_with_the_contract_keys(sd, tmp_path, monkeypatch):
    calls = []

    def fake_angle(c):
        calls.append(c.angle)
        c.add("AAA", {"x": 1}, "src", "t")
    cfg = cfg_for(sd)
    monkeypatch.setattr(sd, "FUNCS", {a: fake_angle for a in sd.ANGLES})
    out = str(tmp_path / "out")
    res = sd.run_all(cfg, "2026-11-09", "0800", workers=6, out_dir=out, now=NOW)
    assert sorted(calls) == sorted(sd.ANGLES) and len(res) == 15
    for a in sd.ANGLES:
        raw = json.load(open(os.path.join(out, "2026-11-09", "raw", a + ".json"), encoding="utf-8"))
        assert {"angle", "run", "asOf", "source_tools", "thresholds", "candidates", "flags", "errors"} <= set(raw)
        assert raw["candidates"][0] == {"symbol": "AAA", "values": {"x": 1}, "source": "src", "asOf": "t"}
    assert "angle" in sd.runtime_table(res)


def test_angle_crash_becomes_an_errors_row(sd, monkeypatch):
    def boom(c):
        raise RuntimeError("tool exploded")
    monkeypatch.setitem(sd.FUNCS, "ipo", boom)
    r = run(sd, "ipo", cfg_for(sd))
    assert r["candidates"] == [] and "tool exploded" in r["errors"][0]["error"]


def test_as_scout_fallback_writes_contract_scout_files(sd, tmp_path):
    raw = {"angle": "unusual_volume", "run": "0800", "candidates": [
        {"symbol": f"S{i}", "values": {"rel_volume": 5 + i, "change_pct": 4.0, "price": 10}, "source": "src", "asOf": "t"} for i in range(14)]}
    out = str(tmp_path / "out")
    os.makedirs(os.path.join(out, "2026-11-09", "raw"))
    json.dump(raw, open(os.path.join(out, "2026-11-09", "raw", "unusual_volume.json"), "w"))
    res = sd.write_scouts("2026-11-09", "0800", cfg_for(sd), ["unusual_volume", "puts"], out, NOW)
    assert res[0][1] == 10 and res[1][1] is None  # top 10 rows; a missing raw file is reported, not hidden
    s = json.load(open(os.path.join(out, "2026-11-09", "unusual_volume.json"), encoding="utf-8"))
    assert s["schema"] == "woden-reports.v1" and s["report_type"] == "scout" and s["agent_role"] == "script-fallback"
    assert s["angle"] == "unusual_volume" and s["run"] == "0800" and s["session_id"] and s["written_at"]
    assert len(s["rows"]) == 10 and s["rows"][0]["signal"] == "LONG"
    assert s["rows"][0]["why_interesting"].startswith("unusual_volume") and "rel_volume=5" in s["rows"][0]["why_interesting"]
    assert {"symbol", "signal", "values", "source", "asOf", "why_interesting"} == set(s["rows"][0])


def test_fallback_signals_by_angle(sd):
    assert sd.fallback_signal("puts", {}) == "SHORT" and sd.fallback_signal("insiders", {}) == "LONG"
    assert sd.fallback_signal("unusual_options", {"skew": "puts"}) == "SHORT"
    assert sd.fallback_signal("macro", {}) == "WATCH" and sd.fallback_signal("sector", {"side_hint": "puts"}) == "SHORT"
