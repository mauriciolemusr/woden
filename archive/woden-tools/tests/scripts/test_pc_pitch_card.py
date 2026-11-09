"""Lane pc (Geass order 9): PITCH CARD = 4 required fields (hold_period, why, catalysts, setup).

validate_report ticker: one PASS case, one FAIL case per field (incl. an undated catalyst), NO verdict optional.
format_check: a pitch without a PITCH CARD block FAILS (rule pitch_card), with it PASSES, an overview is unaffected.
Offline. The scripts and the schema live in the Woden profile (not in git)."""
import copy
import importlib.util
import json
import pathlib
import re

import pytest

from _woden_scripts import need

FIX = pathlib.Path(__file__).parent / "fixtures"
NOW = "2026-11-06T12:41:00-06:00"
GOOD = (FIX / "MSFT.md").read_text(encoding="utf-8")
CARD_LINE = re.compile(r'^ "pitch_card":(\{.*\}),\n', re.M)


def _load(name, alias):
    spec = importlib.util.spec_from_file_location(alias, need(name))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def vr():
    return _load("validate_report.py", "validate_report_pc")


@pytest.fixture(scope="module")
def fc():
    return _load("format_check.py", "format_check_pc")


def _with_card(card, text=GOOD):
    """Replace the fixture's pitch_card line with `card` (None = remove the line)."""
    m = CARD_LINE.search(text)
    new = "" if card is None else ' "pitch_card":%s,\n' % json.dumps(card, separators=(",", ":"))
    return text[:m.start()] + new + text[m.end():]


def _errs(vr, tmp_path, text):
    f = tmp_path / "MSFT.md"
    f.write_text(text, encoding="utf-8")
    return vr.validate_report("ticker", str(f), now=NOW)[0]


def _mut(fn):
    card = copy.deepcopy(json.loads(CARD_LINE.search(GOOD).group(1)))
    fn(card)
    return card


def test_pass_case_has_no_errors(vr, tmp_path):
    assert _errs(vr, tmp_path, GOOD) == []


def test_armed_without_pitch_card_fails(vr, tmp_path):
    errs = _errs(vr, tmp_path, _with_card(None))
    assert any("pitch_card is required" in e for e in errs), errs


def test_act_now_without_pitch_card_fails(vr, tmp_path):
    act = GOOD.replace('"status":"ARMED"', '"status":"ACT_NOW"')
    assert any("pitch_card is required" in e for e in _errs(vr, tmp_path, _with_card(None, act)))


def test_no_verdict_may_omit_pitch_card_but_a_present_card_is_checked(vr, tmp_path):
    no = GOOD.replace('"status":"ARMED"', '"status":"NO","no_reason":"No: thesis not ready"')
    assert not any("pitch_card" in e for e in _errs(vr, tmp_path, _with_card(None, no)))
    bad = _with_card(_mut(lambda c: c.pop("why")), no)
    assert any("pitch_card.why is required" in e for e in _errs(vr, tmp_path, bad))


def _drop_exit_date(c):
    c["hold_period"].pop("exit_date")


@pytest.mark.parametrize("label,fn,expect", [
    ("hold_period missing", lambda c: c.pop("hold_period"), "pitch_card.hold_period is required"),
    ("hold unit bad", lambda c: c["hold_period"].update(unit="years"), "pitch_card.hold_period.unit must be one of days/weeks/months"),
    ("hold unit missing", lambda c: c["hold_period"].pop("unit"), "pitch_card.hold_period.unit is required"),
    ("hold no exit", _drop_exit_date, "pitch_card.hold_period needs one of: 'exit_date' or 'exit_event'"),
    ("hold bad date", lambda c: c["hold_period"].update(exit_date="Jan 29"), "pitch_card.hold_period.exit_date has the wrong format"),
    ("why missing", lambda c: c.pop("why"), "pitch_card.why is required"),
    ("why empty", lambda c: c.update(why="  "), "pitch_card.why is too short"),
    ("why too long", lambda c: c.update(why="x" * 301), "pitch_card.why is too long"),
    ("catalysts missing", lambda c: c.pop("catalysts"), "pitch_card.catalysts is required"),
    ("catalysts empty", lambda c: c.update(catalysts=[]), "pitch_card.catalysts needs at least 1 item"),
    ("catalyst undated", lambda c: c["catalysts"].append({"event": "peer report"}), "pitch_card.catalysts[1].date is required"),
    ("catalyst bad date", lambda c: c["catalysts"].append({"date": "soon", "event": "peer report"}), "pitch_card.catalysts[1].date has the wrong format"),
    ("catalyst no event", lambda c: c["catalysts"][0].pop("event"), "pitch_card.catalysts[0].event is required"),
    ("setup missing", lambda c: c.pop("setup"), "pitch_card.setup is required"),
    ("setup no entry_low", lambda c: c["setup"].pop("entry_low"), "pitch_card.setup.entry_low is required"),
    ("setup no entry_high", lambda c: c["setup"].pop("entry_high"), "pitch_card.setup.entry_high is required"),
    ("setup no trigger", lambda c: c["setup"].pop("trigger"), "pitch_card.setup.trigger is required"),
    ("setup empty trigger", lambda c: c["setup"].update(trigger=""), "pitch_card.setup.trigger is too short"),
    ("setup no exit_level", lambda c: c["setup"].pop("exit_level"), "pitch_card.setup.exit_level is required"),
    ("setup zero exit_level", lambda c: c["setup"].update(exit_level=0), "pitch_card.setup.exit_level must be > 0"),
    ("setup no chart_reason", lambda c: c["setup"].pop("chart_reason"), "pitch_card.setup.chart_reason is required"),
    ("setup empty chart_reason", lambda c: c["setup"].update(chart_reason=""), "pitch_card.setup.chart_reason is too short"),
])
def test_each_bad_field_fails_with_a_named_reason(vr, tmp_path, label, fn, expect):
    errs = _errs(vr, tmp_path, _with_card(_mut(fn)))
    assert any(expect in e for e in errs), (label, errs)


