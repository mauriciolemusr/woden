"""Lane gA: schema fields vehicle.limit_cap + trigger.not_before; still no type list, no new property named "type"; validate_report accepts them."""
import importlib.util
import json
import re
from pathlib import Path

import pytest

P = Path("C:/Users/you/AppData/Local/hermes/profiles/woden")
SCHEMA = P / "workspace/schemas/woden-reports.v1.json"
VALIDATOR = P / "scripts/validate_report.py"
MSFT = Path(__file__).parent / "scripts" / "fixtures" / "MSFT.md"
NOW = "2026-11-06T12:41:00-06:00"
pytestmark = pytest.mark.skipif(not (SCHEMA.exists() and VALIDATOR.exists()), reason="woden profile not present")


def _walk(node, path=""):
    if isinstance(node, dict):
        yield path, node
        for k, v in node.items():
            yield from _walk(v, path + "/" + k)
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from _walk(v, f"{path}[{i}]")


def test_schema_has_limit_cap_and_not_before_without_type_lists_or_new_type_properties():
    s = json.loads(SCHEMA.read_text(encoding="utf-8"))
    d = s["$defs"]
    cap = d["vehicle"]["properties"]["limit_cap"]
    assert [b.get("type") for b in cap["anyOf"]] == ["number", "null"] and "limit_cap" not in d["vehicle"].get("required", [])
    nb = d["trigger"]["properties"]["not_before"]
    assert [b.get("type") for b in nb["anyOf"]] == ["string", "null"] and "not_before" not in d["trigger"]["required"]
    assert re.fullmatch(nb["anyOf"][0]["pattern"], "09:15") and not re.fullmatch(nb["anyOf"][0]["pattern"], "9:15")
    assert [p for p, n in _walk(s) if isinstance(n.get("type"), list)] == []
    holders = sorted(p for p, n in _walk(s) if isinstance(n.get("properties"), dict) and "type" in n["properties"])
    assert holders == ["/$defs/trigger", "/$defs/verdict/properties/horizon"]   # the two that existed before gA


def _check(tmp_path, text):
    spec = importlib.util.spec_from_file_location("validate_report_gA", VALIDATOR)
    vr = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(vr)
    f = tmp_path / "MSFT.md"
    f.write_text(text, encoding="utf-8")
    return vr.validate_report("ticker", str(f), now=NOW)[0]


def test_validate_report_accepts_shares_with_null_limit_cap_and_a_not_before_and_rejects_bad_values(tmp_path):
    good = MSFT.read_text(encoding="utf-8")
    assert _check(tmp_path, good) == []
    shares = good.replace('"limit_basis":"live mid at gate",', '"limit_basis":"live mid at gate","limit_cap":null,')
    assert shares != good and _check(tmp_path, shares) == []
    nb = shares.replace('"expires":"2026-11-20"}', '"expires":"2026-11-20","not_before":"09:15"}')
    assert nb != shares and _check(tmp_path, nb) == []
    assert _check(tmp_path, nb.replace('"not_before":"09:15"', '"not_before":null')) == []
    bad_cap = _check(tmp_path, shares.replace('"limit_cap":null', '"limit_cap":"1.70"'))
    assert any("limit_cap" in e for e in bad_cap), bad_cap
    bad_nb = _check(tmp_path, nb.replace('"09:15"', '"9:15 CT"'))
    assert any("not_before" in e for e in bad_nb), bad_nb
