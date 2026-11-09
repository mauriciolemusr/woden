"""Lane sB (Woden spread block -> data): format_check spread_line rule, no spread threshold in prompts,
critic invalidation write-back rule. Offline; reads the Woden script files."""
import importlib.util
import re

from _woden_scripts import SCRIPTS, need


def _fc():
    spec = importlib.util.spec_from_file_location("format_check_sB", need("format_check.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


PITCH = (
    "**🎯 Pitch · 9:20 AM CT**\n"
    "**MCHP (Microchip) · PUT Dec18 $55**\n"
    "\n"
    "**Trade**\n"
    "• Buy 1 PUT $55, limit $4.10 (mid) · **-1.2%** today\n"
    "{extra}"
    "\n"
    "**PITCH CARD**\n"
    "• Hold: 3 weeks, exit 2026-12-18\n"
    "• Why: Breakdown below the 200d with sector rotation out.\n"
    "• Catalysts: 2026-11-18 peer report\n"
    "• Setup: entry $54-56, trigger close below 54 (-2.0%), exit $58, failed retest\n"
    "\n"
    "**👉 Action:** Yes or no?\n"
)
SPREAD = "• spread 73.6%, $120\n"


def _rules(text):
    return [f["rule"] for f in _fc().check(text)["failures"]]


def test_pitch_without_spread_line_fails_and_with_line_passes():
    assert "spread_line" in _rules(PITCH.format(extra=""))
    assert _rules(PITCH.format(extra=SPREAD)) == []
    # an option vehicle in a message without the 🎯 tag is also a pitch
    vehicle_only = "**🚨 Alert · 9:20 AM CT**\n\n**Idea**\n• CALL 25 on ABC · **+1.0%** today\n"
    assert "spread_line" in _rules(vehicle_only)


def test_non_pitch_messages_are_unchanged():
    overview = (
        "**🕛 Midday · 12:00 PM CT**\n**DEFEND · bounce day**\n\n**Market**\n"
        "• SPY (S&P 500 ETF) $736.22 · **+0.5%**\n• put/call ratio 0.8\n"
    )
    assert "spread_line" not in _rules(overview)
    assert _rules(overview) == []


def test_prompts_state_no_spread_threshold_as_a_rule():
    bad = re.compile(r"spread[^.\n]{0,60}(?:<=|>=|<|>|over|above|max|limit|block|flag)[^.\n]{0,20}\d+\s?%"
                     r"|(?:max|flag)_spread_pct_mid\s*\(?\d|block\s+30|flag\s+20", re.I)
    files = ["research_prompt.md", "critic_brief.md"] + sorted(p.name for p in (SCRIPTS / "prompts").glob("overview-*.md"))
    for name in files:
        p = SCRIPTS / name if "/" not in name and name.startswith(("research", "critic")) else SCRIPTS / "prompts" / name
        t = p.read_text(encoding="utf-8")
        assert not bad.search(t), (name, bad.search(t).group(0))
        assert not re.search(r"spread\s*(?:<=|>=)\s*\d", t), name


def test_research_prompt_spread_is_data_with_pitch_line_and_mid_limit():
    t = need("research_prompt.md").read_text(encoding="utf-8")
    assert "`spread X%, $Y`" in t and "PITCH SPREAD LINE" in t
    assert "DATA" in t and "no spread limit exists" in t
    assert "never the ask" in t and "re-pulled at placement" in t
    assert "qty x (ask-bid) x 100" in t


def test_invalidation_write_back_rule_in_prompt_and_critic_brief():
    rp = need("research_prompt.md").read_text(encoding="utf-8")
    cb = need("critic_brief.md").read_text(encoding="utf-8")
    assert "INVALIDATION WRITE-BACK" in rp
    for s in ("invalidation.close_below", "break_level", "usd_at_break", "validate_report.py ticker", "68.75"):
        assert s in rp, s
    assert "INVALIDATION ADJUST" in cb
    assert '"field":"invalidation"' in cb and "usd_at_break" in cb and "break_level" in cb
