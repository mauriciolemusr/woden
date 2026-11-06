"""validate_report.py + the shared schema: the 4 acceptance cases (blueprint 1i), the rules, the V1 switch.

Offline. The script and the schema live in the Woden profile (not in git); tests skip when they are missing.
"""
import importlib.util
import json
import os
import pathlib
import shutil

import pytest

SCRIPTS = pathlib.Path(os.environ.get(
    "WODEN_SCRIPTS", r"C:/Users/you/AppData/Local/hermes/profiles/woden/scripts"))
FIX = pathlib.Path(__file__).parent / "fixtures"
GATE_FIX = pathlib.Path(__file__).parent.parent / "fixtures" / "gate"
if not (SCRIPTS / "validate_report.py").exists():
    pytest.skip("woden scripts folder not present", allow_module_level=True)

_spec = importlib.util.spec_from_file_location("validate_report_t", SCRIPTS / "validate_report.py")
vr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(vr)

NOW = "2026-11-06T12:41:00-06:00"
GOOD = (FIX / "MSFT.md").read_text(encoding="utf-8")


def check(tmp_path, text, rtype="ticker", name="MSFT.md", root=None):
    f = tmp_path / name
    f.write_text(text, encoding="utf-8")
    return vr.validate_report(rtype, str(f), now=NOW, root=root)[0]


def test_good_msft_ticker_passes(tmp_path):
    assert check(tmp_path, GOOD) == []


def test_review_by_only_fails_and_names_target_date(tmp_path):
    errs = check(tmp_path, GOOD.replace('"target_date":"2027-01-29",', ""))
    assert any("horizon.target_date is required" in e for e in errs)


def test_armed_without_trigger_fails(tmp_path):
    lines = [l for l in GOOD.splitlines() if not l.startswith(' "trigger":')]
    errs = check(tmp_path, "\n".join(lines))
    assert any("trigger is required" in e for e in errs)


def test_blueprint_rules_each_fail_with_a_named_field(tmp_path):
    cases = [  # (old, new, expected text)
        ('"status":"ARMED"', '"status":"NO"', "no_reason must be string"),  # NO with no_reason null
        ('"conviction_pct":58', '"conviction_pct":"medium"', "conviction_pct must be integer"),
        ('"conviction_pct":58', '"conviction_pct":158', "conviction_pct must be <= 100"),
        ('"kind":"SHARES","qty":1', '"kind":"CALL","qty":1', "vehicle.strike must be number"),
        ('"expires":"2026-11-20"}', '"expires":"2026-11-20"},"armed":{"x":1}', "armed is not allowed"),
        ('"level":520,', '', None),  # level is optional while the zone exists: still valid
        ('"schema":"woden-reports.v1"', '"schema":"woden-reports.v9"', "version 'woden-reports.v9' is not accepted"),
        ('"asOf":"2026-11-06T12:36:00-06:00"', '"asOf":"2026-11-06T12:10:00-06:00"', "30 min old"),
        ("## 3. Catalysts ahead (dated)", "## 3. Catalysts", "missing heading '## 3. Catalysts ahead (dated)'"),
        ("Conviction 58%", "Conviction 63%", "text says conviction 63%"),
        ("loss 13 USD", "loss 14 USD", "usd_at_break=13.0 does not appear"),
    ]
    for old, new, expect in cases:
        assert old in GOOD, old
        errs = check(tmp_path, GOOD.replace(old, new, 1))
        if expect is None:
            assert errs == [], (old, errs)
        else:
            assert any(expect in e for e in errs), (old, expect, errs)


def test_old_p0_research_format_fails_on_headings(tmp_path):
    errs = check(tmp_path, (GATE_FIX / "MNST.md").read_text(encoding="utf-8"), name="MNST.md")
    assert any("[headings] missing" in e for e in errs)
    assert any("report_type" in e or "written_at" in e for e in errs)  # the P0 verdict has no common header


def test_v1_switch_off_and_on(tmp_path):
    root = tmp_path / "root"
    (root / "workspace" / "state").mkdir(parents=True)
    short = GOOD.replace('"kind":"SHARES","qty":1,"strike":null,"expiry":null', '"kind":"CALL","qty":1,"strike":540,"expiry":"2026-12-18"').replace(
        "VEHICLE: SHARES 1 @ mid", "VEHICLE: CALL 540 2026-12-18")
    sw = root / "workspace" / "state" / "rule_switches.json"
    sw.write_text(json.dumps({"V1_no_short_vehicle": {"on": False, "question": "q"}}))
    off = check(tmp_path, short, root=str(root))
    assert not any("V1" in e for e in off)
    sw.write_text(json.dumps({"V1_no_short_vehicle": {"on": True, "question": "q"}}))
    on = check(tmp_path, short, root=str(root))
    assert any("V1 is ON" in e and "2026-12-18" in e for e in on)


def test_validate_research_loads_the_schema_file_not_its_own_copy(tmp_path):
    src = (SCRIPTS / "validate_research.py").read_text(encoding="utf-8")
    assert "V2_STATUS" not in src and "V2_HORIZON" not in src  # no second copy of the verdict rules
    schema, err = vr.load_schema()
    assert err is None and "verdict" in schema["$defs"]
    bad = {"sym": "MSFT", "direction": "LONG", "conviction_pct": 58, "horizon": {"type": "months", "review_by": "2026-12-04", "why": "x" * 20},
           "entry_zone": [1, 2], "invalidation": {"close_below": 1}, "targets": [3], "expected_move_pct": 1, "catalysts": [], "status": "ACT_NOW"}
    assert any("horizon.target_date is required" in e for e in vr.validate_verdict(bad))
