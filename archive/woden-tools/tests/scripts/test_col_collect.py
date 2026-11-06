"""collect.py (T12): offline tests. Fake tasks run `python -c`; parity fixtures are trimmed real old-job outputs."""
import datetime as dt
import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
import pathlib

import pytest

from _woden_scripts import need

FIX = pathlib.Path(__file__).parent / "fixtures"
FRI = "2026-11-06"  # a Friday
SUN = "2026-11-08"


@pytest.fixture(scope="module")
def col():
    spec = importlib.util.spec_from_file_location("collect_under_test", need("collect.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def task(id_, code, times=("10:00",), days="0-4", timeout=20, **kw):
    d = {"id": id_, "cmd": [sys.executable, "-c", code], "sched": [[days, list(times)]], "timeout": timeout,
         "max_age_sec": 3600}
    d.update(kw)
    return d


class Env:
    def __init__(self, tmp_path, tasks):
        self.tmp = tmp_path
        (tmp_path / "tasks.json").write_text(json.dumps(tasks), encoding="utf-8")
        self.args = ["--tasks-file", str(tmp_path / "tasks.json"), "--db", str(tmp_path / "w.db"),
                     "--shadow-dir", str(tmp_path / "shadow"), "--state-file", str(tmp_path / "state.json"),
                     "--cron-out", str(tmp_path / "cron")]

    def run(self, col, *more):
        return col.main(self.args + list(more))

    def rows(self):
        c = sqlite3.connect(self.tmp / "w.db")
        c.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in c.execute("SELECT * FROM collector_runs ORDER BY id")]
        finally:
            c.close()


def test_windows_weekday_sunday_and_parity_delay(col):
    t = next(x for x in col.TASKS if x["id"] == "calendar")
    at = lambda s: col.now_ct(s)
    assert [w[0] for w in col.windows(t, at(f"{FRI}T07:10"), True)] == [f"{FRI}T07:00"]
    assert col.windows(t, at(f"{FRI}T08:00"), True) == []                       # 45 min grace is over
    assert [w[0] for w in col.windows(t, at(f"{SUN}T18:05"), True)] == [f"{SUN}T18:00"]
    assert col.windows(t, at("2026-11-07T07:10"), True) == []                   # Saturday
    reg = next(x for x in col.TASKS if x["id"] == "regime-1640")
    assert col.windows(reg, at(f"{FRI}T16:41"), True) == []                     # parity delay: 16:43
    assert col.windows(reg, at(f"{FRI}T16:44"), True) != []
    assert col.windows(reg, at(f"{FRI}T16:41"), False) != []                    # live mode: no delay


def test_task_table_covers_the_brief(col):
    ids = {t["id"] for t in col.TASKS}
    assert {"regime-0750", "regime-1020", "regime-1305", "regime-1640", "research-health", "eod-check", "backup",
            "perf-memory", "earnings-week", "bottom-pack", "portfolio-state", "calendar", "build-brief",
            "memory-expire"} <= ids
    old = [t for t in col.TASKS if t.get("parity")]
    assert len(old) == 9 and all(t["parity"]["old_job"] for t in old)
    bp = next(t for t in col.TASKS if t["id"] == "bottom-pack")
    assert "--record" in bp["cmd"] and "parity" not in bp


def test_runs_due_task_once_and_records_row(col, tmp_path):
    e = Env(tmp_path, [task("a", "print('hello'); print('as of 2026-11-06 10:00 CT')")])
    assert e.run(col, "--now", f"{FRI}T10:05") == 0
    assert e.run(col, "--now", f"{FRI}T10:10") == 0          # same window: must not run again
    rows = e.rows()
    assert len(rows) == 1
    r = rows[0]
    assert (r["task"], r["status"], r["exit"], r["rows"], r["mode"]) == ("a", "ok", 0, 2, "live")
    assert r["window"] == f"{FRI}T10:00" and r["started_at"] and r["finished_at"] and r["bytes_out"] > 0
    assert r["as_of"] == "2026-11-06 10:00 CT"
    assert pathlib.Path(r["out_file"]).read_text(encoding="utf-8").startswith("hello")


def test_failed_task_does_not_stop_others_and_exit_is_1(col, tmp_path, capsys):
    e = Env(tmp_path, [task("bad", "import sys; sys.stderr.write('boom\\n'); sys.exit(3)", times=("10:00",)),
                       task("good", "print('fine')", times=("10:00",))])
    assert e.run(col, "--now", f"{FRI}T10:01") == 1
    by = {r["task"]: r for r in e.rows()}
    assert by["bad"]["status"] == "fail" and by["bad"]["exit"] == 3 and "boom" in by["bad"]["error"]
    assert by["good"]["status"] == "ok"
    assert "collect FAIL bad" in capsys.readouterr().out


def test_timeout_is_recorded_and_the_run_returns(col, tmp_path):
    e = Env(tmp_path, [task("slow", "import time; time.sleep(30)", timeout=1)])
    t0 = dt.datetime.now()
    assert e.run(col, "--now", f"{FRI}T10:01") == 1
    assert (dt.datetime.now() - t0).total_seconds() < 15
    r = e.rows()[0]
    assert r["status"] == "timeout" and "timeout after 1s" in r["error"]


def test_nothing_due_is_silent_and_dry_run_lists(col, tmp_path, capsys):
    e = Env(tmp_path, [task("a", "print(1)")])
    assert e.run(col, "--now", f"{FRI}T12:00") == 0
    assert capsys.readouterr().out == "" and e.rows() == []
    assert e.run(col, "--dry-run", "--now", f"{FRI}T12:00") == 0
    assert "nothing due" in capsys.readouterr().out
    assert e.run(col, "--dry-run", "--now", f"{FRI}T10:02") == 0
    out = capsys.readouterr().out
    assert "due a" in out and f"{FRI}T10:00" in out
    assert e.rows() == []                                   # dry-run records nothing


def test_task_option_runs_outside_window_and_force_reruns(col, tmp_path, capsys):
    e = Env(tmp_path, [task("a", "print(1)")])
    assert e.run(col, "--task", "a", "--now", f"{FRI}T23:00") == 0
    assert e.run(col, "--task", "nope", "--now", f"{FRI}T23:00") == 2
    assert e.run(col, "--now", f"{FRI}T10:01") == 0
    assert e.run(col, "--now", f"{FRI}T10:02", "--force") == 0
    assert len(e.rows()) == 3 and e.rows()[0]["window"].startswith("manual-")


def test_status_stale_overdue_and_state_file(col, tmp_path, capsys):
    e = Env(tmp_path, [task("a", "print(1)", times=("08:00",)), task("never", "print(1)", times=("23:00",))])
    assert e.run(col, "--now", f"{FRI}T08:05") == 0
    capsys.readouterr()
    assert e.run(col, "--status", "--now", f"{FRI}T09:00") == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith("Collector (parity): 1/2 fresh") and "never" in out[0]
    assert "stale=no" in out[1] and "last_ok=11-06 08:05 CT" in out[1]
    assert "stale=YES" in out[2] and "never" in out[2]
    doc = json.loads((tmp_path / "state.json").read_text(encoding="utf-8"))
    assert doc["mode"] == "parity" and [t["task"] for t in doc["tasks"]] == ["a", "never"]
    assert doc["tasks"][0]["age_sec"] == 3300 or doc["tasks"][0]["age_sec"] < 3700
    # an hour later task a is past max_age (3600 s) and the 08:00 window was ok -> stale, not overdue
    assert e.run(col, "--status", "--summary", "--now", f"{FRI}T10:30") == 0
    s = capsys.readouterr().out
    assert "0/2 fresh" in s and "a" in s


def test_overdue_when_a_closed_window_has_no_ok_row(col, tmp_path, capsys):
    e = Env(tmp_path, [task("a", "print(1)", times=("08:00",))])
    assert e.run(col, "--status", "--now", f"{FRI}T09:30") == 0
    assert "OVERDUE" in capsys.readouterr().out


# ---------------------------------------------------------------- parity compare (fixtures = real old outputs)
def body(col, name):
    return col.old_body((FIX / name).read_text(encoding="utf-8"))


def test_regime_compare_match_and_diff(col):
    old = body(col, "col_old_regime.md")
    d, a, _ = col.compare("regime", old, old)
    assert d == [] and a["stance"] == "DEFEND" and a["stance_score"] == "-6.3" and a["regime"] == "RISK-OFF"
    assert a["bars"] == "2026-11-05" and a["sector.SMH"] == "LAGGING" and a["sector.XLP"] == "LEADING"
    new = old.replace("STANCE DEFEND (score -6.3", "STANCE SELECTIVE (score -2.0").replace(
        "  SMH       LAGGING", "  SMH       IMPROVING")
    d, _, _ = col.compare("regime", old, new)
    assert any(x.startswith("stance(DEFEND->SELECTIVE)") for x in d)
    assert any(x.startswith("stance_score(-6.3->-2.0)") for x in d)
    assert any(x.startswith("sector.SMH(LAGGING->IMPROVING)") for x in d)


def test_eod_compare_ignores_clock_and_autoseller_line(col):
    old = body(col, "col_old_eod.md")
    new = old.replace("as of 02:50 PM CT", "as of 03:07 PM CT").replace("20 min ago", "37 min ago")
    assert col.compare("eod", old, new)[0] == []
    d = col.compare("eod", old, new.replace("**+225**", "**+310**"))[0]
    assert d and "+225" in d[0] and "+310" in d[0]


def test_backup_perf_and_ew_compare(col):
    ob = body(col, "col_old_backup.md")
    assert col.compare("backup", ob, ob.replace("earnings_anticipated 60,", "earnings_anticipated 60, collector_runs 9,"))[0] == []
    d = col.compare("backup", ob, ob.replace("earnings_anticipated 60", "earnings_anticipated 61"))[0]
    assert d == ["rows.earnings_anticipated(60->61)"]
    op = body(col, "col_old_perf.md")
    p = col.parse_perf(op)
    assert p["stat_rows"] == "803" and p["table.trades"] == "7" and p["real_trades_net"] == "+427"
    assert col.compare("perf", op, op.replace("803 stat rows", "812 stat rows"))[0] == ["stat_rows(803->812)"]
    oe = body(col, "col_old_ew.md")
    e = col.parse_ew(oe)
    assert e["ew_days"] == "12/12" and e["week.2026-11-02.names"] == "693" and e["week.2026-11-16.must"] == "16"
    assert col.compare("ew", oe, oe)[0] == []


def test_old_body_silent_and_failed(col):
    assert col.old_body("# Cron Job: x\n\n**Status:** silent (empty output)\n") == ""
    failed = "# Cron Job\n\n**Status:** script failed\n\nScript exited with code 1\nstdout:\nWODEN DATA BACKUP ok\n"
    assert col.old_body(failed) == "WODEN DATA BACKUP ok"


def test_parity_report_end_to_end(col, tmp_path, capsys):
    cron = tmp_path / "cron" / "8e28e41f7f9f"
    cron.mkdir(parents=True)
    old = (FIX / "col_old_eod.md").read_text(encoding="utf-8")
    (cron / f"{FRI}_14-50-02.md").write_text(old, encoding="utf-8")
    t = task("eod-check", "import sys; sys.stdout.write(open(sys.argv[1], encoding='utf-8').read())",
             parity={"old_job": "8e28e41f7f9f", "kind": "eod", "script": "x.py", "args": [], "delay_min": 0})
    e = Env(tmp_path, [t])
    # the shadow output = the old output body with a later clock and a different auto-seller age
    shadow_body = col.old_body(old).replace("as of 02:50 PM CT", "as of 03:07 PM CT").replace("20 min ago", "37 min ago")
    out_dir = tmp_path / "shadow" / "eod-check"
    out_dir.mkdir(parents=True)
    of = out_dir / "x.out"
    of.write_text(shadow_body, encoding="utf-8")
    con = col.connect(str(tmp_path / "w.db"))
    for win, f in ((f"{FRI}T14:50", of), (f"{FRI}T11:00", of)):
        con.execute("INSERT INTO collector_runs(run_id,task,window,mode,started_at,finished_at,exit,status,out_file) "
                    "VALUES('r','eod-check',?, 'shadow', ?, ?, 0, 'ok', ?)", (win, f"{FRI}T15:07:47-06:00", f"{FRI}T15:08:00-06:00", str(f)))
    con.commit()
    con.close()
    assert e.run(col, "--parity-report", "--date", FRI) == 0
    out = capsys.readouterr().out.splitlines()
    assert any(l.startswith(f"parity eod-check {FRI}: MATCH") for l in out)
    assert any("NO-DATA (no old output of the same window)" in l for l in out)   # the 11:00 window has no old run
    assert out[-1].startswith(f"parity summary {FRI}: 1 MATCH, 0 DIFF")


# ---------------------------------------------------------------- the shim keeps live files untouched
def test_shim_redirects_writes_and_guards_live_paths(tmp_path):
    ws_py = need("woden_store.py")
    collect = need("collect.py")
    sys.path.insert(0, str(ws_py.parent))
    try:
        import woden_store as ws
    finally:
        sys.path.pop(0)
    if not os.path.exists(ws.DB):
        pytest.skip("live woden.db not present")
    probe = pathlib.Path(ws.WS) / "data" / "_col_shim_probe.txt"
    assert not probe.exists()
    script = tmp_path / "probe.py"
    script.write_text(
        "import os, sqlite3\n"
        f"p = r'{probe}'\n"
        "open(p, 'w').write('shadow only')\n"
        "print('read back:', open(p).read())\n"
        "try:\n    os.remove(p)\nexcept PermissionError as e:\n    print('GUARD', e)\n"
        "import woden_store as ws\n"
        "c = ws.connect()\nc.execute('CREATE TABLE IF NOT EXISTS _col_probe(x)')\nc.commit()\n",
        encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME")}
    r = subprocess.run([sys.executable, "-I", str(collect), "--shim", str(script), "--shim-mode", "run",
                        "--shim-task", "probe", "--shadow-dir", str(tmp_path / "shadow")],
                       capture_output=True, text=True, timeout=120, env=env)
    assert r.returncode == 0, r.stderr
    assert "read back: shadow only" in r.stdout and "GUARD" in r.stdout
    assert not probe.exists()                                                      # the live file was never written
    assert (tmp_path / "shadow" / "probe" / "mirror" / "data" / "_col_shim_probe.txt").read_text() == "shadow only"
    c = sqlite3.connect(f"file:{ws.DB}?mode=ro", uri=True)
    try:
        assert c.execute("SELECT 1 FROM sqlite_master WHERE name='_col_probe'").fetchone() is None   # live DB untouched
    finally:
        c.close()
