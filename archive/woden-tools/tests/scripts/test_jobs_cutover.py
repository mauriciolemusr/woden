"""CUTOVER-3 (lane jobs): new collector tasks, minute_watch.py wrapper, job_health EXPECT for the new job set. Offline."""
import importlib.util
import os
import pathlib
import subprocess
import sys

import pytest

from _woden_scripts import SCRIPTS, need

FRI = "2026-11-06"  # a Friday
SUN = "2026-11-08"


def load(name, file):
    spec = importlib.util.spec_from_file_location(name, need(file))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.fixture(scope="module")
def col():
    return load("collect_jobs_under_test", "collect.py")


# ---- collector: one case per new task: (id, script, a window start that is open, a time that is not open)
NEW_TASKS = [
    ("digest-refresh", "digest_refresh.py", f"{FRI}T07:30", f"{FRI}T20:00"),
    ("screen-s1", "screen_s1.py", f"{FRI}T16:25", f"{FRI}T17:30"),
    ("screen-s4", "screen_s4.py", f"{FRI}T16:30", f"{FRI}T17:30"),
    ("continuity", "continuity_refresh.py", f"{FRI}T16:55", f"{FRI}T17:50"),
    ("scorekeeper-account", "scorekeeper.py", f"{FRI}T16:55", f"{FRI}T17:50"),
    ("job-health", "job_health.py", f"{FRI}T17:00", f"{FRI}T18:00"),
    ("value-screen", "value_screen.py", f"{SUN}T17:10", f"{FRI}T17:10"),
]


@pytest.mark.parametrize("tid,script,open_at,closed_at", NEW_TASKS)
def test_new_collector_task(col, tid, script, open_at, closed_at):
    t = next((x for x in col.TASKS if x["id"] == tid), None)
    assert t is not None, tid
    assert "parity" not in t                                   # live from day one: no old job to compare with
    assert any(script in c for c in t["cmd"])
    assert (pathlib.Path(SCRIPTS) / script).exists() or not SCRIPTS.exists()
    assert [w[0][-5:] for w in col.windows(t, col.now_ct(open_at), True)]      # open inside the window
    assert col.windows(t, col.now_ct(closed_at), True) == []                   # closed outside it
    assert col.mode_of(t, True) == "live"
    assert t["timeout"] >= 90


def test_exact_window_times_of_the_new_tasks(col):
    by = {t["id"]: t for t in col.TASKS}
    first = lambda tid, day, hm: [w[0] for w in col.windows(by[tid], col.now_ct(f"{day}T{hm}"), True)]
    assert first("screen-s1", FRI, "16:20") == [f"{FRI}T16:20"]
    assert first("screen-s4", FRI, "16:25") == [f"{FRI}T16:25"]
    assert first("continuity", FRI, "16:50") == [f"{FRI}T16:50"]
    assert first("scorekeeper-account", FRI, "16:50") == [f"{FRI}T16:50"]
    assert first("job-health", FRI, "16:55") == [f"{FRI}T16:55"]
    assert first("value-screen", SUN, "17:00") == [f"{SUN}T17:00"]
    assert first("value-screen", FRI, "17:00") == []           # Sunday only


def test_digest_runs_every_15_min_from_0700_to_1700_plus_0725(col):
    assert len(col.DIGEST_TIMES) == 41 + 1
    assert col.DIGEST_TIMES[0] == "07:00" and col.DIGEST_TIMES[-1] == "17:00" and "07:25" in col.DIGEST_TIMES
    assert "17:15" not in col.DIGEST_TIMES and "06:45" not in col.DIGEST_TIMES
    t = next(x for x in col.TASKS if x["id"] == "digest-refresh")
    assert col.windows(t, col.now_ct(f"{FRI}T12:15"), True)[0][0] == f"{FRI}T12:15"
    assert col.windows(t, col.now_ct(SUN + "T12:15"), True) == []   # no weekend run


def test_scorekeeper_and_screens_use_the_right_flags(col):
    by = {t["id"]: t for t in col.TASKS}
    assert "--account" in by["scorekeeper-account"]["cmd"]
    assert "--json" in by["screen-s4"]["cmd"]
    v = by["value-screen"]["cmd"]
    assert v[v.index("--min-mcap") + 1] == "2e9" and v[v.index("--top") + 1] == "50"
    for tid in ("screen-s1", "screen-s4", "value-screen"):          # script --timeout stays under the task timeout
        c = by[tid]["cmd"]
        assert int(c[c.index("--timeout") + 1]) < by[tid]["timeout"]


def test_task_ids_are_unique_and_old_parity_tasks_unchanged(col):
    ids = [t["id"] for t in col.TASKS]
    assert len(ids) == len(set(ids)) == 21
    assert len([t for t in col.TASKS if t.get("parity")]) == 9


