"""Lane sB (Woden spread block -> data): format_check spread_line rule. Offline; reads the Woden script files.
The prompt-text tests went with the retired v1 prompts (2026-11-25)."""
import importlib.util
import re

from _woden_scripts import need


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
        "**🕛 Midday · 12:00 PM CT**\n**Down market · bounce day**\n\n**Market**\n"
        "• SPY (S&P 500 ETF) $736.22 · **+0.5%**\n• put/call ratio 0.8\n"
    )
    assert "spread_line" not in _rules(overview)
    assert _rules(overview) == []
