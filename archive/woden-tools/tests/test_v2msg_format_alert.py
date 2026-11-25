"""v2msg msg-format (M1, M2, M4): old words fail the check, the alert renderer, send or [SILENT], retired prompts.

Offline. No model, no network, no send. The check script lives in the Woden profile (not in git)."""
import importlib.util
import json
import os
import pathlib
import subprocess
import sys
from datetime import datetime

import pytest

from woden_data import wake

SCRIPTS = pathlib.Path(os.environ.get("WODEN_SCRIPTS", r"C:\Users\you\AppData\Local\hermes\profiles\woden\scripts"))
if not (SCRIPTS / "format_check.py").exists():
    pytest.skip("woden scripts folder not present", allow_module_level=True)

_spec = importlib.util.spec_from_file_location("format_check_v2msg", SCRIPTS / "format_check.py")
fc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fc)

SPEC = {
    "changes": ["news"], "company": "GameStop", "symbol": "GME", "time": "2026-11-24T08:39:00-06:00",
    "headline": "GameStop gets a Buy rating",
    "line": "An analyst started GME at Buy while the market falls; this supports our shares.",
    "bullets": ["GME $27.67 · **+1.3%** today", "Above yesterday's high of $27.36 (**+1.3%** today)"],
    "action": None,
}


def message(bullet):
    return f"**🚨 Test · 9:20 AM CT**\n\n**Section**\n• {bullet}\n"


@pytest.mark.parametrize("bullet", [
    "PITCH CARD", "**PITCH CARD**", "DEFEND stance: wait", "the name is ARMED", "a T4 trigger fired", "LULD pause",
    "two names on the board", "**Board**", "fired in the 12:00 sweep", "board names that fired", "today's board is empty", "Hold: 3 weeks", "**Why:** relative strength",
    "Catalysts: 2026-12-16 earnings", "Setup: a close above the high", "price 35 -> 37",
])
def test_each_old_word_fails_the_format_check(bullet):
    rules = [f["rule"] for f in fc.check(message(bullet))["failures"]]
    assert "plain_english" in rules, bullet


@pytest.mark.parametrize("bullet", [
    "The board of directors approved a buyback", "GameStop's board approves the plan", "Gains across the board",
    "A clipboard on the dashboard", "Sweeping tariffs return", "Buyers defend the low", "AT&T rose",
    "Here is why: no news", "They hold the shares", "Job woden-v2-sweep failed",
])
def test_plain_english_with_similar_words_passes(bullet):
    assert fc.plain_english_problems(bullet) == [], bullet


def test_render_follows_the_v2_standard_and_passes_the_check():
    text = wake.render_alert(SPEC)
    assert text.split("\n") == [
        "**🚨 GameStop gets a Buy rating · 8:39 AM CT**",
        "",
        "**GameStop (GME)**",
        SPEC["line"],
        "• GME $27.67 · **+1.3%** today",
        "• Above yesterday's high of $27.36 (**+1.3%** today)",
        "",
        "**👉 Action:** No action needed",
    ]
    result = fc.check(text, label="pm-GME")
    assert result["ok"], result["failures"]


def test_nothing_changed_is_silent_and_bad_specs_are_refused():
    assert wake.render_alert({"changes": []}) == "[SILENT]"
    for patch in ({"changes": None}, {"changes": ["hold"]}, {"bullets": ["one"]}, {"bullets": ["a"] * 5}, {"line": " "}):
        with pytest.raises(ValueError):
            wake.render_alert({**SPEC, **patch})


def test_a_position_alert_needs_an_action_and_a_hold_with_nothing_to_do_fails():
    old_ant = ("**🚨 ANT (Anthropic) 12:02 CT: HOLD the 3 shares**\n**Position**\n- ANT $81.47, -7.0% today\n")
    assert [f["rule"] for f in fc.check(old_ant, label="pm-ANT")["failures"]] == ["alert_action"]
    assert [f["rule"] for f in fc.check(old_ant + "\n**👉 Action:** Nothing needed from you now\n", label="pm-ANT")["failures"]] \
        == ["no_change_alert"]
    sold = "**✅ Sold AMZN · 9:20 AM CT**\n\n**Sale**\n• Sold 1 call\n\n**👉 Action:** No action needed\n"
    assert fc.check(sold, label="pm-AMZN")["ok"]
    assert fc.check(old_ant)["ok"]  # other senders are not position alerts


def test_cli_to_send_checked_sends_the_alert_and_nothing_when_unchanged(tmp_path):
    """The real code path: spec -> `wake alert` -> send_checked.py -> send command (a fake that keeps stdin)."""
    sink = [sys.executable, "-c", "import sys,pathlib;pathlib.Path(sys.argv[1]).write_bytes(sys.stdin.buffer.read())"]
    env = dict(os.environ, WODEN_FORMAT_LOG=str(tmp_path / "format.jsonl"))
    for name, changes in (("sent", ["news"]), ("silent", [])):
        spec, out, got = tmp_path / f"{name}.json", tmp_path / f"{name}.txt", tmp_path / f"{name}.sent"
        spec.write_text(json.dumps({**SPEC, "changes": changes}), encoding="utf-8")
        assert wake.main(["alert", "--spec", str(spec), "--out", str(out)]) == 0
        proc = subprocess.run(
            [sys.executable, "-I", str(SCRIPTS / "send_checked.py"), "--file", str(out), "--label", "pm-GME", "--", *sink, str(got)],
            capture_output=True, text=True, encoding="utf-8", timeout=60, env=env)
        assert proc.returncode == 0, proc.stdout
        assert got.exists() == bool(changes), proc.stdout
    assert "[SILENT]: nothing sent" in proc.stdout


def test_a_failed_build_leaves_no_old_message_to_send(tmp_path):
    spec, out = tmp_path / "s.json", tmp_path / "m.txt"
    out.write_text("an older alert", encoding="utf-8")
    spec.write_text("{}", encoding="utf-8")
    assert wake.main(["alert", "--spec", str(spec), "--out", str(out)]) == 1 and not out.exists()


def test_wake_prompt_carries_the_meaningful_only_rule_and_the_send_step():
    text = wake.build_prompt({"source": "tape-watch", "kind": "move5", "symbol": "ANT", "ts": datetime(2026, 11, 24).isoformat(),
                              "summary": "ANT down 7%", "data": {}})
    assert "ONLY when it changes what we do" in text and "Send ONE message" not in text
    assert "woden_data.wake alert --spec" in text and "pm-ANT.json" in text
    assert "--label pm-ANT -- " in text and "send --to telegram --file -" in text


def test_retired_v1_prompts_are_gone_and_no_enabled_job_names_them():
    retired = ["research_prompt.md", "critic_brief.md", "prompts/overview-0755.md", "prompts/overview-1200.md",
               "prompts/overview-1700.md", "prompts/weekly.md", "prompts/bottom-watch.md", "prompts/scout"]
    assert [r for r in retired if (SCRIPTS / r).exists()] == []
    jobs = SCRIPTS.parent / "cron" / "jobs.json"
    if jobs.exists():
        data = json.loads(jobs.read_text(encoding="utf-8-sig"))
        for job in data["jobs"] if isinstance(data, dict) else data:
            if job.get("enabled"):
                hits = [r for r in retired if r.split("/")[-1] in (job.get("prompt") or "")]
                assert not hits, (job.get("name"), hits)
