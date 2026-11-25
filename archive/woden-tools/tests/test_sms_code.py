"""The SMS code from a file: an unattended login that meets the 2FA page. No browser starts here.

All codes, names and passwords are fake.
"""

import io
import os
import pathlib
import re
import subprocess
import sys

import pytest

from woden_etrade import browser, login, sms_code, token_watch as tw
from woden_etrade.deadline import Deadline
from woden_etrade.login import ACCEPT, LOGIN, TWOFA, UNKNOWN, VERIFIER

from conftest import R, text
from test_login import FakeDriver, last_error, login_run, oauth_routes, use, web  # noqa: F401 (fixtures)

CODE = "482913"
FLOW = (LOGIN, TWOFA, ACCEPT, VERIFIER)
NEW_CALLS = ("type_code", "save_device", "submit_code")
CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


class CodeDriver(FakeDriver):
    """The fake page with a code field. A click on "Send code" makes the human write the file."""

    def __init__(self, path, states=FLOW, code=CODE, *, save_found=True, submit_error=None, **kwargs):
        super().__init__(list(states), **kwargs)
        self.path, self.code, self.typed = path, code, None
        self.save_found, self.submit_error = save_found, submit_error

    def click_send_code(self, before_click=None):
        if self.send_code and before_click is not None:
            before_click()  # like the real driver: only with a button, and before the click
        found = super().click_send_code()
        if found and self.code is not None:
            self.path.write_bytes(self.code.encode())
        return found

    def type_sms_code(self, code):
        self.events.append("type_code")
        self.typed = code
        return True

    def keep_device_saved(self):
        self.events.append("save_device")
        return self.save_found

    def submit_sms_code(self):
        self.events.append("submit_code")
        if self.submit_error:
            raise self.submit_error
        return True


@pytest.fixture
def code_file(tmp_path, monkeypatch):
    path = tmp_path / "sms-code.txt"
    monkeypatch.setenv(sms_code.CODE_FILE_ENV, str(path))
    monkeypatch.setenv(sms_code.SEND_LOG_ENV, str(tmp_path / "sms-sends.json"))  # never the real log
    return path


def new_day():
    """A test that does many runs: forget the sends, or the limit of 2 stops the third run."""
    sms_code.send_log_path().unlink(missing_ok=True)


def test_without_the_variable_or_with_a_window_nothing_changes(login_run, use, tmp_path, monkeypatch):
    monkeypatch.delenv(sms_code.CODE_FILE_ENV, raising=False)
    path = tmp_path / "sms-code.txt"
    path.write_text(CODE)
    driver = CodeDriver(path, (LOGIN, TWOFA))
    use(driver)
    code, _, lines = login_run()
    assert code == 8 and last_error(lines) == {
        "ok": False,
        "error": "login_failed",
        "reason": "2FA needed (SMS code): run `woden-etrade login --headed` one time and type the code in the window",
        "steps": ["browser_started", "opened", "typed", "submitted", "twofa_seen"],
        "modes": ["headless"],
    }
    assert driver.events == ["open", "type", "submit", "logout", "close"] and path.read_text() == CODE
    # headed with the variable: the old headed path; the file is not read and not deleted
    monkeypatch.setenv(sms_code.CODE_FILE_ENV, str(path))
    driver = CodeDriver(path, (LOGIN, TWOFA), code=None)
    use(driver)
    code, _, lines = login_run("--headed", "--force", "--timeout", "3")
    assert code == 8 and lines[0] == login.TWOFA_HINT_SENT and path.read_text() == CODE
    assert not set(NEW_CALLS) & set(driver.events)


@pytest.mark.parametrize("mode", ["headless", "hidden"])
def test_happy_path_in_order(login_run, use, code_file, mode):
    driver = CodeDriver(code_file)
    use(driver)
    code, out, lines = login_run("--mode", mode)
    assert code == 0 and lines == [] and out["method"] == "browser" and out["warnings"] == []
    assert driver.events == [
        "open", "type", "submit", "send_code", "type_code", "save_device", "submit_code",
        "accept", "logout", "close",
    ]
    assert driver.typed == CODE and not code_file.exists() and CODE not in str(out)
    trace = login.Trace()
    login.run_flow(
        CodeDriver(code_file), "u", "n", "p", headed=False, deadline=Deadline(180), trace=trace, code_file=code_file
    )
    assert trace.steps == [
        "opened", "typed", "submitted", "twofa_seen", "send_code_clicked", "sms_code_wait",
        "sms_code_typed", "sms_code_submitted", "accept_clicked",
    ]


