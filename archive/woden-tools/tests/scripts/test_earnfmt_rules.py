"""earnfmt: format_check rules negative_zero, bracket_tag, earnings_name (Geass order 12). Offline."""
import importlib.util
import os
import pathlib
import sys

import pytest

SCRIPTS = pathlib.Path(os.environ.get(
    "WODEN_SCRIPTS", r"C:/Users/you/AppData/Local/hermes/profiles/woden/scripts"))
FIX = pathlib.Path(__file__).parent / "fixtures" / "earnfmt"
if not (SCRIPTS / "format_check.py").exists():
    pytest.skip("woden scripts folder not present", allow_module_level=True)

sys.path.insert(0, str(SCRIPTS))
_spec = importlib.util.spec_from_file_location("format_check", SCRIPTS / "format_check.py")
fc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fc)

EARN_TITLE = "**⏰ Earnings results · 4:35 PM CT**"


def msg(*bullets, title=EARN_TITLE):
    return title + "\n\n**Tue Nov 10 · after the close**\n" + "\n".join("• " + b for b in bullets) + "\n"


def rules(text, **kw):
    return {f["rule"] for f in fc.check(text, **kw)["failures"]}


# --- negative_zero
@pytest.mark.parametrize("zero", ["-0.0%", "-0.00%", "-0%", "−0.0%"])
def test_negative_zero_fails(zero):
    assert "negative_zero" in rules(msg(f"GameStop (GME) · **{zero}** to $24.10"))


@pytest.mark.parametrize("ok", ["0.0%", "+0.0%", "-0.05%", "-10.0%", "-1.5%"])
def test_real_moves_and_plain_zero_pass_negative_zero(ok):
    assert "negative_zero" not in rules(msg(f"GameStop (GME) · **{ok}** to $24.10"))


# --- bracket_tag
@pytest.mark.parametrize("tag", ["[hot]", "[AMC]", "[WE HOLD]", "[x]"])
def test_bracket_tag_fails(tag):
    assert "bracket_tag" in rules(msg(f"GameStop (GME) · **+3.2%** to $24.10 {tag}"))


def test_markdown_link_is_not_a_bracket_tag():
    assert "bracket_tag" not in rules(msg("GameStop (GME) · **+3.2%** to $24.10 · [report](https://example.com/r)"))


# --- earnings_name
def test_bare_ticker_fails_in_an_earnings_message():
    got = fc.check(msg("GME · **+3.2%** to $24.10"))["failures"]
    assert [f["rule"] for f in got] == ["earnings_name"] and "GME" in got[0]["reason"]


def test_name_and_ticker_passes_and_ticker_only_name_passes():
    assert fc.check(msg("GameStop (GME) · **+3.2%** to $24.10", "XYZ (XYZ) · **-1.5%** to $3.00"))["ok"]


def test_earnings_name_hits_only_earnings_messages():
    other = msg("GME · **+3.2%** to $24.10", title="**🕛 Midday · 12:00 PM CT**")
    assert "earnings_name" not in rules(other)
    assert "earnings_name" in rules(other, label="earnings-recap-pre")  # the sender label also marks it


# --- the old texts (real, 11/06 and 11/10) fail the new rules
@pytest.mark.parametrize("name,expected", [
    ("old_pre.txt", {"bracket_tag", "earnings_name"}),
    ("old_post.txt", {"bracket_tag", "negative_zero", "earnings_name"}),
])
def test_old_recap_text_fails_the_new_rules(name, expected):
    text = (FIX / name).read_text(encoding="utf-8")
    res = fc.check(text, label="earnings-recap-post")
    assert not res["ok"] and expected <= {f["rule"] for f in res["failures"]}


def test_old_week_text_fails():
    res = fc.check((FIX / "old_week.txt").read_text(encoding="utf-8"), label="earnings-week")
    got = {f["rule"] for f in res["failures"]}
    assert not res["ok"] and {"title", "earnings_name"} <= got
