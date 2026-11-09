"""Lane scC: wide-scouting prompts (3-round research prompt, 15 angle prompts, overview Radar section).
Offline. Reads the prompt files in the Woden profile (not in git) and one fixture merge file."""
import importlib.util
import json
import pathlib
import re

import pytest

from _woden_scripts import SCRIPTS

PROMPTS = SCRIPTS / "prompts"
SCOUT = PROMPTS / "scout"
FIXTURE = pathlib.Path(__file__).parent / "fixtures" / "scC_merge_sample.json"
CONFIG = SCRIPTS.parent / "workspace" / "state" / "scout_config.json"
ANGLES = ["insiders", "unusual_options", "unusual_volume", "news", "chart", "value", "sector",
          "sentiment", "earnings", "core", "ipo", "smallcap", "squeeze", "puts", "macro"]
OVERVIEWS = ["overview-0755.md", "overview-1200.md", "overview-1700.md"]


def read(p):
    if not p.exists():
        pytest.skip(f"{p} not found")
    return p.read_text(encoding="utf-8")


def test_all_15_angle_prompts_exist_with_the_scout_contract():
    for a in ANGLES:
        t = read(SCOUT / f"{a}.md")
        for s in ("LOOK FOR", "RAW FIELDS THAT MATTER", "WHAT MAKES A NAME INTERESTING", "NOISE",
                  "echo $HERMES_SESSION_ID", "python -I scripts/validate_report.py scout",
                  "at most 10", "never decide a trade", '"report_type":"scout"', f'"angle":"{a}"',
                  "why_interesting", "asOf", "agent_role"):
            assert s.lower() in t.lower(), (a, s)
        assert len(t.splitlines()) <= 40, a


def test_angle_prompts_are_exactly_the_15_ids_and_match_the_config_when_present():
    read(SCOUT / "chart.md")
    assert sorted(p.stem for p in SCOUT.glob("*.md")) == sorted(ANGLES)
    if CONFIG.exists():
        cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
        assert set(cfg["angles"]) == set(ANGLES)


def test_research_prompt_names_the_three_rounds_and_the_scripts():
    t = read(SCRIPTS / "research_prompt.md")
    for s in ("R0", "R1", "R2", "R3", "scripts/scout_data.py --all", "scripts/merge_scouts.py",
              "python -I scripts/validate_report.py scout", "scripts/prompts/scout/<angle>.md",
              "--as-scout", "agent_role \"script-fallback\"", "max_concurrent_children",
              "scout_flags", "ONE delegate_task batch"):
        assert s in t, s
    for a in ANGLES:
        assert a in t, a


def test_research_prompt_keeps_the_cutover_pieces():
    t = read(SCRIPTS / "research_prompt.md")
    assert len(t.splitlines()) <= 200
    for s in ("$defs/ticker", "$defs/review", "echo $HERMES_SESSION_ID", "ACT_NOW only",
              "Never run gate_order", "memory_register.py list-active", "SHARES or NONE",
              "expired item is never a reason", "watch_reader.py", "FILES ONLY"):
        assert s in t, s


def test_research_prompt_has_pitch_bar_blocks_and_final_counts():
    t = read(SCRIPTS / "research_prompt.md")
    for s in ("PITCH BAR", "pitch.min_angles_agree", "FIGHTING THE TREND", "CHASING",
              "OPTION EXPIRING BEFORE THESIS", "EARNINGS HOLD WITH NO EDGE", "within 1% of the live mid",
              "BLIND", "S agents + F fallback", "timings: R0"):
        assert s in t, s
    assert "shortlist-<HHMM>.json" in t and "do not write or validate a shortlist" in t


def test_research_prompt_critic_context_stays_blind_of_scout_angles():
    t = read(SCRIPTS / "research_prompt.md")
    assert "NOT contain the thesis, conviction, verdict, entry zone, the scout angles" in t


@pytest.mark.parametrize("name", OVERVIEWS)
def test_overview_has_radar_section_and_keeps_the_message_checks(name):
    t = read(PROMPTS / name)
    assert "Section Radar" in t and "merge-*.json" in t and "n_angles" in t
    assert "python -I scripts/format_check.py --file" in t and "[SILENT]" in t
    low = t.lower()
    assert "at most 3 sections" in low and "at most 10 bullets" in low
    if name != "overview-1700.md":  # the EOD message is always sent on a session day
        assert "Radar alone never makes a message" in t


def test_overview_0755_keeps_market_headlines_line():
    t = read(PROMPTS / "overview-0755.md")
    assert "woden-data market-headlines" in t and "send_checked" in t


def _format_check():
    p = SCRIPTS / "format_check.py"
    if not p.exists():
        pytest.skip("format_check.py missing")
    spec = importlib.util.spec_from_file_location("format_check_scC", p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def render_overview(merge: dict) -> str:
    """Build a sample 07:55 overview whose Radar section follows the prompt: top 3-4 picked names."""
    top = sorted(merge["picked"], key=lambda r: -r["n_angles"])[:4]
    radar = [f"• {r['symbol']} ({r['name']}): {r['n_angles']} screens · {', '.join(r['angles'])} · {r['reason']}" for r in top]
    return "\n".join([
        "**☀️ Morning · 07:55 AM CT**",
        "**DEFEND · still SELLING**",
        "",
        "**Market**",
        "• SPY (SPDR S&P 500 ETF) futures $601.20 · **-0.3%**",
        "• VIX 19.4 · **+2.1%**",
        "",
        "**Account**",
        "• GME (GameStop) $24.10 / $24.12 · **+11.0% vs cost**",
        "",
        "**Radar**",
        *radar,
    ]) + "\n"


def test_sample_overview_with_radar_from_fixture_merge_passes_format_check():
    fc = _format_check()
    merge = json.loads(FIXTURE.read_text(encoding="utf-8"))
    text = render_overview(merge)
    res = fc.check(text)
    assert res["ok"], res["failures"]
    assert text.count("• ") <= 10
    assert re.search(r"^\*\*Radar\*\*$", text, re.M)
    assert "NVDA (NVIDIA): 3 screens" in text


def test_radar_over_the_bullet_cap_fails_format_check():
    fc = _format_check()
    merge = json.loads(FIXTURE.read_text(encoding="utf-8"))
    bad = render_overview(merge) + "\n".join(f"• X{i} (Name): 1 screens · news · why" for i in range(8)) + "\n"
    assert not fc.check(bad)["ok"]
