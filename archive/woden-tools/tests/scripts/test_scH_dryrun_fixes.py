"""Lane scH: dry-run defects. (1) no tzdata: scout scripts use ct_zone. (2) merge picks the file of this run.

Offline. Scripts live in the Woden profile (not in git); fixtures are built in tmp_path.
"""
import importlib.util
import json
import os
import subprocess
import sys

import pytest

from _woden_scripts import SCRIPTS, need

DAY = "2026-11-06"
NO_TZ = r"""
import sys, types, runpy
z = types.ModuleType('zoneinfo')
class ZoneInfoNotFoundError(KeyError): pass
def ZoneInfo(key): raise ZoneInfoNotFoundError(key)
z.ZoneInfo, z.ZoneInfoNotFoundError = ZoneInfo, ZoneInfoNotFoundError
sys.modules['zoneinfo'] = z
script, mode = sys.argv[1], sys.argv[2]
if mode == 'help':
    sys.argv = [script, '--help']
    runpy.run_path(script, run_name='__main__')
else:
    ns = runpy.run_path(script, run_name='scH_import')
    print(repr(ns['CT']))
"""


def run_no_tz(script, mode):
    need(script)
    return subprocess.run([sys.executable, "-I", "-c", NO_TZ, str(SCRIPTS / script), mode],
                          capture_output=True, text=True, timeout=60)


@pytest.mark.parametrize("script", ["scout_data.py", "merge_scouts.py", "mark_scout_flags.py", "validate_report.py", "gate_pitch.py"])
def test_help_exits_0_without_tzdata(script):
    r = run_no_tz(script, "help")
    assert r.returncode == 0, r.stderr[-400:]


@pytest.mark.parametrize("script", ["scout_data.py", "merge_scouts.py", "mark_scout_flags.py", "validate_report.py"])
def test_ct_is_the_fallback_without_tzdata(script):
    r = run_no_tz(script, "import")
    assert r.returncode == 0, r.stderr[-400:]
    assert "ct_zone.CT" in r.stdout


