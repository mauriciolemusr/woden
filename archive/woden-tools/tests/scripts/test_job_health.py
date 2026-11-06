"""job_health.py (T3): offline fixtures. A fixture cron folder (jobs.json, executions.db, output/) with one bad-path job."""
import json
import os
import sqlite3
import subprocess
import sys

import pytest

from _woden_scripts import need

NOW = "2026-11-06T16:55:00-06:00"
SCHEMA = """CREATE TABLE executions (id TEXT PRIMARY KEY, job_id TEXT NOT NULL, source TEXT NOT NULL DEFAULT 'cron',
 process_id TEXT NOT NULL DEFAULT 'p', pid INTEGER NOT NULL DEFAULT 1, process_started_at INTEGER, status TEXT NOT NULL,
 handoff_pending INTEGER NOT NULL DEFAULT 0, handoff_started_at REAL, claimed_at TEXT NOT NULL, started_at TEXT,
 finished_at TEXT, error TEXT, delivery_outcome TEXT, scheduled_instant TEXT, progress_at TEXT)"""

JOBS = [
    {"id": "good00000001", "name": "woden-regime-0750", "enabled": True, "no_agent": True, "script": "regime.py"},
    {"id": "badpath00001", "name": "woden-bad-path-test", "enabled": True, "no_agent": True, "script": "no_such_dir/x.py"},
    {"id": "backup000001", "name": "woden-data-backup", "enabled": True, "no_agent": True, "script": "backup_data.py"},
    {"id": "research0001", "name": "woden-research-midday", "enabled": True, "no_agent": False, "prompt": "go",
     "script": "radar_scan.py"},
    {"id": "off000000001", "name": "woden-disabled-job", "enabled": False, "no_agent": True},
    {"id": "new000000001", "name": "woden-never-ran", "enabled": True, "no_agent": True},
]


class Cron:
    def __init__(self, root):
        self.root = root
        (root / "output").mkdir()
        (root / "jobs.json").write_text(json.dumps({"jobs": JOBS}))
        self.db = sqlite3.connect(root / "executions.db")
        self.db.execute(SCHEMA)
        self.n = 0

    def run(self, job_id, day, status="completed", error=None, out=None):
        """day = 'MM-DD'. Output file name follows the finish time like Hermes does."""
        self.n += 1
        fin = f"2026-{day}T16:30:05-06:00"
        self.db.execute("INSERT INTO executions(id,job_id,status,claimed_at,finished_at,error) VALUES(?,?,?,?,?,?)",
                        (f"e{self.n}", job_id, status, f"2026-{day}T16:30:00-06:00", fin, error))
        self.db.commit()
        if out is not None:
            d = self.root / "output" / job_id
            d.mkdir(exist_ok=True)
            (d / f"2026-{day}_16-30-05.md").write_text(out, encoding="utf-8")


def script_out(body):
    return f"# Cron Job: x\n\n**Mode:** no_agent (script)\n\n---\n\n{body}\n"


GOOD_BACKUP = script_out("WODEN DATA BACKUP OK\n- OK track_picks.py: exit 0 in 90s | TRACK PICKS\n- OK db backup x.db (7 MB)\n"
                         "- OK files backup x.zip (428 files)\n" + "pad " * 80)
GOOD_REGIME = script_out("# STANCE DEFEND (score -5.8) " + "sector map " * 30)


def run_jh(cron, *extra):
    out = cron.root / "state" / "job_health.json"
    script = need("job_health.py")
    p = subprocess.run([sys.executable, "-I", str(script), "--cron-dir", str(cron.root), "--out", str(out), "--now", NOW,
                        *extra], capture_output=True, text=True, encoding="utf-8")
    return p, out


@pytest.fixture
def cron(tmp_path):
    c = Cron(tmp_path)
    yield c
    c.db.close()


def healthy(c):
    for d in ("11-04", "11-05"):
        c.run("good00000001", d, out=GOOD_REGIME)
        c.run("backup000001", d, out=GOOD_BACKUP)
        c.run("research0001", d, out="## Script Output\n" + "x" * 600 + "\n## Response\nresearch 10:30: 7 names researched. 0 PLAY.")


