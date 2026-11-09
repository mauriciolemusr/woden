"""Lane gD (acceptance r2 fixes 6, 7, 8): R2 pre-screen + rank, trigger not_before, prompt wiring.

Offline: chains / quotes / NO history are injected; the watch_reader root is a scratch copy.
"""
import datetime as dt
import importlib.util
import json
import sys

from _woden_scripts import SCRIPTS, need

need("r2_prescreen.py")
need("watch_reader.py")
need("memory_register.py")
need("research_prompt.md")
sys.path.insert(0, str(SCRIPTS))


def _load(name, file):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / file)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


ps = _load("r2_prescreen_gD", "r2_prescreen.py")
wr = _load("watch_reader_gD", "watch_reader.py")

CFG = {"prescreen": True, "min_strike_oi": 100, "max_spread_pct_mid": 30, "skip_after_no_runs": 2}
STATE = {"options": {"newOptionsAllowed": True, "headroomUsd": 578.42}}
TODAY = dt.date(2026, 11, 9)
NOW = dt.datetime(2026, 11, 9, 5, 0, tzinfo=ps.CT)
QUOTE = {"All": {"bid": 57.0, "ask": 59.0}}


def pick(sym, direction="LONG", n_ind=1, **values):
    angle = "insiders" if "total_value_usd" in values else "unusual_volume"
    return {"symbol": sym, "direction": direction, "n_independent": n_ind, "n_angles": n_ind,
            "rows": [{"angle": angle, "values": values}]}


def screen(picks, runs=None, puts=None, cfg=CFG, state=STATE):
    calls = {"chain": 0}

    def chain(sym, exp, px):
        calls["chain"] += 1
        return (puts or {}).get(sym, []), None

    res = ps.prescreen({"picked": picks}, cfg, state, lambda s: (runs or {}).get(s, []), TODAY,
                       quotes_fn=lambda syms: {s: QUOTE for s in syms},
                       expirations_fn=lambda s: (["2026-12-18", "2027-01-15"], None), chain_fn=chain, now=NOW)
    res["calls"] = calls
    return res


def put(strike, bid, ask, oi):
    return {"strikePrice": strike, "bid": bid, "ask": ask, "openInterest": oi}


def no_run(day, at="2026-11-08T10:00:00-06:00", status="NO"):
    return {"key": (day, "X"), "at": dt.datetime.fromisoformat(at), "status": status}


def test_short_with_no_passing_put_is_skipped_and_long_keeps_shares_path():
    bad = [put(55, 3.5, 6.0, 40), put(57.5, 4.0, 9.0, 500), put(60, 9.0, 9.4, 300)]  # OI 40 / spread 77% / cost $920
    res = screen([pick("SHRT", "SHORT", rel_volume=5.0), pick("LNG", "LONG", total_value_usd=1e6, n_insiders=2)],
                 puts={"SHRT": bad})
    assert [k["sym"] for k in res["order"]] == ["LNG"]
    assert res["order"][0]["vehicle_status"] == "shares"
    sk = res["skipped"][0]
    assert sk["sym"] == "SHRT" and sk["kind"] == "no_vehicle" and "no passing put" in sk["reason"]
    good = screen([pick("SHRT", "SHORT", rel_volume=5.0)], puts={"SHRT": [put(55, 3.5, 4.5, 344)]})
    assert good["order"][0]["sym"] == "SHRT" and "OI 344" in good["order"][0]["vehicle"]


def test_short_is_no_vehicle_without_a_chain_call_when_options_are_not_allowed():
    res = screen([pick("SHRT", "SHORT", rel_volume=5.0)], puts={"SHRT": [put(55, 3.5, 4.5, 344)]},
                 state={"options": {"newOptionsAllowed": False, "headroomUsd": 0}})
    assert res["order"] == [] and res["skipped"][0]["kind"] == "no_vehicle" and res["calls"]["chain"] == 0


def test_single_source_picks_rank_by_data_strength_after_multi_source():
    picks = [pick("WEAK"), pick("RV", rel_volume=9.8), pick("BIG", total_value_usd=31_483_168, n_insiders=3),
             pick("SMALL", total_value_usd=1_000_000, n_insiders=2), pick("MULTI", n_ind=2, rel_volume=2.0)]
    res = screen(picks)
    assert [k["sym"] for k in res["order"]] == ["MULTI", "BIG", "SMALL", "RV", "WEAK"]
    by = {k["sym"]: k["strength"] for k in res["order"]}
    assert by["BIG"] == 6.5 and by["RV"] == 2.97 and by["WEAK"] == 0