# ---- minute_watch.py
def fake(tmp, name, code):
    p = tmp / name
    p.write_text(code, encoding="utf-8")
    return str(p)


def mw(tmp, pw, wr, timeout="10"):
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME")}
    env.update(MW_POSITION_WATCH=pw, MW_WATCH_READER=wr, MW_TIMEOUT=timeout)
    r = subprocess.run([sys.executable, "-I", str(need("minute_watch.py"))], capture_output=True, text=True,
                       encoding="utf-8", env=env, timeout=60)
    return r.returncode, r.stdout.strip(), r.stderr.strip()


def test_minute_watch_silent_when_nothing_changed(tmp_path):
    pw = fake(tmp_path, "pw.py", "")
    wr = fake(tmp_path, "wr.py", "print('watch_reader 2026-11-09 08:00 CT (open): 0 armed')\nprint('no new hits')\n")
    assert mw(tmp_path, pw, wr) == (0, "", "")


def test_minute_watch_forwards_wakeup_and_hits_only(tmp_path):
    pw = fake(tmp_path, "pw.py", "print('WAKE GME: run position_manager_prompt.md')")
    wr = fake(tmp_path, "wr.py", "print('watch_reader x')\nprint('HIT armed_hit AAPL touch 190')\nprint('no new hits')\n")
    rc, out, _ = mw(tmp_path, pw, wr)
    assert rc == 0
    assert out.splitlines() == ["WAKE GME: run position_manager_prompt.md", "HIT armed_hit AAPL touch 190"]


def test_minute_watch_exit_1_when_a_watcher_fails(tmp_path):
    pw = fake(tmp_path, "pw.py", "import sys; print('boom', file=sys.stderr); sys.exit(3)")
    wr = fake(tmp_path, "wr.py", "print('ERROR: quote pull failed'); raise SystemExit(2)")
    rc, out, _ = mw(tmp_path, pw, wr)
    assert rc == 1
    assert "minute_watch FAIL position_watch: exit 3 boom" in out
    assert "minute_watch FAIL watch_reader: exit 2" in out and "ERROR: quote pull failed" in out


def test_minute_watch_timeout_kills_and_fails_in_time(tmp_path):
    import time
    pw = fake(tmp_path, "pw.py", "import time; time.sleep(60)")
    wr = fake(tmp_path, "wr.py", "print('no new hits')")
    t0 = time.time()
    rc, out, _ = mw(tmp_path, pw, wr, timeout="1")
    assert rc == 1 and "minute_watch FAIL position_watch: exit 124 timeout" in out
    assert time.time() - t0 < 20


def test_minute_watch_runs_both_at_the_same_time(tmp_path):
    import time
    code = "import time; time.sleep(2)"
    pw, wr = fake(tmp_path, "pw.py", code), fake(tmp_path, "wr.py", code)
    t0 = time.time()
    assert mw(tmp_path, pw, wr)[0] == 0
    assert time.time() - t0 < 3.9


# ---- job_health EXPECT map
@pytest.fixture(scope="module")
def jh():
    return load("job_health_jobs_under_test", "job_health.py")


@pytest.mark.parametrize("name,expect_rules", [
    ("woden-collect", True), ("woden-position-watch", True), ("woden-position-watch-ah", True),
    ("woden-pc-health", True), ("woden-research", True), ("woden-research-pm", True), ("woden-overview-0755", True),
    ("woden-overview-1200", True), ("woden-overview-1700", True), ("woden-bottom-watch", True), ("woden-weekly", True),
    ("woden-etrade-keepalive", False), ("woden-governance-audit", False),
])
def test_expect_map_names_the_new_jobs(jh, name, expect_rules):
    rules = jh.run_rules(name)
    assert bool(any(__import__("re").search(rx, name) for rx, _ in jh.EXPECT)) is expect_rules
    if name == "woden-research":
        assert rules["min_chars"] == 40


def test_expect_collect_fail_line_marks_the_run_bad(jh, tmp_path):
    f = tmp_path / "o.md"
    f.write_text("# x\n\n---\ncollect FAIL screen-s1 (live, window 2026-11-09T16:20): exit 3\n", encoding="utf-8")
    assert "bad output" in jh.check_output("woden-collect", str(f), False)
    g = tmp_path / "p.md"
    g.write_text("# x\n\n---\nminute_watch FAIL watch_reader: exit 2\n", encoding="utf-8")
    assert "bad output" in jh.check_output("woden-position-watch", str(g), False)
    h = tmp_path / "q.md"
    h.write_text("# x\n\n---\n", encoding="utf-8")
    assert jh.check_output("woden-collect", str(h), False) is None            # a silent run is fine
