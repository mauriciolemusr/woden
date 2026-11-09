"""Lane hB (R3 D2 sector labels, D3 prescreen DEFEND demotion). Offline: no network, bars and the sector tool are injected."""
import datetime as dt
import importlib.util
import json
import sys

from _woden_scripts import SCRIPTS, need

need("merge_scouts.py")
need("r2_prescreen.py")
sys.path.insert(0, str(SCRIPTS))


def _load(name, file):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / file)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


ms = _load("merge_scouts_hB", "merge_scouts.py")
ps = _load("r2_prescreen_hB", "r2_prescreen.py")
TODAY = dt.date(2026, 11, 9)


# ------------------------------------------------------------------ D2
def test_upbd_maps_to_xly_even_when_the_feed_says_technology():
    assert ms.resolve_bucket("UPBD", "Technology", "Software - Application") == ("XLY", "override")
    # the industry table alone fixes rental / education names the feed labels with another sector
    assert ms.resolve_bucket("ZZZ", "Industrials", "Rental & Leasing Services") == ("XLY", "industry")
    assert ms.resolve_bucket("ZZZ", "Consumer Defensive", "Education & Training Services") == ("XLY", "industry")
    assert ms.resolve_bucket("ZZZ", "Healthcare", "Biotechnology") == ("XLV", "sector")
    # the merge uses it for a pick whose rows and lookup say Technology
    g = ms.merge({"insiders": [{"symbol": "UPBD", "signal": "LONG", "values": {"sector": "Technology"}}]},
                 {"max_picks": 5}, {}, "2026-11-09", {"UPBD": "XLK"})["picked"][0]
    assert g["sector"] == "XLY"


def test_cache_recheck_rewrites_a_wrong_entry_and_keeps_a_backup(tmp_path):
    state = tmp_path / "workspace" / "state"
    state.mkdir(parents=True)
    old = {"version": 1, "symbols": {
        "IREN": {"sector": "Financial", "as_of": "2026-11-09"},
        "LRN": {"sector": "Consumer Defensive", "as_of": "2026-11-09"},
        "AN": {"sector": "Consumer Cyclical", "as_of": "2026-11-09"}}}
    (state / "sector_cache.json").write_text(json.dumps(old), encoding="utf-8")
    changed = ms.recheck_sector_cache(str(tmp_path).replace("\\", "/"), {"AN": "Auto & Truck Dealerships"}, TODAY)
    assert {(c["symbol"], c["old"], c["new"]) for c in changed} == {("IREN", "XLF", "XLK"), ("LRN", "XLP", "XLY")}
    new = json.loads((state / "sector_cache.json").read_text(encoding="utf-8"))
    assert new["version"] == 2 and new["symbols"]["IREN"]["bucket"] == "XLK"
    assert new["symbols"]["AN"] == {"sector": "Consumer Cyclical", "industry": "Auto & Truck Dealerships",
                                    "bucket": "XLY", "rule": "sector", "as_of": "2026-11-09"}
    assert json.loads((state / "sector_cache.json.bak-20261109-hB").read_text(encoding="utf-8")) == old


# ------------------------------------------------------------------ D3
def bars(n=260, drift=0.0, last_jump=0.0):
    """n daily bars: flat at 100 plus `drift` per day, a high-low range of 2, and a last close `last_jump` above the trend."""
    out = []
    for i in range(n):
        c = 100.0 + drift * i + (last_jump if i == n - 1 else 0.0)
        out.append({"date": (dt.date(2026, 1, 1) + dt.timedelta(days=i)).isoformat(), "open": c, "high": c + 1, "low": c - 1, "close": c})
    return out


FALLING = bars(drift=-0.2)           # SMA200 slopes down
EXTENDED = bars(last_jump=15.0)      # flat SMA200, close ~ 15 over SMA20 with ATR ~ 2.4+ -> > 2 ATR
HEALTHY = bars(drift=0.1)            # rising SMA200, close at the trend


def pick(sym, n_ind=1, direction="LONG", usd=1_000_000):
    return {"symbol": sym, "direction": direction, "n_independent": n_ind, "n_angles": n_ind,
            "rows": [{"angle": "insiders", "values": {"total_value_usd": usd, "n_insiders": 2}}]}


def run(picks, series, stance):
    return ps.prescreen({"picked": picks}, {"prescreen": True, "min_strike_oi": 100, "max_spread_pct_mid": 30,
                                            "skip_after_no_runs": 2}, {"options": {"newOptionsAllowed": True, "headroomUsd": 500}},
                        lambda s: [], TODAY, quotes_fn=lambda syms: {}, expirations_fn=lambda s: (None, "x"),
                        chain_fn=lambda *a: (None, "x"), now=dt.datetime(2026, 11, 9, 5, 0, tzinfo=ps.CT),
                        stance=stance, bars_fn=lambda s: series[s])


def test_defend_demotes_a_falling_sma200_long_and_an_extended_long_after_the_healthy_one():
    picks = [pick("FALL", usd=9_000_000), pick("EXT", usd=8_000_000), pick("OKAY", usd=100_000)]
    res = run(picks, {"FALL": FALLING, "EXT": EXTENDED, "OKAY": HEALTHY}, "DEFEND")
    assert [k["sym"] for k in res["order"]] == ["OKAY", "FALL", "EXT"]  # demoted keep strength order among themselves
    by = {k["sym"]: k for k in res["order"]}
    assert "falling SMA200" in by["FALL"]["demoted"] and "ATR over SMA20" not in by["FALL"]["demoted"]
    assert "ATR over SMA20" in by["EXT"]["demoted"] and "falling SMA200" not in by["EXT"]["demoted"]
    assert "demoted" not in by["OKAY"]
    assert "demoted: DEFEND: falling SMA200" in ps.render(res)


def test_no_demotion_outside_defend_and_multi_source_keeps_its_place():
    picks = [pick("FALL", usd=9_000_000), pick("OKAY", usd=100_000)]
    for stance in ("SELECTIVE", "PRESS", None):
        res = run(picks, {"FALL": FALLING, "OKAY": HEALTHY}, stance)
        assert [k["sym"] for k in res["order"]] == ["FALL", "OKAY"]
        assert not any(k.get("demoted") for k in res["order"])
    res = run([pick("MULTI", n_ind=2, usd=10_000), pick("OKAY", usd=100_000)], {"MULTI": FALLING, "OKAY": HEALTHY}, "DEFEND")
    assert [k["sym"] for k in res["order"]] == ["MULTI", "OKAY"] and "demoted" not in res["order"][0]
