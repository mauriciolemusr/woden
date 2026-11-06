"""A7.1 main-chat audit line, Y13 budget check, Y9 continuity numbers, job_health --alert format. Offline fixtures."""
import datetime as dt
import importlib.util
import json
import pathlib
import sqlite3
import subprocess
import sys

import pytest

from _woden_scripts import SCRIPTS, need

NOW = "2026-11-06T16:50:00-06:00"
DAY = "2026-11-06"


def load(name):
    spec = importlib.util.spec_from_file_location(name, need(name + ".py"))
    sys.path.insert(0, str(SCRIPTS))
    try:
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
    finally:
        sys.path.pop(0)
    return m


# ---------------------------------------------------------------- A7.1 main chat
def ts(h):
    """Local-time epoch for 2026-11-06 at hour h (the audit reads days in machine local time)."""
    return dt.datetime(2026, 11, 6, h, 0).astimezone().timestamp()


def calls(*names):
    return json.dumps([{"function": {"name": n, "arguments": "{}"}} for n in names])


@pytest.fixture
def root(tmp_path):
    c = sqlite3.connect(tmp_path / "state.db")
    c.execute("create table sessions (id text, source text, parent_session_id text)")
    c.execute("create table messages (id integer primary key, session_id text, role text, content text, tool_calls text, "
              "timestamp real, active integer, display_kind text)")
    for sid, src in (("tg", "telegram"), ("cr", "cron"), ("sa", "subagent")):
        c.execute("insert into sessions values (?,?,?)", (sid, src, "tg" if src == "subagent" else None))
    rows = [  # (session, role, content, tool_calls, hour, active, kind)
        ("tg", "user", "q1", None, 9, 1, None),
        ("tg", "assistant", "", calls("terminal", "terminal", "delegate_task"), 9, 1, None),
        ("tg", "tool", "x", None, 9, 1, None),
        ("tg", "assistant", "answer", None, 9, 1, None),                      # reply 1: 3 calls, delegate
        ("tg", "user", "q2", None, 10, 1, None),
        ("tg", "assistant", "answer", None, 10, 1, None),                     # reply 2: 0 calls
        ("tg", "user", "q3", None, 11, 1, None),
        ("tg", "assistant", "", calls(*["terminal"] * 6), 11, 1, None),       # reply 3: 6 calls (> 5)
        ("tg", "user", "[CONTEXT COMPACTION summary", None, 11, 1, None),     # skipped: not a user message
        ("tg", "assistant", "late", calls("terminal"), 11, 1, None),
        ("tg", "user", "bg done", None, 12, 1, "internal_notification"),      # skipped: system turn
        ("tg", "assistant", "ok", calls("terminal"), 12, 1, None),
        ("tg", "user", "q4", None, 13, 0, None),                              # replayed copy: active=0, ignored
        ("tg", "assistant", "dup", calls("terminal"), 13, 0, None),
        ("cr", "user", "cron", None, 14, 1, None),                            # cron session: excluded
        ("cr", "assistant", "", calls("terminal", "terminal"), 14, 1, None),
        ("sa", "user", "sub", None, 14, 1, None),                             # subagent session: excluded
        ("sa", "assistant", "", calls("delegate_task"), 14, 1, None),
    ]
    for sid, role, content, tc, h, act, kind in rows:
        c.execute("insert into messages (session_id, role, content, tool_calls, timestamp, active, display_kind) "
                  "values (?,?,?,?,?,?,?)", (sid, role, content, tc, ts(h), act, kind))
    c.commit()
    c.close()
    return tmp_path


def test_main_chat_counts_only_the_telegram_session(root):
    ga = load("governance_audit")
    r = ga.check_main_chat(ga.g.root_paths(str(root)), DAY)
    assert r["error"] is None and r["n"] == 3
    assert (r["median"], r["p90"], r["max"], r["over"]) == (3, 6, 6, 1)
    assert r["line"] == "Main chat: median 3 calls/reply, p90 6, delegate 33%, 1 replies > 5 calls"


def test_main_chat_other_day_and_missing_db(root, tmp_path):
    ga = load("governance_audit")
    assert "no replies" in ga.check_main_chat(ga.g.root_paths(str(root)), "2026-11-05")["line"]
    empty = tmp_path / "none"
    empty.mkdir()
    assert ga.check_main_chat(ga.g.root_paths(str(empty)), DAY)["error"] == "state.db not found"