def test_all_ok_line_and_json(cron):
    healthy(cron)
    cron.run("badpath00001", "11-04", out=script_out("fine"))
    cron.run("badpath00001", "11-05", out=script_out("fine"))
    p, out = run_jh(cron)
    assert p.returncode == 0, p.stderr
    assert p.stdout.strip() == "Jobs: 4/4 ok"  # disabled and never-ran jobs are not counted
    d = json.loads(out.read_text(encoding="utf-8"))
    assert d["n_ok"] == 4 and d["failing"] == []
    assert d["jobs"]["woden-never-ran"]["status"] == "no_runs"
    assert "woden-disabled-job" not in d["jobs"]
    assert d["jobs"]["woden-regime-0750"]["last_ok"].startswith("2026-11-05")


def test_forced_bad_path_job_is_named_and_streaks(cron):
    healthy(cron)
    err = "Script exited with code 2\nstderr:\npython: can't open file 'no_such_dir/x.py': [Errno 2] No such file or directory"
    cron.run("badpath00001", "11-04", status="failed", error=err)
    cron.run("badpath00001", "11-05", status="failed", error=err)
    p, out = run_jh(cron)
    assert p.returncode == 0  # it reports; it does not fail itself
    assert p.stdout.strip() == "Jobs: 3/4 ok - FAIL: woden-bad-path-test (x2)"
    j = json.loads(out.read_text(encoding="utf-8"))["jobs"]["woden-bad-path-test"]
    assert j["status"] == "fail" and j["streak"] == 2 and j["last_ok"] is None
    assert "exit 2" in j["reason"] and "No such file" in j["reason"]
    a, _ = run_jh(cron, "--alert")
    assert a.returncode == 0
    lines = a.stdout.strip().splitlines()
    assert lines[0] == "**🚨 Job failure · 04:55 PM CT**"
    bullets = [l for l in lines if l.startswith("• ")]
    assert len(bullets) == 1 and "woden-bad-path-test: 2 failed runs in a row" in bullets[0]
    assert lines[2] == "**Failing jobs**"  # format_check: a bold section heading before the first bullet


def test_single_failure_is_silent_for_alert_and_streak_resets(cron):
    healthy(cron)
    cron.run("badpath00001", "11-04", status="failed", error="Script exited with code 1")
    cron.run("badpath00001", "11-05", out=script_out("fine"))  # recovered
    cron.run("backup000001", "11-06", status="failed", error="Script exited with code 1\nTIMEOUT after 600s")
    p, out = run_jh(cron)
    assert "woden-data-backup (x1)" in p.stdout and "woden-bad-path-test" not in p.stdout
    a, _ = run_jh(cron, "--alert")
    assert a.stdout.strip() == "[SILENT]"  # Hermes suppresses only [SILENT]; NO_CHANGE would be sent
    fc = subprocess.run([sys.executable, "-I", str(need("format_check.py"))], input=a.stdout, capture_output=True,
                        text=True, encoding="utf-8", timeout=30)
    assert fc.returncode == 0 and "[SILENT]" in fc.stdout  # healthy --alert output passes format_check as silent
    q, _ = run_jh(cron, "--alert", "--quiet")
    assert q.returncode == 0 and q.stdout == ""  # cron wrapper job_health_alert.py: empty stdout = silent
    j = json.loads(out.read_text(encoding="utf-8"))["jobs"]
    assert j["woden-bad-path-test"]["streak"] == 0 and j["woden-data-backup"]["reason"].startswith("TIMEOUT")


def test_zero_rows_and_missing_output_are_failures(cron):
    healthy(cron)
    cron.run("backup000001", "11-06", out=script_out("WODEN DATA BACKUP OK\n- OK track_picks.py\n" + "x" * 400))  # no db line
    cron.run("research0001", "11-06", out="## Script Output\n" + "x" * 600 + "\n## Response\nresearch: 0 names researched, scan came back empty.")
    cron.run("good00000001", "11-06", out=script_out("tiny"))
    p, out = run_jh(cron)
    j = json.loads(out.read_text(encoding="utf-8"))["jobs"]
    assert "expected output missing" in j["woden-data-backup"]["reason"]
    assert j["woden-research-midday"]["reason"].startswith("empty result")
    assert j["woden-regime-0750"]["reason"].startswith("empty result")
    assert p.stdout.startswith("Jobs: 0/3 ok")  # the bad-path job has no runs here, so it is not judged


