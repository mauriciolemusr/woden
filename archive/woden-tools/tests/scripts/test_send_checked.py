"""send_checked.py: sends only a passing text; logs every failure. Offline."""
import json
import os
import pathlib
import subprocess
import sys

import pytest

SCRIPTS = pathlib.Path(os.environ.get(
    "WODEN_SCRIPTS", r"C:/Users/you/AppData/Local/hermes/profiles/woden/scripts"))
FIX = pathlib.Path(__file__).parent / "fixtures"
if not (SCRIPTS / "send_checked.py").exists():
    pytest.skip("woden scripts folder not present", allow_module_level=True)

GOOD = (FIX / "good_midday.txt").read_text(encoding="utf-8")
# the "send command": copies its stdin to a file, so a test can see what was sent
SENDER = [sys.executable, "-c",
          "import sys,pathlib;pathlib.Path(sys.argv[1]).write_bytes(sys.stdin.buffer.read())"]


def run(tmp_path, text, *extra, sender=None):
    msg = tmp_path / "msg.txt"
    msg.write_bytes(text.encode("utf-8"))
    sent = tmp_path / "sent.txt"
    log = tmp_path / "gov" / "format-log.jsonl"
    cmd = sender or SENDER + [str(sent)]
    proc = subprocess.run(
        [sys.executable, str(SCRIPTS / "send_checked.py"), "--file", str(msg), *extra, "--", *cmd],
        capture_output=True, timeout=60, env=dict(os.environ, WODEN_FORMAT_LOG=str(log)))
    return proc, sent, log


def test_pass_runs_the_send_command_with_the_text(tmp_path):
    proc, sent, log = run(tmp_path, GOOD)
    assert proc.returncode == 0
    assert sent.read_text(encoding="utf-8").strip() == GOOD.strip()
    assert not log.exists()


def test_fail_never_sends_and_logs_a_row(tmp_path):
    bad = GOOD.replace(" · **+0.4%**", "")
    proc, sent, log = run(tmp_path, bad, "--attempt", "2", "--label", "midday")
    assert proc.returncode == 1
    assert not sent.exists()
    assert b"[price]" in proc.stdout
    row = json.loads(log.read_text(encoding="utf-8").splitlines()[0])
    assert row["attempt"] == 2 and row["label"] == "midday"
    assert row["first_line"].startswith("**🕛 Midday")
    assert row["failures"][0].startswith("[price]") and row["time"]


def test_silent_sends_nothing_and_exits_zero(tmp_path):
    proc, sent, log = run(tmp_path, "[SILENT]\n")
    assert proc.returncode == 0 and not sent.exists() and not log.exists()
    assert b"[SILENT]" in proc.stdout


def test_no_change_is_not_sent_and_exits_one(tmp_path):
    proc, sent, log = run(tmp_path, "NO_CHANGE\n")
    assert proc.returncode == 1 and not sent.exists()
    assert b"[no_change]" in proc.stdout
    assert "[no_change]" in json.loads(log.read_text(encoding="utf-8").splitlines()[0])["failures"][0]


def test_no_change_inside_a_good_message_is_not_sent(tmp_path):
    proc, sent, _ = run(tmp_path, GOOD + "\nno change since 10:20 CT\n")
    assert proc.returncode == 1 and not sent.exists()


def test_send_command_exit_code_is_passed_through(tmp_path):
    proc, _, _ = run(tmp_path, GOOD, sender=[sys.executable, "-c", "raise SystemExit(7)"])
    assert proc.returncode == 7


def test_missing_separator_is_a_usage_error():
    proc = subprocess.run([sys.executable, str(SCRIPTS / "send_checked.py"), "--file", "x"],
                          capture_output=True, timeout=30)
    assert proc.returncode == 2