def test_exit_event_alone_is_enough(vr, tmp_path):
    def swap(c):
        c["hold_period"].pop("exit_date")
        c["hold_period"].update(unit="weeks", exit_event="close below 507")
    assert _errs(vr, tmp_path, _with_card(_mut(swap))) == []


def test_schema_pitch_card_has_no_type_list_and_no_type_property(vr):
    schema, err = vr.load_schema()
    assert err is None

    def walk(n, path=""):
        if isinstance(n, dict):
            for k, v in n.items():
                assert not (k == "type" and isinstance(v, list)), path
                if k == "properties":
                    assert "type" not in v, path  # no property literally named type
                walk(v, f"{path}/{k}")
        elif isinstance(n, list):
            for i, v in enumerate(n):
                walk(v, f"{path}[{i}]")
    walk(schema["$defs"]["pitch_card"])


# ---------------------------------------------------------------- format_check
PITCH = (
    "**🎯 Pitch · 9:20 AM CT**\n"
    "**MSFT (Microsoft) · SHARES**\n"
    "\n"
    "**Trade**\n"
    "• Buy 1 share, limit $517.50 (mid) · **-0.4%** today\n"
    "• spread 0.1%, $1\n"
    "{card}"
    "\n"
    "**👉 Action:** Yes or no?\n"
)
CARD = (
    "\n"
    "**PITCH CARD**\n"
    "• Hold: 3 months, exit 2027-01-29\n"
    "• Why: Azure growth shows over 2+ quarters.\n"
    "• Catalysts: 2027-01-29 FQ2 report\n"
    "• Setup: entry $515-520, trigger close in zone, exit $507 (-2.5%), retest of the shelf\n"
)
OVERVIEW = (
    "**🕛 Midday · 12:00 PM CT**\n**DEFEND · bounce day**\n\n**Market**\n"
    "• SPY (S&P 500 ETF) $736.22 · **+0.5%**\n"
)


def _rules(fc, text):
    return [f["rule"] for f in fc.check(text)["failures"]]


def test_pitch_without_card_fails(fc):
    assert _rules(fc, PITCH.format(card="")) == ["pitch_card"]


def test_pitch_with_card_passes(fc):
    r = fc.check(PITCH.format(card=CARD))
    assert r["ok"], r["failures"]


@pytest.mark.parametrize("drop", ["Hold", "Why", "Catalysts", "Setup"])
def test_pitch_card_missing_a_line_fails(fc, drop):
    card = "".join(line for line in CARD.splitlines(True) if not line.startswith(f"• {drop}:"))
    fails = fc.check(PITCH.format(card=card))["failures"]
    assert [f["rule"] for f in fails] == ["pitch_card"]
    assert drop in fails[0]["reason"]


def test_undated_catalyst_line_fails(fc):
    card = CARD.replace("2027-01-29 FQ2 report", "next report")
    assert "pitch_card" in _rules(fc, PITCH.format(card=card))


def test_overview_and_non_pitch_unaffected(fc):
    assert _rules(fc, OVERVIEW) == []
    alert = "**🚨 Alert · 9:20 AM CT**\n\n**News**\n• AMD (Advanced Micro Devices) **-2.0%** on a downgrade\n"
    assert "pitch_card" not in _rules(fc, alert)


def test_option_vehicle_pitch_without_tag_needs_card(fc):
    text = "**🚨 Alert · 9:20 AM CT**\n\n**Idea**\n• CALL 25 on ABC · **+1.0%** today\n• spread 5.0%, $10\n"
    assert "pitch_card" in _rules(fc, text)
