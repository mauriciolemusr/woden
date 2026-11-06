"""Lane use: governance_audit section G (tool usage: Tools used / Senders checked / Old paths) + F delegate trend.
Offline fixtures: a scratch state.db, executions.db, jobs.json, research_prompt.md and format-log under tmp_path."""
import datetime as dt
import importlib.util
import json
import sqlite3
import subprocess
import sys

import pytest

from _woden_scripts import SCRIPTS, need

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


def ts(h, day=(2026, 11, 6)):
    """Local-time epoch (the audit reads days in machine local time)."""
    return dt.datetime(*day, h, 0).astimezone().timestamp()


def term(cmd, cid):
    return json.dumps([{"id": cid, "function": {"name": "terminal", "arguments": json.dumps({"command": cmd})}}])


def other(name, args, cid):
    return json.dumps([{"id": cid, "function": {"name": name, "arguments": json.dumps(args)}}])


PROMPT_LINES = ["Line %02d of the research prompt that is long enough to be sampled by the copy detector ok" % i
                for i in range(30)]
REMINDERS, RESEARCH, GOVAUDIT, SCORE, BOTTOM = "j_rem", "j_res", "j_gov", "j_score", "j_bw"
JOBS = {"jobs": [
    {"id": REMINDERS, "name": "reminders", "script": "action_reminders.py", "deliver": "bot-chat:woden", "prompt": ""},
    {"id": RESEARCH, "name": "research", "script": "radar_scan.py", "deliver": "local", "prompt": "\n".join(PROMPT_LINES)},
    {"id": GOVAUDIT, "name": "audit", "script": "governance_audit.py", "deliver": "telegram", "prompt": ""},
    {"id": SCORE, "name": "score", "script": "scorekeeper.py", "deliver": "local", "prompt": ""},
    {"id": BOTTOM, "name": "bottom", "script": None, "deliver": "telegram", "prompt": "points at the file only"},
]}


@pytest.fixture
def root(tmp_path):
    c = sqlite3.connect(tmp_path / "state.db")
    c.execute("create table sessions (id text, source text, parent_session_id text)")
    c.execute("create table messages (id integer primary key, session_id text, role text, content text, tool_calls text, "
              "timestamp real, active integer, display_kind text)")
    for sid, src, par in (("cr", "cron", None), ("tg", "telegram", None), ("dk", "desktop", None),
                          ("sa_cr", "subagent", "cr"), ("sa_tg", "subagent", "tg"), ("sa_sa", "subagent", "sa_cr")):
        c.execute("insert into sessions values (?,?,?)", (sid, src, par))
    c.commit()
    c.close()
    (tmp_path / "cron").mkdir()
    (tmp_path / "cron" / "jobs.json").write_text(json.dumps(JOBS), encoding="utf-8")
    e = sqlite3.connect(tmp_path / "cron" / "executions.db")
    e.execute("create table executions (id integer primary key, job_id text, status text, claimed_at text, started_at text, "
              "delivery_outcome text)")
    e.commit()
    e.close()
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "research_prompt.md").write_text("\n".join(PROMPT_LINES) + "\n", encoding="utf-8")
    (tmp_path / "workspace" / "governance").mkdir(parents=True)
    return tmp_path


def msg(root, sid, calls_json, h=10, active=1, day=(2026, 11, 6)):
    c = sqlite3.connect(root / "state.db")
    c.execute("insert into messages (session_id, role, content, tool_calls, timestamp, active) values (?,?,?,?,?,?)",
              (sid, "assistant", "", calls_json, ts(h, day), active))
    c.commit()
    c.close()


def run(root, job, started="2026-11-06T09:00:00-06:00", outcome="queued", day="2026-11-06"):
    e = sqlite3.connect(root / "cron" / "executions.db")
    e.execute("insert into executions (job_id, status, claimed_at, started_at, delivery_outcome) values (?,?,?,?,?)",
              (job, "completed", day + "T09:00:00-06:00", started, outcome))
    e.commit()
    e.close()


def usage(root, day=DAY):
    ga = load("governance_audit")
    return ga.check_usage(ga.g.root_paths(str(root)), day)


# ---------------------------------------------------------------- call-form matching
def test_tool_call_forms_match_and_lookalikes_do_not():
    ga = load("governance_audit")

    def hits(cmd):
        return [n for n, rx, _ in ga.USAGE_RX if rx.search(cmd)]

    for cmd, tool in [
        ("woden-data macro", "macro"),
        ("$T/woden-data.exe company-news AAPL --days 3", "company-news"),
        ("woden-data.exe calendar --write", "calendar"),
        ("woden-etrade portfolio-state", "portfolio-state"),
        ("python -I scripts/iv_rank.py NVDA", "iv_rank"),
        ("python scripts/send_checked.py --file m.txt -- hermes send", "send_checked"),
        ("woden-data bottom-pack --json", "bottom-pack"),
        ("woden-data econ-calendar", "econ-calendar"),            # not also `calendar`
    ]:
        assert hits(cmd) == [tool], cmd
    for cmd in ("python scripts/calendar_write.py", "cat state/portfolio-state.json",
                "python scripts/validate_research.py x.md", "grep -n macro notes.md"):
        assert hits(cmd) == [], cmd


