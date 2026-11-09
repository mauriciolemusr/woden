"""The live Hermes gateway crashes a parent run when any delegate_task argument dict has a non-string "type".
The report schema has properties named "type" (trigger.type, horizon.type), so research_prompt.md must keep
the HERMES OUTPUT_SCHEMA SWITCH OFF until bot-master confirms the gateway restart with the fix (2026-11-09)."""
import json
from pathlib import Path

import pytest

P = Path("C:/Users/you/AppData/Local/hermes/profiles/woden")
SCHEMA = P / "workspace/schemas/woden-reports.v1.json"
PROMPT = P / "scripts/research_prompt.md"


def _non_string_types(v, path=""):
    out = []
    if isinstance(v, dict):
        t = v.get("type")
        if t is not None and not isinstance(t, str):
            out.append(path)
        for k, x in v.items():
            out += _non_string_types(x, path + "/" + k)
    elif isinstance(v, list):
        for i, x in enumerate(v):
            out += _non_string_types(x, f"{path}[{i}]")
    return out


def test_prompt_keeps_output_schema_off_while_schema_would_crash_hermes():
    if not SCHEMA.exists() or not PROMPT.exists():
        pytest.skip("woden profile not present")
    bad = _non_string_types(json.loads(SCHEMA.read_text(encoding="utf-8")))
    text = PROMPT.read_text(encoding="utf-8")
    if bad:
        assert "HERMES OUTPUT_SCHEMA SWITCH = OFF" in text, f"schema has non-string type at {bad}; switch must be OFF"
        assert "NEVER pass output_schema" in text
