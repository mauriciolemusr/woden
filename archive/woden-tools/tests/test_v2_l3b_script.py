"""Lane v2-L3b: the cron wrapper `watch_sweep.py` (Woden profile scripts, not in git). Uses a stub in place of woden-data."""

import json
import subprocess
import sys

from tests.scripts._woden_scripts import need


def run_script(tmp_path, stub_out, code=0, args=()):
    stub = tmp_path / "stub.py"
    stub.write_text(f"import sys\nsys.stdout.write({stub_out!r})\nsys.exit({code})\n")
    env = {"WODEN_DATA_CMD": json.dumps([sys.executable, str(stub)]), "SYSTEMROOT": "C:/Windows"}
    return subprocess.run([sys.executable, str(need("watch_sweep.py")), *args], capture_output=True, text=True, env=env, timeout=60)


def envelope(data, code=0):
    return json.dumps({"ok": code == 0, "command": "watch-sweep", "data": data, "warnings": ["w1"]})


def test_script_prints_one_line_and_exits_0_on_partial(tmp_path):
    data = {"task": "sweep", "slot": "10:15", "session": "regular", "status": "partial", "stored": 94, "symbols": 95, "missingSymbols": ["BBB"],
            "staleSymbols": [], "seconds": 3.4, "newTriggers": [{"action": "analysis"}], "triggerCountsToday": {"T1": 1, "T2": 0}}
    out = run_script(tmp_path, envelope(data, 10), code=10)
    assert out.returncode == 0
    first = out.stdout.splitlines()[0]
    assert first.startswith("SWEEP 10:15 regular partial stored 94/95 missing 1") and "wake 1" in first and "T1=1" in first
    assert "WARNING: w1" in out.stdout


def test_script_skipped_is_ok_and_failure_prints_fail(tmp_path):
    out = run_script(tmp_path, envelope({"task": "sweep", "status": "skipped", "reason": "2026-11-26 is closed"}))
    assert out.returncode == 0 and out.stdout.startswith("SKIPPED sweep: 2026-11-26 is closed")
    bad = subprocess.run([sys.executable, str(need("watch_sweep.py"))], capture_output=True, text=True, timeout=60,
                         env={"WODEN_DATA_CMD": json.dumps([sys.executable, "-c", "import sys;sys.stderr.write('{\"error\":\"source_unavailable\"}');sys.exit(5)"]),
                              "SYSTEMROOT": "C:/Windows"})
    assert bad.returncode == 5 and bad.stdout.startswith("FAIL:") and "source_unavailable" in bad.stdout
