"""Lane gB: acceptance r2 fixes 3 (sector lookup + capped UNKNOWN) and 4 (swing_scan feed group) in merge_scouts.py.

Offline. The sector tool call (run_short_interest) is replaced; no network.
"""
import importlib.util
import json

from _woden_scripts import need


def _load(name):
    spec = importlib.util.spec_from_file_location(name + "_gB", need(f"{name}.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ms = _load("merge_scouts")

DAY = "2026-11-09"
GROUPS = {"finviz_unusual_volume": ["smallcap", "squeeze", "unusual_volume"], "regime": ["sector", "macro"],
          "swing_scan": ["smallcap", "earnings", "puts", "chart"]}


def cfg(**over):
    c = {"max_picks": 15, "min_angles_first": 2, "max_per_sector": 4, "min_independent_sources": 2,
         "feed_groups": GROUPS, "require_same_direction": True, "watch_counts_toward_min": False,
         "unknown_sector_is_bucket": True, "insider_pick_max_age_days": 14}
    c.update(over)
    return c


def row(sym, signal="LONG", **vals):
    return {"symbol": sym, "signal": signal, "values": vals, "source": "t", "asOf": DAY, "why_interesting": "fixture"}


def pick(res, sym):
    return next((p for p in res["picked"] if p["symbol"] == sym), None)


def test_insider_name_gets_a_sector_from_the_lookup(tmp_path, monkeypatch):
    calls = []

    def fake(symbols, timeout=90):
        calls.append(list(symbols))
        return [{"symbol": "AN", "sector": "Consumer Cyclical"}, {"symbol": "ZZZ", "sector": None}], ""

    monkeypatch.setattr(ms, "run_short_interest", fake)
    rows_by = {"insiders": [row("AN", last_filed="2026-11-05"), row("ZZZ", last_filed="2026-11-05"),
                            row("BKD", last_filed="2026-11-05", sector="Healthcare")]}
    root = str(tmp_path).replace("\\", "/")
    need_list = ms.symbols_needing_sector(rows_by, cfg(), {})
    assert need_list == ["AN", "ZZZ"]  # BKD has values.sector: no lookup
    looked, warns = ms.lookup_sectors(root, need_list)
    assert looked == {"AN": "XLY"} and any("ZZZ" in w for w in warns)
    res = ms.merge(rows_by, cfg(), {}, DAY, looked)
    assert pick(res, "AN")["sector"] == "XLY" and pick(res, "BKD")["sector"] == "XLV" and pick(res, "ZZZ")["sector"] == "UNKNOWN"
    ms.lookup_sectors(root, need_list)  # second call: AN comes from the cache file
    assert calls == [["AN", "ZZZ"], ["ZZZ"]]
    assert json.load(open(f"{root}/workspace/state/sector_cache.json"))["symbols"]["AN"]["sector"] == "Consumer Cyclical"


def test_spdr_map_beats_row_sector_beats_lookup():
    rows_by = {"puts": [row("AKAM", "SHORT", sector="Consumer Discretionary", swing_setup="x")]}
    res = ms.merge(rows_by, cfg(), {"AKAM": "XLK"}, DAY, {"AKAM": "Energy"})
    assert pick(res, "AKAM")["sector"] == "XLK"
    res = ms.merge(rows_by, cfg(), {}, DAY, {"AKAM": "Energy"})
    assert pick(res, "AKAM")["sector"] == "XLY"


def test_unknown_is_a_capped_bucket_only_when_the_switch_is_on():
    rows_by = {"insiders": [row(f"U{i}", last_filed="2026-11-05") for i in range(6)]}
    on = ms.merge(rows_by, cfg(max_per_sector=4), {}, DAY)
    assert len(on["picked"]) == 4 and on["capped"] == ["U4", "U5"]
    off = ms.merge(rows_by, cfg(max_per_sector=4, unknown_sector_is_bucket=False), {}, DAY)
    assert len(off["picked"]) == 6 and off["capped"] == []


def test_swing_scan_rows_from_three_angles_are_one_source():
    setup = dict(swing_setup="trend-continuation")
    rows_by = {"smallcap": [row("BKD", "SHORT", rel_volume=4.9, **setup)],
               "earnings": [row("BKD", "SHORT", kind="drift", side="PUT", **setup)],
               "puts": [row("BKD", "SHORT", radar_setup="Trend-Continuation", **setup)],
               "chart": [row("BKD", "SHORT", **setup)]}
    p = pick(ms.merge(rows_by, cfg(), {}, DAY), "BKD")
    assert p["n_angles"] == 4 and p["n_independent"] == 1 and p["independent_sources"] == ["swing_scan+finviz_unusual_volume"]
    assert p["direction"] == "SHORT"


def test_earnings_upcoming_row_and_a_different_setup_stay_separate():
    rows_by = {"smallcap": [row("XYZ", "LONG", swing_setup="breakout")],
               "earnings": [row("XYZ", "LONG", kind="upcoming", swing_setup="breakout")]}
    p = pick(ms.merge(rows_by, cfg(), {}, DAY), "XYZ")
    assert p["n_independent"] == 2 and set(p["independent_sources"]) == {"swing_scan+finviz_unusual_volume", "earnings"}
    two = {"chart": [row("QQ", "LONG", swing_setup="trend-pullback")], "puts": [row("QQ", "LONG", swing_setup="breakout")]}
    assert pick(ms.merge(two, cfg(), {}, DAY), "QQ")["n_independent"] == 2


def test_smallcap_counts_once_across_its_two_groups():
    uv_only = {"smallcap": [row("AAA", "LONG", rel_volume=3)], "unusual_volume": [row("AAA", "LONG")]}
    assert pick(ms.merge(uv_only, cfg(), {}, DAY), "AAA")["n_independent"] == 1  # no setup text: finviz group only
    both = {"smallcap": [row("BBB", "LONG", swing_setup="breakout")], "unusual_volume": [row("BBB", "LONG")]}
    p = pick(ms.merge(both, cfg(), {}, DAY), "BBB")  # setup text: the row ties swing_scan and finviz into ONE source
    assert p["n_independent"] == 1 and p["independent_sources"] == ["swing_scan+finviz_unusual_volume"]
    three = {**both, "puts": [row("BBB", "LONG", swing_setup="breakout")]}  # puts shares the setup: still one source
    assert pick(ms.merge(three, cfg(), {}, DAY), "BBB")["n_independent"] == 1