# ---------------------------------------------------------------- Y13 budget
def put(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_budget_lists_only_files_over_target_and_missing_is_not_a_failure(tmp_path):
    jh = load("job_health")
    prof = tmp_path / "hermes" / "profiles" / "woden"
    fleet = tmp_path / "hermes" / "fleet"
    put(prof / "memories" / "MEMORY.md", "m" * 2001)
    put(prof / "memories" / "USER.md", "u" * 2500)                        # exactly at target: ok
    put(fleet / "continuity" / "woden.md", "c" * 10)
    put(prof / "skills" / "project" / "woden-ops" / "SKILL.md", "line\n" * 61)
    put(fleet / "decisions-woden-digest.md", "d\n" * 40)                  # BRIEF is missing
    (name, ok, text, data), = jh.budget_check(str(prof), str(tmp_path / "hermes"))
    assert name == "budget" and ok is True
    assert text == "Budget: MEMORY 2001/2000 OVER, SKILL 61/60 lines OVER"
    assert data["BRIEF"]["status"] == "missing" and data["USER"]["status"] == "ok" and data["DIGEST"]["status"] == "ok"
    before = (prof / "memories" / "MEMORY.md").read_text()
    jh.budget_check(str(prof), str(tmp_path / "hermes"))
    assert (prof / "memories" / "MEMORY.md").read_text() == before        # read only


def test_budget_all_within_targets(tmp_path):
    jh = load("job_health")
    (_, ok, text, _), = jh.budget_check(str(tmp_path / "p"), str(tmp_path))
    assert ok and text == "Budget: all within targets"


# ---------------------------------------------------------------- Y9 continuity numbers
STATE = {"asOf": "2026-11-06T13:40:45-05:00", "accountValue": 2757.21,
         "options": {"pct": 34.16, "positions": [{"symbol": "GME", "quantity": 6.0}]},
         "stock": {"pct": 0.0, "positions": [{"symbol": "CVX", "quantity": 2}]},
         "cash": {"balance": 300.0, "pct": 10.88}, "cashLike": {"marketValue": 1497.21, "pct": 54.3, "positions": []}}
HUMAN = ("# Woden continuity (updated 2026-11-04 07:34 CT)\n## Focus\n- human focus\n## Positions\n"
         "- human position line\n## Open\n- human open\n")


def run_cn(tmp_path, *extra, state=STATE, text=HUMAN, now=NOW):
    sf, cf = tmp_path / "ps.json", tmp_path / "woden.md"
    sf.write_text(json.dumps(state), encoding="utf-8")
    if text is not None:
        cf.write_text(text, encoding="utf-8", newline="")
    p = subprocess.run([sys.executable, "-I", str(need("continuity_numbers.py")), "--state", str(sf), "--file", str(cf),
                        "--now", now, *extra], capture_output=True, text=True, encoding="utf-8")
    return p, cf


def test_numbers_dry_run_changes_nothing_then_write_keeps_human_lines(tmp_path):
    p, cf = run_cn(tmp_path, "--dry-run")
    assert p.returncode == 0 and "+<!-- numbers:start -->" in p.stdout and cf.read_text() == HUMAN
    assert not list(tmp_path.glob("*.bak-*"))
    p, cf = run_cn(tmp_path)
    assert p.returncode == 0, p.stdout
    new = cf.read_text(encoding="utf-8")
    assert new.splitlines()[0] == "# Woden continuity (updated 2026-11-06 16:50 CT)"
    assert "account $2,757.21" in new and "Options 34.2% | Stock 0.0%" in new and "GME opt x6, CVX x2" in new
    assert "2026-11-06T13:40:45-05:00" in new
    a = new.index("<!-- numbers:start -->")
    b = new.index("<!-- numbers:end -->") + len("<!-- numbers:end -->")
    assert new.index("## Positions") < a < new.index("- human position line")
    outside = (new[:a] + new[b:]).split("\n", 1)[1]
    assert outside.replace("\n\n", "\n") == HUMAN.split("\n", 1)[1]
    assert (tmp_path / "woden.md.bak-20261106").read_text() == HUMAN


def test_numbers_second_run_replaces_the_block_only(tmp_path):
    run_cn(tmp_path)
    p, cf = run_cn(tmp_path, state=dict(STATE, accountValue=3000.0), text=None)
    new = cf.read_text(encoding="utf-8")
    assert p.returncode == 0 and new.count("<!-- numbers:start -->") == 1 and "$3,000.00" in new and "2,757" not in new
    assert "- human position line" in new and new.endswith("- human open\n")


def test_numbers_refuses_stale_state_and_broken_markers(tmp_path):
    p, cf = run_cn(tmp_path, now="2026-11-07T17:00:00-06:00")           # asOf is 28 h old
    assert p.returncode == 1 and "REFUSED" in p.stdout and "old" in p.stdout and cf.read_text() == HUMAN
    p, cf = run_cn(tmp_path, text=HUMAN + "<!-- numbers:start -->\n")
    assert p.returncode == 2 and "markers are broken" in p.stdout
    p, cf = run_cn(tmp_path, text="# Woden continuity\n## Focus\n- x\n")
    assert p.returncode == 2 and "## Positions" in p.stdout


def test_numbers_warns_over_3k_chars(tmp_path):
    p, cf = run_cn(tmp_path, text=HUMAN + "x" * 3000 + "\n")
    assert p.returncode == 0 and "WARN" in p.stdout


# ---------------------------------------------------------------- job_health --alert passes format_check
def test_alert_output_passes_format_check_on_forced_failure_fixture(tmp_path):
    fx = pathlib.Path(__file__).parent / "fixtures" / "forced_failure"
    a = subprocess.run([sys.executable, "-I", str(need("job_health.py")), "--cron-dir", str(fx), "--out",
                        str(tmp_path / "o.json"), "--now", "2026-11-06T16:55:00-06:00", "--alert"],
                       capture_output=True, text=True, encoding="utf-8")
    assert a.returncode == 0 and "woden-bad-path-test" in a.stdout
    f = tmp_path / "alert.txt"
    f.write_text(a.stdout, encoding="utf-8")
    c = subprocess.run([sys.executable, "-I", str(need("format_check.py")), "--file", str(f)], capture_output=True, text=True)
    assert c.returncode == 0, c.stdout + c.stderr
