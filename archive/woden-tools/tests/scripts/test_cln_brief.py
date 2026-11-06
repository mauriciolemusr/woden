"""T17/cln: build_brief.py Job health shows the collector line, up to 3 problem tasks and the PC line. Offline scratch root."""
import datetime as dt
import json
import os
import pathlib
import subprocess
import sys
import zoneinfo

import pytest

from _woden_scripts import need

NOW = "2026-11-06T10:00"
FIX = pathlib.Path(__file__).parent / "fixtures" / "cln_collector_status.json"
CT = zoneinfo.ZoneInfo("America/Chicago")


def jwrite(p, obj):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj), encoding="utf-8")


def collector(**over):
    d = json.loads(FIX.read_text(encoding="utf-8"))
    d.update(over)
    return d


@pytest.fixture
def root(tmp_path):
    need("build_brief.py")
    st = tmp_path / "workspace" / "state"
    jwrite(st / "job_health.json", {"generated_at": "2026-11-06T09:45:00-06:00", "line": "Jobs: 25/26 ok",
                                    "extras": [{"name": "budget", "text": "Budget: ok"}]})
    jwrite(st / "collector_status.json", collector())
    jwrite(st / "pc_heartbeat.json", {"at": "2026-11-06T09:00:00", "line": "PC: up since Thu 11/05 17:18 CT, last gap none, reboot pending no"})
    (tmp_path / "fleet" / "notes").mkdir(parents=True)
    return tmp_path


def run(root, *args, now=NOW):
    p = subprocess.run([sys.executable, "-I", str(need("build_brief.py")), "--root", str(root), "--now", now, *args],
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    return p.returncode, p.stdout, p.stderr


def job_section(out):
    return out.split("## Job health")[1].split("\n## ")[0].strip().splitlines()


def test_collector_and_pc_lines_in_job_health(root):
    rc, out, _ = run(root, "--print")
    sec = job_section(out)
    assert rc == 0
    assert sec[0] == "Jobs: 25/26 ok" and sec[1] == "Budget: ok"
    assert sec[2].startswith("Collector (parity): 5/9 fresh at 09:50 CT")
    assert sec[-1] == "PC: up since Thu 11/05 17:18 CT, last gap none, reboot pending no"
    assert "stale" not in sec[2]  # file is 10 min old


def test_collector_status_older_than_30_min_is_marked_stale(root):
    jwrite(root / "workspace/state/collector_status.json", collector(generated_at="2026-11-06T09:15:00-06:00"))
    assert "[collector status stale: 45m old]" in run(root, "--print")[1]
    jwrite(root / "workspace/state/collector_status.json", collector(generated_at="2026-11-06T09:31:00-06:00"))
    assert "collector status stale" not in run(root, "--print")[1]  # 29 min


def test_task_line_max_three_ordered_failed_overdue_stale(root):
    sec = job_section(run(root, "--print")[1])
    tl = next(s for s in sec if s.startswith("collector tasks:"))
    # failed first (calendar), then overdue (regime-0750 overdue+stale, build-brief), then stale only (memory-expire); ok task absent
    assert tl == "collector tasks: calendar (failed/stale), regime-0750 (overdue/stale), build-brief (overdue) (+1 more)"
    assert "regime-1305" not in tl


def test_no_task_line_when_all_tasks_ok(root):
    ok = [{"task": "t%d" % i, "stale": False, "overdue": False, "last_status": "ok", "last_error": None} for i in range(3)]
    jwrite(root / "workspace/state/collector_status.json", collector(tasks=ok))
    assert not any(s.startswith("collector tasks:") for s in job_section(run(root, "--print")[1]))


def test_missing_and_unreadable_collector_file_never_crash(root):
    (root / "workspace/state/collector_status.json").unlink()
    rc, out, _ = run(root, "--print")
    assert rc == 0 and "Collector: collector_status.json MISSING" in out
    (root / "workspace/state/collector_status.json").write_text("{not json", encoding="utf-8")
    rc, out, _ = run(root, "--print")
    assert rc == 0 and "Collector: collector_status.json UNREADABLE" in out


def test_pc_line_absent_when_heartbeat_missing(root):
    (root / "workspace/state/pc_heartbeat.json").unlink()
    rc, out, _ = run(root, "--print")
    assert rc == 0 and "PC:" not in out and "pc_heartbeat" not in out


def test_file_mtime_used_when_generated_at_missing(root):
    p = root / "workspace/state/collector_status.json"
    d = collector()
    del d["generated_at"]
    jwrite(p, d)
    t = dt.datetime(2026, 11, 6, 8, 0, tzinfo=CT).timestamp()
    os.utime(p, (t, t))
    assert "[collector status stale: 2h old]" in run(root, "--print")[1]


def test_brief_stays_within_60_lines_with_all_new_lines(root):
    many = [{"task": "x%d" % i, "stale": True, "overdue": True, "last_status": "failed", "last_error": "boom"} for i in range(14)]
    jwrite(root / "workspace/state/collector_status.json", collector(tasks=many))
    rc, out, _ = run(root, "--print")
    lines = out.splitlines()
    assert rc == 0 and len(lines) <= 60
    assert "(+11 more)" in out and "PC: up since" in out  # Job health is never trimmed
    assert [ln for ln in lines if ln.startswith("## ")][:2] == ["## Stance", "## Portfolio"]