# ------------------------------------------------------------------ merge file pick
def _load(name):
    spec = importlib.util.spec_from_file_location(name + "_scH", need(f"{name}.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ms = _load("merge_scouts")
sd = _load("scout_data")


def scout(angle, sym, run, written):
    return {"schema": "woden-reports.v1", "report_type": "scout", "angle": angle, "run": run, "written_at": written,
            "session_id": "s-" + run, "agent_role": "scout",
            "rows": [{"symbol": sym, "signal": "LONG", "values": {"x": 1}, "source": "woden-data insiders", "asOf": DAY, "why_interesting": "why " + sym}]}


def raw(angle, sym, run, as_of):
    return {"angle": angle, "run": run, "asOf": as_of, "source_tools": ["t"], "thresholds": {},
            "candidates": [{"symbol": sym, "values": {"v": 1}, "source": "t", "asOf": DAY}], "flags": [], "errors": []}


@pytest.fixture
def root(tmp_path):
    for d in ("regime", "state", "data"):
        (tmp_path / "workspace" / d).mkdir(parents=True)
    return tmp_path


def day_dir(root):
    d = root / "workspace" / "research" / "scout" / DAY
    (d / "raw").mkdir(parents=True, exist_ok=True)
    return d


def put(path, obj):
    path.write_text(json.dumps(obj), encoding="utf-8")


def merge(root, run):
    return ms.build(DAY, run, str(root).replace("\\", "/"), str(root / "workspace" / "data" / "woden.db"), write_db=False)[0]


def test_second_run_merges_run2_files(root):
    d = day_dir(root)
    put(d / "insiders.json", scout("insiders", "OLD", "0705", f"{DAY}T07:05:00-06:00"))
    put(d / "insiders-1205.json", scout("insiders", "NEW", "1205", f"{DAY}T12:05:00-06:00"))
    doc = merge(root, "1205")
    assert [p["symbol"] for p in doc["picked"]] == ["NEW"]
    assert doc["input_files"]["insiders"] == "insiders-1205.json" and doc["inputs"]["insiders"] == "scout"
    assert doc["input_files"]["macro"] is None


def test_run1_merge_still_uses_run1_file(root):
    d = day_dir(root)
    put(d / "insiders.json", scout("insiders", "OLD", "0705", f"{DAY}T07:05:00-06:00"))
    put(d / "insiders-1205.json", scout("insiders", "NEW", "1205", f"{DAY}T12:05:00-06:00"))
    doc = merge(root, "0705")
    assert [p["symbol"] for p in doc["picked"]] == ["OLD"] and doc["input_files"]["insiders"] == "insiders.json"


def test_no_run_match_takes_newest_by_written_at(root):
    d = day_dir(root)
    put(d / "insiders-1205.json", scout("insiders", "MID", "1205", f"{DAY}T12:05:00-06:00"))
    put(d / "insiders.json", scout("insiders", "OLD", "0705", f"{DAY}T07:05:00-06:00"))
    put(d / "insiders-1500.json", scout("insiders", "LATE", "1500", f"{DAY}T15:00:00-06:00"))
    doc = merge(root, "1700")
    assert doc["input_files"]["insiders"] == "insiders-1500.json"


def test_equal_written_at_falls_back_to_mtime(root):
    d = day_dir(root)
    t = f"{DAY}T07:05:00-06:00"
    put(d / "insiders.json", scout("insiders", "AAA", "0705", t))
    put(d / "insiders-0800.json", scout("insiders", "BBB", "0800", t))
    os.utime(d / "insiders.json", (1000, 1000))
    os.utime(d / "insiders-0800.json", (2000, 2000))
    assert merge(root, "1700")["input_files"]["insiders"] == "insiders-0800.json"


def test_similar_angle_names_do_not_mix(root):
    d = day_dir(root)
    put(d / "unusual_options.json", scout("unusual_options", "OPT", "0705", f"{DAY}T07:05:00-06:00"))
    put(d / "unusual_volume-0900.json", scout("unusual_volume", "VOL", "0900", f"{DAY}T09:00:00-06:00"))
    doc = merge(root, "0900")
    assert doc["input_files"]["unusual_options"] == "unusual_options.json"
    assert doc["input_files"]["unusual_volume"] == "unusual_volume-0900.json"


def test_raw_pick_same_rule(root):
    d = day_dir(root)
    put(d / "raw" / "chart.json", raw("chart", "OLD", "0705", f"{DAY}T07:05:00-06:00"))
    put(d / "raw" / "chart-1205.json", raw("chart", "NEW", "1205", f"{DAY}T12:05:00-06:00"))
    doc = merge(root, "1205")
    assert doc["inputs"]["chart"] == "raw" and doc["input_files"]["chart"] == "raw/chart-1205.json"
    assert [p["symbol"] for p in doc["picked"]] == ["NEW"]


def test_invalid_picked_scout_falls_back_to_raw_of_same_run(root):
    d = day_dir(root)
    (d / "news-1205.json").write_text("{not json", encoding="utf-8")
    put(d / "raw" / "news-1205.json", raw("news", "RAW", "1205", f"{DAY}T12:05:00-06:00"))
    doc = merge(root, "1205")
    assert doc["inputs"]["news"] == "raw" and doc["input_files"]["news"] == "raw/news-1205.json"


# ------------------------------------------------------------------ scout_data naming
def test_out_path_never_overwrites_an_earlier_run(tmp_path):
    f = str(tmp_path)
    assert sd.out_path(f, "chart", "0705").endswith("chart.json")
    put(tmp_path / "chart.json", {"run": "0705"})
    assert sd.out_path(f, "chart", "0705").endswith("chart.json")          # same run: replace
    assert sd.out_path(f, "chart", "1205").endswith("chart-1205.json")     # later run: new name
    put(tmp_path / "chart.json", {"run": "0705", "agent_role": "scout"})
    assert sd.out_path(f, "chart", "0705").endswith("chart-0705.json")     # agent file of the same run is kept
    (tmp_path / "chart.json").write_text("{bad", encoding="utf-8")
    assert sd.out_path(f, "chart", "0705").endswith("chart-0705.json")     # unreadable file is kept


def test_as_scout_second_run_writes_suffixed_file_from_run2_raw(tmp_path):
    out = str(tmp_path)
    d = tmp_path / DAY
    (d / "raw").mkdir(parents=True)
    put(d / "raw" / "chart.json", raw("chart", "OLD", "0705", f"{DAY}T07:05:00-06:00"))
    put(d / "raw" / "chart-1205.json", raw("chart", "NEW", "1205", f"{DAY}T12:05:00-06:00"))
    put(d / "chart.json", scout("chart", "OLD", "0705", f"{DAY}T07:05:00-06:00"))
    res = sd.write_scouts(DAY, "1205", {}, ["chart"], out_dir=out)
    assert res[0][2].replace("\\", "/").endswith("chart-1205.json")
    new = json.loads((d / "chart-1205.json").read_text(encoding="utf-8"))
    assert new["rows"][0]["symbol"] == "NEW" and new["run"] == "1205"
    assert json.loads((d / "chart.json").read_text(encoding="utf-8"))["rows"][0]["symbol"] == "OLD"
