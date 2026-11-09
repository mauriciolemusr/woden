"""sC: `trigger` may be null (or absent) on NO verdicts; ARMED still needs a full trigger object.

Evidence: run 0512 LRN / ETON analysts dropped the key because the schema rejected `trigger: null`.
Nullable = anyOf (no JSON Schema type list). Offline. Schema and script live in the Woden profile (not in git)."""
import copy
import importlib.util
import json
import os
import pathlib

import pytest

SCRIPTS = pathlib.Path(os.environ.get(
    "WODEN_SCRIPTS", r"C:/Users/you/AppData/Local/hermes/profiles/woden/scripts"))
if not (SCRIPTS / "validate_report.py").exists():
    pytest.skip("woden scripts folder not present", allow_module_level=True)

_spec = importlib.util.spec_from_file_location("validate_report_sC", SCRIPTS / "validate_report.py")
vr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(vr)

NO_VERDICT = {
    "sym": "LRN", "direction": "LONG", "conviction_pct": 34,
    "horizon": {"type": "weeks", "target_date": "2026-12-18", "why": "six weeks to let the thesis show in price"},
    "entry_zone": [73.0, 75.5], "invalidation": {"close_below": 71.4}, "targets": [80.2, 85.5],
    "expected_move_pct": 7.0, "catalysts": [], "status": "NO",
    "no_reason": "thin edge: one independent source",
}
TRIGGER = {"type": "close_above", "level": 80.2, "expires": "2026-12-18"}


def verdict(**kw):
    v = copy.deepcopy(NO_VERDICT)
    for k, val in kw.items():
        if val is vr_absent:
            v.pop(k, None)
        else:
            v[k] = val
    return v


vr_absent = object()


def test_no_verdict_with_trigger_null_passes():
    assert vr.validate_verdict(verdict(trigger=None)) == []


def test_no_verdict_with_trigger_key_absent_passes():
    assert "trigger" not in NO_VERDICT
    assert vr.validate_verdict(verdict()) == []


def test_armed_verdict_needs_a_full_trigger_and_names_the_field():
    armed_null = vr.validate_verdict(verdict(status="ARMED", trigger=None, no_reason=None))
    assert any(e.startswith("trigger ") for e in armed_null), armed_null
    armed_absent = vr.validate_verdict(verdict(status="ARMED", trigger=vr_absent, no_reason=None))
    assert any("trigger is required" in e for e in armed_absent), armed_absent
    assert vr.validate_verdict(verdict(status="ARMED", trigger=TRIGGER, no_reason=None)) == []


def test_schema_has_no_type_list_and_trigger_is_anyof():
    schema, err = vr.load_schema()
    assert err is None

    def lists(n):
        if isinstance(n, dict):
            return [1 for k, v in n.items() if k == "type" and isinstance(v, list)] + [x for v in n.values() for x in lists(v)]
        if isinstance(n, list):
            return [x for v in n for x in lists(v)]
        return []

    assert lists(schema) == []
    prop = schema["$defs"]["verdict"]["properties"]["trigger"]
    assert prop["anyOf"] == [{"$ref": "#/$defs/trigger"}, {"type": "null"}]
    assert schema["$defs"]["verdict"]["properties"]["status"]["enum"] == ["ACT_NOW", "ARMED", "NO"]  # no WATCH status