def test_a_stale_file_is_deleted_and_never_typed(login_run, use, code_file, fake_clock):
    code_file.write_text("999999")
    driver = CodeDriver(code_file, (LOGIN, TWOFA), code=None)  # nobody replies
    use(driver)
    code, _, lines = login_run()
    assert code == 8 and last_error(lines)["reason"] == login.TWOFA_NO_CODE
    assert driver.typed is None and not code_file.exists()
    assert 180 - login.SMS_CODE_MARGIN_SECONDS <= fake_clock.t < 180  # it waited to the margin


def test_bad_content_fails_at_once_with_no_second_read(login_run, use, code_file):
    for bad in ("12345", "1234567", "12345a", "123 456", "", "١٢٣٤٥٦", CODE + " " * 80 + "x"):
        new_day()
        driver = CodeDriver(code_file, (LOGIN, TWOFA), code=bad)
        use(driver)
        code, _, lines = login_run("--force")
        assert code == 8 and last_error(lines)["reason"] == f"2FA: {sms_code.BAD_CODE}", bad
        assert driver.typed is None and not code_file.exists() and driver.events.count("send_code") == 1


def test_the_file_is_overwritten_and_deleted_when_it_is_read(tmp_path, monkeypatch):
    path = tmp_path / "code.txt"
    assert sms_code.take(path) is None
    path.write_bytes(f" {CODE}\n".encode())
    seen = []
    real = pathlib.Path.unlink

    def spy(self, *args, **kwargs):
        seen.append(self.read_bytes())
        return real(self, *args, **kwargs)

    monkeypatch.setattr(pathlib.Path, "unlink", spy)
    assert sms_code.take(path) == CODE
    assert seen == [b"\0" * 8] and not path.exists()


def test_one_submit_only_and_a_second_2fa_page_fails(login_run, use, code_file):
    for states in ((LOGIN, TWOFA), (LOGIN, TWOFA, UNKNOWN, UNKNOWN, TWOFA)):
        driver = CodeDriver(code_file, states)
        use(driver)
        code, _, lines = login_run("--force")
        assert code == 8 and last_error(lines)["reason"] == login.TWOFA_STILL_SHOWN
        for call in ("send_code", *NEW_CALLS):
            assert driver.events.count(call) == 1, call
    # a code page that stays for a moment after the submit is not a failure
    new_day()
    driver = CodeDriver(code_file, (LOGIN, TWOFA, TWOFA, TWOFA, ACCEPT, VERIFIER))
    use(driver)
    assert login_run("--force")[0] == 0 and driver.events.count("submit_code") == 1


def test_the_real_driver_cannot_click_resend_and_types_real_keys(fake_clock):
    for key in ("send_code", "twofa_submit", "save_device_yes"):
        for kind, value in login.SELECTORS[key]:
            assert "resend" not in value.lower()
            if kind != "css":
                for name in ("Resend", "Resend code", "Resend verification code"):
                    assert not re.search(value, name, re.IGNORECASE), (key, value)
    calls = []

    class Element:
        def __init__(self, checked=False):
            self.checked = checked

        def press(self, key):
            calls.append(key)

        def press_sequentially(self, key, delay=0):
            calls.append(key)

        def is_checked(self):
            return self.checked

        def check(self):
            calls.append("check")

        def click(self):
            calls.append("click")

    driver = browser.PlaywrightDriver.__new__(browser.PlaywrightDriver)
    driver._page = None
    driver._visible = lambda key: Element()
    assert driver.type_sms_code("12") and calls == ["Control+A", "Delete", "1", "2"]  # no click
    calls.clear()
    assert driver.keep_device_saved() and calls == ["check"]
    driver._visible = lambda key: Element(checked=True)
    calls.clear()
    assert driver.keep_device_saved() and calls == []  # already yes: left alone
    assert driver.submit_sms_code() and calls == ["click"]
    driver._visible = lambda key: None
    assert not (driver.type_sms_code("12") or driver.keep_device_saved() or driver.submit_sms_code())


def test_the_code_is_in_no_output_trace_or_note(login_run, use, code_file, caplog):
    error = RuntimeError(f"boom {CODE} at https://x.test/a?code={CODE}")
    driver = CodeDriver(code_file, submit_error=error)
    use(driver)
    code, _, lines = login_run("--debug")
    assert code == 8 and last_error(lines)["reason"].startswith("2FA: browser error (RuntimeError: boom ***")
    (note,) = driver.debug_notes
    assert "screenshot: skipped (2FA code page)" in note and driver.screenshots == [False]
    assert driver.progress == []
    for output in ("\n".join(lines), note, caplog.text):
        assert CODE not in output