def test_repeat_no_is_skipped_without_a_new_fact_and_kept_with_one():
    runs = {"AN": [no_run("2026-11-06"), no_run("2026-11-08")]}
    old = pick("AN", total_value_usd=1.4e6, n_insiders=3, last_filed="2026-11-04T16:14:29-05:00")
    res = screen([old], runs=runs)
    assert res["order"] == [] and res["skipped"][0]["kind"] == "repeat_no"
    assert "NO in the last 2 runs" in res["skipped"][0]["reason"]
    new = pick("AN", total_value_usd=1.4e6, n_insiders=3, last_filed="2026-11-09T07:00:00-06:00")
    res = screen([new], runs=runs)
    assert [k["sym"] for k in res["order"]] == ["AN"] and "new dated fact" in res["order"][0]["note"]
    one = screen([old], runs={"AN": [no_run("2026-11-08")]})  # one NO is below skip_after_no_runs
    assert [k["sym"] for k in one["order"]] == ["AN"]
    broken = screen([old], runs={"AN": [no_run("2026-11-06"), no_run("2026-11-07", status="ARMED")]})
    assert [k["sym"] for k in broken["order"]] == ["AN"]  # the NO streak must be trailing


def test_no_history_counts_each_ticker_file_once_and_ignores_review_files(tmp_path):
    ws = tmp_path / "workspace"
    for sub, day, name in (("daily", "2026-11-06", "UPBD.md"), ("dryrun", "2026-11-09", "UPBD.md"),
                           ("dryrun", "2026-11-09", "UPBD-review.md"), ("dryrun", "2026-11-09", "UPBDX.md")):
        d = ws / "research" / sub / day
        d.mkdir(parents=True, exist_ok=True)
        (d / name).write_text("# x\n```json\n%s\n```\n" % json.dumps({"status": "NO"}), encoding="utf-8")
    runs = ps.no_history({"ws": str(ws).replace("\\", "/")}, "UPBD")
    assert [r["status"] for r in runs] == ["NO", "NO"] and ps.trailing_no(runs) == 2


def _armed_root(tmp_path):
    r = tmp_path / "woden"
    (r / "workspace" / "state").mkdir(parents=True)
    (r / "workspace" / "exits").mkdir(parents=True)
    d = r / "workspace" / "research" / "daily" / "2026-11-09"
    d.mkdir(parents=True)
    v = {"sym": "SPY", "status": "ARMED", "trigger": {"type": "touch", "level": 500.5, "expires": "2026-11-20"}}
    (d / "SPY.md").write_text("# SPY\n```json\n%s\n```\n" % json.dumps(v), encoding="utf-8")
    return r


def _quotes(syms):
    q = {"delayed": False, "dateTimeUTC": dt.datetime.now().timestamp() - 5,
         "All": {"lastTrade": 500.0, "bid": 499.99, "ask": 500.01, "low": 499.0, "high": 501.0}}
    return {s: q for s in syms}, None


def test_watch_reader_does_not_fire_at_0845_and_fires_at_0920(tmp_path):
    r = _armed_root(tmp_path)
    P = wr.paths(str(r))
    nobars = lambda s: (None, None)  # noqa: E731
    rc, lines = wr.run_pass(P, wr.now_ct("2026-11-09T08:45:00-06:00"), quotes_fn=_quotes, bars_fn=nobars)
    assert not [x for x in lines if x.startswith("HIT")] and "not_before 09:15 CT" in " ".join(lines)
    assert not (r / "workspace" / "state" / "events.jsonl").exists()
    rc, lines = wr.run_pass(P, wr.now_ct("2026-11-09T09:20:00-06:00"), quotes_fn=_quotes, bars_fn=nobars)
    assert any(x.startswith("HIT armed_hit SPY") for x in lines)
    t, why = wr.norm_trigger({"type": "touch", "level": 1, "not_before": "10:30"})  # a per-trigger value is kept
    assert t["not_before"] == "10:30" and why is None
    assert wr.norm_trigger({"type": "touch", "level": 1, "not_before": "soon"})[0] is None


def test_prompt_wires_prescreen_minus_items_sector_catalysts_and_keeps_the_switch_off():
    text = (SCRIPTS / "research_prompt.md").read_text(encoding="utf-8")
    assert "scripts/r2_prescreen.py --merge" in text and "R2 SLOTS COME FROM ITS `order` LIST" in text
    assert "no_vehicle" in text
    assert "MINUS ITEMS" in text and "IV/RV60" in text and "perf-digest" in text and "ATR extension at trigger" in text
    assert "SECTOR CATALYSTS" in text and "NVDA earnings 11-17" in text and "CT date" in text
    assert "HERMES OUTPUT_SCHEMA SWITCH = OFF" in text and "NEVER pass output_schema to delegate_task" in text
    assert "research/dryrun/<YYYY-MM-DD>/" in text and "A dry run NEVER writes ticker" in text
    assert 'trigger.not_before "09:15"' in text and "vehicle.limit_cap" in text and "limit_cap null" in text
    assert "no gate_order" in text and "send nothing" in text