def test_shell_variable_alias_is_expanded():
    ga = load("governance_audit")
    cmd = "D=/c/x/.venv/Scripts/woden-data.exe; $D macro > m.json; \"$D\" sec-filings AAPL"
    out = ga.expand_aliases(cmd)
    assert [n for n, rx, _ in ga.USAGE_RX if rx.search(out)] == ["macro", "sec-filings"]


# ---------------------------------------------------------------- Tools used
def test_counts_split_by_source_and_subagent_is_attributed_to_its_parent(root):
    msg(root, "cr", term("woden-data macro", "a"))
    msg(root, "sa_cr", term("woden-data macro", "b"))
    msg(root, "sa_sa", term("woden-data macro", "c"))        # subagent of a subagent of cron
    msg(root, "sa_tg", term("woden-data macro", "d"))
    msg(root, "tg", term("woden-data macro", "e"))
    msg(root, "dk", term("woden-data macro", "f"))
    t = usage(root)["tools"]["macro"]
    assert (t["cron"], t["sub_cron"], t["sub_telegram"], t["telegram"], t["other"]) == (1, 2, 1, 1, 1)
    assert t["used"] is True


def test_telegram_only_use_does_not_count_as_used(root):
    msg(root, "tg", term("woden-etrade portfolio-state", "a"))
    msg(root, "sa_tg", term("woden-etrade portfolio-state", "b"))
    u = usage(root)
    assert u["tools"]["portfolio-state"]["telegram"] == 1 and u["tools"]["portfolio-state"]["used"] is False
    assert "portfolio-state" in u["missing"]


def test_replay_inactive_other_day_and_non_terminal_calls_are_ignored(root):
    msg(root, "cr", term("woden-data macro", "same"))
    msg(root, "cr", term("woden-data macro", "same"))                          # same call id: once
    msg(root, "cr", term("woden-data macro", "r"), active=0)                   # replayed copy
    msg(root, "cr", term("woden-data macro", "old"), day=(2026, 11, 5))        # other day
    msg(root, "cr", other("write_file", {"path": "n.md", "content": "woden-data macro"}, "w"))
    assert usage(root)["tools"]["macro"]["cron"] == 1


def test_no_model_cron_script_runs_count_as_the_tool_itself(root):
    run(root, SCORE)
    run(root, SCORE)
    run(root, SCORE, started=None)                      # claimed, never started
    run(root, SCORE, day="2026-11-05")                  # other day
    run(root, GOVAUDIT)                                 # a job that is not a new tool
    u = usage(root)
    assert u["tools"]["scorekeeper"]["script"] == 2 and u["tools"]["scorekeeper"]["used"] is True
    assert u["tools"]["iv_rank"]["script"] == 0


def test_tools_line_lists_missing_and_all_used_says_none(root):
    u = usage(root)
    assert u["lines"][0].startswith("Tools used: 0/20 (missing: macro, portfolio-state, ")
    ga = load("governance_audit")
    for i, (n, _, script) in enumerate(ga.USAGE_TOOLS):
        msg(root, "cr", term({"macro": "woden-data macro", "portfolio-state": "woden-etrade portfolio-state"}.get(
            n, ("woden-data %s" % n) if script is None else "python scripts/%s" % script), "c%d" % i))
    assert usage(root)["lines"][0] == "Tools used: 20/20 (missing: none)"


# ---------------------------------------------------------------- Senders
def test_senders_count_terminal_sends_and_cron_deliveries(root):
    msg(root, "tg", term('hermes -p woden send -t telegram "plain"', "a"))
    msg(root, "tg", term('python scripts/send_checked.py --file m.txt --label x -- hermes -p woden send -t telegram', "b"))
    msg(root, "dk", term('hermes send -t telegram "one"; hermes send --target telegram "two"', "c"))
    msg(root, "sa_cr", term('hermes -p woden send -t telegram "subagent code mention"', "d"))   # never a real send
    run(root, GOVAUDIT, outcome="delivered")
    run(root, GOVAUDIT, outcome="suppressed")
    run(root, REMINDERS, outcome="delivered")             # deliver bot-chat:woden, not Telegram
    (root / "workspace" / "governance" / "format-log.jsonl").write_text(
        json.dumps({"time": "2026-11-06 09:00:00 CST", "label": "x"}) + "\n"
        + json.dumps({"time": "2026-11-05 09:00:00 CST", "label": "y"}) + "\nnot json\n", encoding="utf-8")
    u = usage(root)
    assert u["senders"] == {"x": 1, "y": 5, "terminal": 3 + 1, "cron_deliveries": 1, "blocked": 1} or \
        u["senders"] == {"x": 1, "y": 5, "terminal": 4, "cron_deliveries": 1, "blocked": 1}
    assert u["lines"][1] == "Senders checked: 1 of 5 Telegram sends went through send_checked"


