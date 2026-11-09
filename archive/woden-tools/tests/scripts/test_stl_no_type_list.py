"""STL (lane stl): no JSON Schema "type": [..] list anywhere a delegate_task output_schema can reach.

A list-valued "type" in delegate_task arguments crashes the Hermes parent (TypeError: unhashable list).
Nullable = anyOf: [{"type": X}, {"type": "null"}]. Offline. Reads the Woden profile (not in git)."""
import importlib.util
import json

import pytest

from _woden_scripts import SCRIPTS

PROFILE = SCRIPTS.parent
SCHEMAS = PROFILE / "workspace" / "schemas"
FIX = __import__("pathlib").Path(__file__).parent / "fixtures"
ROUNDS = {"R1 scout": "scout", "R2 ticker": "ticker", "R3 review": "review", "portfolio-fit": "portfolio-fit"}


def type_lists(node, path=""):
    """Paths of every list-valued "type" key, at any depth."""
    out = []
    if isinstance(node, dict):
        for k, v in node.items():
            if k == "type" and isinstance(v, list):
                out.append(f"{path}/type")
            out += type_lists(v, f"{path}/{k}")
    elif isinstance(node, list):
        for i, v in enumerate(node):
            out += type_lists(v, f"{path}[{i}]")
    return out


def main_schema():
    p = SCHEMAS / "woden-reports.v1.json"
    if not p.exists():
        pytest.skip(f"{p} not found")
    return json.loads(p.read_text(encoding="utf-8"))


def test_every_schema_file_has_no_type_list():
    files = sorted(SCHEMAS.rglob("*.json")) if SCHEMAS.exists() else []
    if not files:
        pytest.skip("no schema files")
    bad = {f.name: type_lists(json.loads(f.read_text(encoding="utf-8"))) for f in files}
    assert not {k: v for k, v in bad.items() if v}, bad


@pytest.mark.parametrize("rnd", list(ROUNDS))
def test_output_schema_per_round_has_no_type_list(rnd):
    s = main_schema()
    d = ROUNDS[rnd]
    assert d in s["$defs"], d
    out = {"$ref": f"#/$defs/{d}", "$defs": s["$defs"]}  # exactly as research_prompt.md builds it
    assert type_lists(out) == []


def _vr():
    p = SCRIPTS / "validate_report.py"
    if not p.exists():
        pytest.skip(f"{p} not found")
    spec = importlib.util.spec_from_file_location("validate_report_stl", p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _check(tmp_path, text):
    f = tmp_path / "MSFT.md"
    f.write_text(text, encoding="utf-8")
    return _vr().validate_report("ticker", str(f), now="2026-11-06T12:41:00-06:00")[0]


def test_validate_report_accepts_null_strike_expiry_and_rejects_wrong_type(tmp_path):
    good = (FIX / "MSFT.md").read_text(encoding="utf-8")
    assert '"kind":"SHARES"' in good and '"strike":null,"expiry":null' in good
    assert _check(tmp_path, good) == []  # SHARES vehicle, strike null, expiry null
    errs = _check(tmp_path, good.replace('"strike":null', '"strike":"abc"'))
    assert any("vehicle.strike must be number" in e for e in errs), errs
