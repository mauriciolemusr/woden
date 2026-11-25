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
        "**Down market · still SELLING**",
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