def test_timeout_and_stuck_runs_fail(cron):
    healthy(cron)
    cron.run("badpath00001", "11-06", status="failed", error="Script exited with code 1\n- FAIL x.py: TIMEOUT after 600s")
    cron.db.execute("INSERT INTO executions(id,job_id,status,claimed_at) VALUES('stuck','new000000001','running',"
                    "'2026-11-06T09:00:00-06:00')")
    cron.db.commit()
    p, out = run_jh(cron)
    j = json.loads(out.read_text(encoding="utf-8"))["jobs"]
    assert j["woden-bad-path-test"]["reason"].startswith("TIMEOUT")
    assert j["woden-never-ran"]["status"] == "fail" and "stuck" in j["woden-never-ran"]["reason"]


def test_own_error_exits_2(tmp_path):
    p = subprocess.run([sys.executable, "-I", str(need("job_health.py")), "--cron-dir", str(tmp_path / "missing"),
                        "--out", str(tmp_path / "o.json")], capture_output=True, text=True)
    assert p.returncode == 2


def test_committed_forced_failure_fixture(tmp_path):
    """tests/scripts/fixtures/forced_failure: a bad-path job that failed twice must be named in the EOD line."""
    import pathlib
    fx = pathlib.Path(__file__).parent / "fixtures" / "forced_failure"
    p = subprocess.run([sys.executable, "-I", str(need("job_health.py")), "--cron-dir", str(fx), "--out",
                        str(tmp_path / "o.json"), "--now", NOW], capture_output=True, text=True, encoding="utf-8")
    assert p.returncode == 0 and p.stdout.strip() == "Jobs: 3/4 ok - FAIL: woden-bad-path-test (x2)"


def test_history_beyond_the_executions_db_comes_from_output_files(cron):
    """executions.db keeps ~1000 rows for all jobs, so a daily job scrolls out; the output folder keeps every run."""
    healthy(cron)
    fail = ("# Cron Job: woden-data-backup\n\n**Status:** script failed\n\nScript exited with code 1\nstdout:\n"
            "WODEN DATA BACKUP WITH FAILURES\n- FAIL track_picks.py: TIMEOUT after 600s\n")
    d = cron.root / "output" / "backup000001"
    for day in ("10-31", "11-01", "11-02"):  # older runs: output file only, no executions row
        (d / f"2026-{day}_16-42-06.md").write_text(fail, encoding="utf-8")
    (d / "2026-10-30_16-38-00.md").write_text(GOOD_BACKUP, encoding="utf-8")
    cron.run("backup000001", "11-06", status="failed", error="Script exited with code 1\nTIMEOUT after 600s")
    p, out = run_jh(cron)
    j = json.loads(out.read_text(encoding="utf-8"))["jobs"]["woden-data-backup"]
    # newest first: 11-06 (db fail), 11-05, 11-04 (db ok), ... -> streak is 1 because 11-05 and 11-04 are OK rows
    assert j["streak"] == 1
    cron.run("backup000001", "11-07", status="failed", error="Script exited with code 1\nTIMEOUT after 600s")
    p, out = run_jh(cron)
    assert json.loads(out.read_text(encoding="utf-8"))["jobs"]["woden-data-backup"]["streak"] == 2


def test_file_only_failures_make_a_streak(tmp_path):
    c = Cron(tmp_path)
    fail = "# Cron Job: x\n\n**Status:** script failed\n\nScript exited with code 1\nstdout:\n- FAIL track_picks.py: TIMEOUT after 600s\n"
    d = tmp_path / "output" / "backup000001"
    d.mkdir()
    (d / "2026-10-30_16-38-00.md").write_text(GOOD_BACKUP, encoding="utf-8")
    for day in ("11-02", "11-03", "11-04", "11-05"):
        (d / f"2026-{day}_16-42-06.md").write_text(fail, encoding="utf-8")
    p, out = run_jh(c)
    j = json.loads(out.read_text(encoding="utf-8"))["jobs"]["woden-data-backup"]
    assert j["streak"] == 4 and j["last_ok"].startswith("2026-10-30") and j["reason"].startswith("TIMEOUT")
    a, _ = run_jh(c, "--alert")
    assert "woden-data-backup: 4 failed runs in a row" in a.stdout
    c.db.close()