# ---------------------------------------------------------------- Old paths
def test_old_paths_copies_watch_reads_and_wakes(root):
    run(root, RESEARCH)                                   # inline copy of research_prompt.md
    run(root, RESEARCH)
    run(root, BOTTOM, outcome="delivered")                # prompt points at the file: not a copy
    run(root, REMINDERS, outcome="queued")
    run(root, REMINDERS, outcome="delivered")
    run(root, REMINDERS, outcome="suppressed")
    msg(root, "cr", term("cat workspace/exits/WATCH-A-180C-1218.json", "w1"))
    msg(root, "sa_cr", other("read_file", {"path": "exits/WATCH-AMD-430P-1218.json"}, "w2"))
    msg(root, "cr", term("python scripts/watch_reader.py --armed", "w3"))                 # new path: not counted
    msg(root, "cr", other("write_file", {"path": "exits/WATCH-X.json", "content": "{}"}, "w4"))   # a write, not a read
    u = usage(root)
    assert u["old"] == {"copies": 2, "watch": 2, "wakes": 2}
    assert u["lines"][2] == "Old paths: research prompt copies used 2, WATCH files read 2, action-reminder wakes 2"


# ---------------------------------------------------------------- failures
def test_missing_state_db_and_missing_executions_db(tmp_path, root):
    empty = tmp_path / "empty"
    empty.mkdir()
    u = usage(empty)
    assert u["error"] == "state.db not found" and u["lines"][0] == "Tools used: unavailable (state.db not found)"
    (root / "cron" / "executions.db").unlink()
    msg(root, "cr", term("woden-data macro", "a"))
    u = usage(root)
    assert u["error"] is None and u["tools"]["macro"]["cron"] == 1
    assert any("executions.db not found" in x for x in u["detail"])


# ---------------------------------------------------------------- F trend
def test_delegate_trend_five_trading_days_and_direction(root):
    ga = load("governance_audit")
    c = sqlite3.connect(root / "state.db")
    seq = [((2026, 11, 3), False), ((2026, 11, 4), False), ((2026, 11, 5), True), ((2026, 11, 6), True)]
    for day, delegate in seq:
        c.execute("insert into messages (session_id, role, content, tool_calls, timestamp, active) values ('tg','user','q',null,?,1)",
                  (ts(9, day),))
        tc = json.dumps([{"function": {"name": "delegate_task" if delegate else "terminal", "arguments": "{}"}}])
        c.execute("insert into messages (session_id, role, content, tool_calls, timestamp, active) values ('tg','assistant','a',?,?,1)",
                  (tc, ts(9, day)))
    c.commit()
    c.close()
    r = ga.delegate_trend(ga.g.root_paths(str(root)), DAY)
    assert [d[0] for d in r["days"]] == ["2026-11-02", "2026-11-03", "2026-11-04", "2026-11-05", "2026-11-06"]
    assert [d[1] for d in r["days"]] == [None, 0.0, 0.0, 100.0, 100.0] and r["direction"] == "up"
    assert r["line"].startswith("Main chat delegate share, last 5 trading days: 11-02 no replies, 11-03 0% (1)")
    assert r["line"].endswith("11-06 100% (1) -> up")


# ---------------------------------------------------------------- CLI
def test_usage_only_prints_three_lines_and_writes_nothing(root):
    msg(root, "cr", term("woden-data macro", "a"))
    p = subprocess.run([sys.executable, "-I", str(need("governance_audit.py")), "--usage-only", "--date", DAY,
                        "--root", str(root)], capture_output=True, text=True, encoding="utf-8", timeout=120)
    lines = p.stdout.splitlines()
    assert p.returncode == 0 and len(lines) == 3, p.stderr
    assert lines[0].startswith("Tools used: 1/20 (missing: portfolio-state, ")
    assert lines[1].startswith("Senders checked: 0 of ") and lines[2].startswith("Old paths: research prompt copies used")
    assert not list((root / "workspace" / "governance").glob("audit-*.md"))


def test_full_report_has_section_g_and_f_trend(root, capsys):
    ga = load("governance_audit")
    ga.g.etrade = lambda *a, **k: {"ok": False, "error": "offline test"}      # no live E*TRADE call
    msg(root, "cr", term("woden-data macro", "a"))
    assert ga.main(["--root", str(root), "--date", DAY, "--no-telegram"]) == 0
    md = (root / "workspace" / "governance" / ("audit-%s.md" % DAY)).read_text(encoding="utf-8")
    assert "## G. Tool usage" in md and "- Tools used: 1/20 (missing: portfolio-state," in md
    assert "- Main chat delegate share, last 5 trading days:" in md
    assert "macro: cron agent 1," in md and "-> USED" in md
    out = capsys.readouterr().out
    assert "Tools used: 1/20" in out and "Old paths:" in out
