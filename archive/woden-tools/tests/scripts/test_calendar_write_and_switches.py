"""calendar_write.py (no-model cron wrapper) and rule_switches.py."""
import importlib.util
import json
import os
import pathlib
import subprocess

import pytest

SCRIPTS = pathlib.Path(os.environ.get(
    "WODEN_SCRIPTS", r"C:/Users/you/AppData/Local/hermes/profiles/woden/scripts"))
if not (SCRIPTS / "calendar_write.py").exists() or not (SCRIPTS / "rule_switches.py").exists():
    pytest.skip("woden scripts folder not present", allow_module_level=True)


def load(name):
    spec = importlib.util.spec_from_file_location(name + "_t", SCRIPTS / (name + ".py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


cw, rs = load("calendar_write"), load("rule_switches")


def out(data):
    return json.dumps({"ok": True, "command": "calendar", "data": data})


def test_calendar_write_is_silent_on_zero_and_one_line_otherwise(monkeypatch, capsys):
    assert cw.summarize(0, out({"added": 0}), "") == (None, 0)
    assert cw.summarize(0, out({"added": 3}), "") == ("**Calendar**: added 3 item(s) to actions/", 0)
    partial = json.dumps({"ok": False, "missing": [{"source": "nasdaq"}, {"source": "nasdaq"}, {"source": "bls_ics"}], "data": {"added": 2}})
    line, code = cw.summarize(10, partial, "")
    assert code == 0 and line == "**Calendar** PARTIAL: bls_ics, nasdaq failed; wrote the rest (added 2)"
    assert cw.summarize(0, "not json", "")[1] == 1
    assert cw.summarize(1, "", "boom")[0].startswith("**Calendar** FAILED exit 1: boom")

    def fake(cmd, **kw):
        assert cmd[1:] == ["calendar", "--write"] and "PYTHONPATH" not in kw["env"]
        return subprocess.CompletedProcess(cmd, 0, out({"added": 0}), "")
    monkeypatch.setattr(cw.subprocess, "run", fake)
    assert cw.main([]) == 0 and capsys.readouterr().out == ""

    def slow(cmd, **kw):
        raise subprocess.TimeoutExpired(cmd, 1)
    monkeypatch.setattr(cw.subprocess, "run", slow)
    assert cw.main(["--timeout", "1"]) == 1 and "FAILED: timeout" in capsys.readouterr().out


def test_rule_switches_default_off_and_reads_on(tmp_path):
    assert rs.get("V1_no_short_vehicle", str(tmp_path)) is False            # no file
    st = tmp_path / "workspace" / "state"
    st.mkdir(parents=True)
    (st / "rule_switches.json").write_text(json.dumps({"V1_no_short_vehicle": {"on": True, "question": "q"}, "A1_armed_replaces_watch": {"on": False}}))
    assert rs.get("V1_no_short_vehicle", str(tmp_path)) is True
    assert rs.get("A1_armed_replaces_watch", str(tmp_path)) is False and rs.get("missing_key", str(tmp_path)) is False
    live = json.loads((SCRIPTS.parent / "workspace" / "state" / "rule_switches.json").read_text())   # the shipped file: 9 keys, all off
    keys = [k for k in live if not k.startswith("_")]
    assert sorted(keys) == sorted(
        "A1_armed_replaces_watch V1_no_short_vehicle Z1_max_loss_per_idea Z2_staged_tranches S1_confirmed_uptrend "
        "S2_time_stop H1_forced_rereview M1_pause_neg_source R1_evening_build".split())
    assert all(live[k]["on"] is False and live[k]["question"] for k in keys)
