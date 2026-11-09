"""CUTOVER-4 (lane rsch): the Woden prompt text files name the new tools, the schema headings and the message checks.
Offline. Reads the prompt files in the profile (not in git) and the report schema."""
import json
import re

import pytest

from _woden_scripts import SCRIPTS

PROMPTS = SCRIPTS / "prompts"
SCHEMA = SCRIPTS.parent / "workspace" / "schemas" / "woden-reports.v1.json"

CUTOVER_COMMANDS = [
    "woden-data macro",
    "woden-etrade portfolio-state --account 1744",
    "woden-data company-news SYM",
    "woden-data sec-filings --symbols",
    "woden-data earnings-results SYM",
    "woden-data econ-calendar",
    "woden-data ipo-watch",
    "woden-data bottom-pack",
    "python -I scripts/iv_rank.py SYM",
    "python -I scripts/screen_s4.py --json --max 20",
    "python -I scripts/validate_report.py",
    "events.jsonl",
]
OVERVIEWS = ["overview-0755.md", "overview-1200.md", "overview-1700.md"]


def read(p):
    if not p.exists():
        pytest.skip(f"{p} not found")
    return p.read_text(encoding="utf-8")


def schema():
    if not SCHEMA.exists():
        pytest.skip(f"{SCHEMA} not found")
    return json.loads(SCHEMA.read_text(encoding="utf-8"))


def test_research_prompt_names_every_cutover_tool():
    t = read(SCRIPTS / "research_prompt.md")
    missing = [c for c in CUTOVER_COMMANDS if c not in t]
    assert not missing, missing


def test_research_prompt_is_short_and_ticker_first():
    t = read(SCRIPTS / "research_prompt.md")
    assert len(t.splitlines()) <= 200
    for s in ("$defs/ticker", "$defs/review", "output_schema", "echo $HERMES_SESSION_ID",
              "gate_pitch.py", "trigger", "watch_reader.py", "ACT_NOW only"):
        assert s in t, s
    assert "gate_order" in t and "Never run gate_order" in t


def test_research_prompt_vehicle_and_register_rules():
    t = read(SCRIPTS / "research_prompt.md")
    assert "20% or more" in t and "SHARES or NONE" in t
    assert "memory_register.py list-active" in t
    assert "expired item is never a reason" in t


def test_research_prompt_headings_match_schema():
    t = read(SCRIPTS / "research_prompt.md")
    for h in schema()["x-reports"]["ticker"]["headings"]:
        assert "'## %s'" % h in t, h


def test_critic_brief_has_review_headings_session_and_stock_variant():
    t = read(SCRIPTS / "critic_brief.md")
    for h in schema()["x-reports"]["review"]["headings"]:
        assert "## %s" % h in t, h
    assert "echo $HERMES_SESSION_ID" in t and "session_id" in t
    assert "STOCK variant" in t and "OPTION variant" in t
    assert "own_verdict_written_at" in t and "analyst_file_read_at" in t
    assert "BLIND FIRST" in t and "do not open the analyst file yet" in t


@pytest.mark.parametrize("name", OVERVIEWS + ["bottom-watch.md", "weekly.md"])
def test_message_prompts_end_with_format_check_and_silent(name):
    t = read(PROMPTS / name)
    assert "[SILENT]" in t
    assert "python -I scripts/format_check.py --file" in t
    assert "rewrite" in t.lower()
    assert "NO_CHANGE" in t  # only as "never write NO_CHANGE"
    assert not re.search(r"(?<!Never write )NO_CHANGE(?! )", t.replace("Never write NO_CHANGE", ""))


@pytest.mark.parametrize("name,title", [("overview-0755.md", "☀️ Morning · 07:55 AM CT"),
                                        ("overview-1200.md", "🕛 Midday · 12:00 PM CT"),
                                        ("overview-1700.md", "🌙 EOD · 05:00 PM CT")])
def test_overview_title_and_layout(name, title):
    t = read(PROMPTS / name)
    assert title in t
    low = t.lower()
    assert "at most 3 sections" in low and "at most 10 bullets" in low
    assert "SYM (Name)" in t and "% vs cost" in t
    for tool in ("woden-data bottom-pack", "woden-etrade portfolio-state --account 1744", "state/brief.md"):
        assert tool in t, tool


def test_overview_0755_adds_overview_bullet_and_calendar():
    t = read(PROMPTS / "overview-0755.md")
    assert "python -I scripts/build_brief.py --overview-bullet" in t
    assert "woden-data econ-calendar" in t and "woden-data macro" in t


def test_overview_1700_uses_scorekeeper_and_held_only_earnings():
    t = read(PROMPTS / "overview-1700.md")
    assert "scorekeeper.py --account" in t
    assert "earnings-results" in t and "HELD or PLANNED" in t


def test_bottom_watch_states_rows_and_alert_rule():
    t = read(PROMPTS / "bottom-watch.md")
    for r in ["B%d" % i for i in range(1, 12)]:
        assert r in t, r
    for s in ("SELLING", "CAPITULATION", "BOTTOM-FORMING", "CONFIRMED-UPTREND", "BREAK-CONFIRMED",
              "PARTIAL SIGNAL SET", "partial_signal_set", "validate_report.py market-bottom", "state change"):
        assert s in t, s


def test_weekly_prompt_content():
    t = read(PROMPTS / "weekly.md")
    for s in ("scorekeeper.py --weekly", "memory_register.py list-active", "NEEDS-M", "keep", "close", "at most 3"):
        assert s in t.replace("AT MOST 3", "at most 3"), s


def test_every_script_named_in_the_prompts_exists():
    files = [SCRIPTS / "research_prompt.md", SCRIPTS / "critic_brief.md"] + sorted(PROMPTS.glob("*.md"))
    if not PROMPTS.exists():
        pytest.skip("prompts folder missing")
    names = set()
    for f in files:
        names |= set(re.findall(r"scripts/([A-Za-z0-9_]+\.py)", f.read_text(encoding="utf-8")))
    assert names, "no scripts named"
    # scC: scout_data.py (lane scA) and merge_scouts.py (lane scB) are named by the 3-round prompt;
    # they may land after this lane merges. Every other script must exist.
    later = {"scout_data.py", "merge_scouts.py"}
    missing = sorted(n for n in names if not (SCRIPTS / n).exists() and n not in later)
    assert not missing, missing