def test_every_failure_after_2fa_stops_the_token_watch_retries(login_run, use, code_file, oauth_routes):
    reasons = []

    def fail(driver):
        new_day()
        use(driver)
        code, _, lines = login_run("--force")
        assert code == 8
        reasons.append(last_error(lines)["reason"])

    fail(CodeDriver(code_file, (LOGIN, TWOFA, ACCEPT)))  # no verifier
    fail(CodeDriver(code_file, (LOGIN, TWOFA, UNKNOWN)))  # a page we do not know
    oauth_routes.routes.clear()
    oauth_routes.add(r"/oauth/request_token$", text("request_token.txt"))
    oauth_routes.add(r"/oauth/access_token$", R(401, "", "text/html"))
    fail(CodeDriver(code_file))
    oauth_routes.routes[-1] = (re.compile(r"/oauth/access_token$"), [ValueError("boom")])
    fail(CodeDriver(code_file))
    assert reasons[:3] == [
        "2FA: verifier not found on page",
        "2FA: page after login not recognised (page changed?)",
        "2FA: token exchange failed: E*TRADE rejected the verifier",
    ]
    assert reasons[3].startswith("2FA: ")
    for reason in [*reasons, login.TWOFA_NO_CODE, login.TWOFA_NO_TIME]:
        assert reason.startswith("2FA") and not reason.lower().startswith(tw._RETRYABLE)


def test_no_button_no_time_or_a_stuck_file_sends_no_code(login_run, use, code_file):
    driver = CodeDriver(code_file, (LOGIN, TWOFA), send_code=False)
    use(driver)
    _, _, lines = login_run()
    assert last_error(lines)["reason"] == login.TWOFA_NO_BUTTON
    assert driver.events.count("send_code") == login.MAX_SEND_CODE_POLLS and driver.typed is None
    driver = CodeDriver(code_file, (LOGIN, TWOFA))
    use(driver)
    _, _, lines = login_run("--force", "--timeout", "25")
    assert last_error(lines)["reason"] == login.TWOFA_NO_TIME and "send_code" not in driver.events
    code_file.mkdir()  # the old "file" cannot be deleted
    driver = CodeDriver(code_file, (LOGIN, TWOFA))
    use(driver)
    _, _, lines = login_run("--force")
    assert last_error(lines)["reason"] == login.TWOFA_STALE_FILE and "send_code" not in driver.events


def test_a_missing_save_device_choice_is_a_warning(login_run, use, code_file):
    use(CodeDriver(code_file, save_found=False))
    code, out, _ = login_run()
    assert code == 0 and out["warnings"] == [login.SAVE_DEVICE_NOT_FOUND]


def test_put_reads_stdin_and_writes_an_owner_only_file(tmp_path, monkeypatch, capsys):
    path = tmp_path / "sub" / "code.txt"
    for stdin, expected in ((f"{CODE}\r\n", 0), ("12345\n", 2), ("", 2)):
        monkeypatch.setattr(sys, "stdin", io.StringIO(stdin))
        assert sms_code.main(["put", "--file", str(path)]) == expected
    assert path.read_bytes() == CODE.encode() and list(path.parent.iterdir()) == [path]
    if sys.platform == "win32":
        listing = subprocess.run(
            ["icacls", str(path)], capture_output=True, text=True, creationflags=CREATE_NO_WINDOW
        ).stdout
        entries = [line for line in listing.splitlines() if ":(" in line]
        assert len(entries) == 1 and "(F)" in entries[0] and "(I)" not in entries[0], listing
    else:
        assert path.stat().st_mode & 0o777 == 0o600
    assert sms_code.main(["put", "--file", str(path), "654321"]) == 2  # never from argv, never echoed
    output = capsys.readouterr()
    assert "654321" not in output.out + output.err and CODE not in output.out + output.err


def test_the_alert_text_override(monkeypatch):
    def fix_text(value):
        env = {k: v for k, v in os.environ.items() if k != tw.SMS_FIX_ENV}
        if value:
            env[tw.SMS_FIX_ENV] = value
        return subprocess.run(
            [sys.executable, "-c", "from woden_etrade import token_watch as t; print(t.SMS_FIX)"],
            env=env, capture_output=True, text=True, check=True, creationflags=CREATE_NO_WINDOW,
        ).stdout.strip()

    assert fix_text(None).startswith("run `powershell -File ") and fix_text(None).endswith("type the SMS code")
    assert fix_text("reply to Woden with the SMS code") == "reply to Woden with the SMS code"
