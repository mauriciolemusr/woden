"""MSGFIX: the 18:00 evening message does not vanish on a format detail. Replay of the 2026-11-25 draft. Offline."""
import json
import os
import pathlib
import subprocess
import sys

import pytest

SCRIPTS = pathlib.Path(os.environ.get(
    "WODEN_SCRIPTS", r"C:/Users/you/AppData/Local/hermes/profiles/woden/scripts"))
if not (SCRIPTS / "send_checked.py").exists():
    pytest.skip("woden scripts folder not present", allow_module_level=True)
sys.path.insert(0, str(SCRIPTS))
import format_check as fc  # noqa: E402

FIX = pathlib.Path(__file__).parent / "fixtures"
DRAFT = (FIX / "v2_1800_draft.txt").read_text(encoding="utf-8")  # holds "Arm (ARM) $161.51 · **-0.0%**"
SENDER = [sys.executable, "-c",
          "import sys,pathlib;pathlib.Path(sys.argv[1]).write_bytes(sys.stdin.buffer.read())"]


def run(tmp_path, text, *extra):
    msg = tmp_path / "msg.txt"
    msg.write_bytes(text.encode("utf-8"))
    sent = tmp_path / "sent.txt"
    log = tmp_path / "gov" / "format-log.jsonl"
    proc = subprocess.run(
        [sys.executable, str(SCRIPTS / "send_checked.py"), "--file", str(msg), "--label", "v2-1800", *extra,
         "--", *SENDER, str(sent)],
        capture_output=True, timeout=60, env=dict(os.environ, WODEN_FORMAT_LOG=str(log)))
    return proc, sent, log


def test_the_rule_is_not_weakened_the_draft_still_fails_negative_zero():
    assert [f["rule"] for f in fc.check(DRAFT, label="v2-1800")["failures"]] == ["negative_zero"]


def test_default_behaviour_unchanged_attempt_2_without_the_flag_sends_nothing(tmp_path):
    proc, sent, _ = run(tmp_path, DRAFT, "--attempt", "2")
    assert proc.returncode == 1 and not sent.exists()


def test_attempt_1_with_the_flag_still_sends_nothing(tmp_path):
    proc, sent, _ = run(tmp_path, DRAFT, "--attempt", "1", "--send-on-fail")
    assert proc.returncode == 1 and not sent.exists()


def test_attempt_2_with_the_flag_sends_the_message_with_a_head_line(tmp_path):
    proc, sent, log = run(tmp_path, DRAFT, "--attempt", "2", "--send-on-fail")
    assert proc.returncode == 0
    lines = sent.read_text(encoding="utf-8").split("\n")
    assert lines[0] == "Format check failed: negative_zero" and lines[1] == ""
    assert lines[2] == "**🌙 Evening · 6:00 PM CT**"
    assert "-0.0%" in sent.read_text(encoding="utf-8")  # the text is not edited
    assert json.loads(log.read_text(encoding="utf-8").splitlines()[0])["attempt"] == 2  # failure still logged


def test_head_line_names_each_failed_rule(tmp_path):
    bad = DRAFT.replace("• VIX 28.29 · **+7.3%**, still above 3-month VIX (near-term fear); 10-year 4.85%, down 6 bp",
                        "• VIX $28.29, still above 3-month VIX (near-term fear)")  # a price without % too
    assert bad != DRAFT
    proc, sent, _ = run(tmp_path, bad, "--attempt", "2", "--send-on-fail")
    assert proc.returncode == 0
    assert sent.read_text(encoding="utf-8").split("\n")[0] == "Format check failed: price, negative_zero"


def test_empty_no_change_and_footer_texts_are_never_sent(tmp_path):
    footer = "**🌙 Evening · 6:00 PM CT**\n**x**\n\ncronjob response: done"
    for n, text in enumerate(["NO_CHANGE", "", footer]):
        folder = tmp_path / f"case{n}"
        folder.mkdir()
        proc, sent, _ = run(folder, text, "--attempt", "2", "--send-on-fail")
        assert proc.returncode == 1 and not sent.exists(), text


def test_the_fixed_draft_passes_and_goes_out_without_a_head_line(tmp_path):
    proc, sent, _ = run(tmp_path, DRAFT.replace("-0.0%", "0.0%"), "--attempt", "2", "--send-on-fail")
    assert proc.returncode == 0
    assert sent.read_text(encoding="utf-8").startswith("**🌙 Evening")
