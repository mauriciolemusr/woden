"""No second SMS across runs: the send log, the late start, the code file at the end of a run and the
token-watch retry rule. No browser starts here. All codes, names and passwords are fake.
"""

import json
from datetime import timedelta

import pytest

from woden_etrade import browser, clock, login, sms_code, token_watch as tw
from woden_etrade.login import ACCEPT, LOGIN, TWOFA, VERIFIER

from test_login import last_error, login_run, oauth_routes, use, web  # noqa: F401 (fixtures)
from test_sms_code import CODE, CodeDriver, code_file  # noqa: F401 (fixture)
from test_v2_l1_token_watch import T0, Fake


def entries() -> list[str]:
    return json.loads(sms_code.send_log_path().read_text(encoding="utf-8"))["sends"]


def write_log(*ago: timedelta) -> str:
    text = json.dumps({"sends": [(clock.now() - gap).isoformat() for gap in ago]})
    sms_code.send_log_path().write_text(text, encoding="utf-8")
    return text


def attempt(login_run, use, driver, *argv):
    use(driver)
    code, _, lines = login_run("--force", *argv)
    return code, None if code == 0 else last_error(lines)["reason"]


def test_the_third_send_in_24_hours_is_refused_and_nothing_is_clicked(login_run, use, code_file):
    for _ in range(2):
        assert attempt(login_run, use, CodeDriver(code_file)) == (0, None)
    before = entries()
    driver = CodeDriver(code_file)
    code, reason = attempt(login_run, use, driver)
    free = (clock.now() + timedelta(hours=24)).astimezone()
    assert code == 8 and reason.startswith("2FA: SMS limit reached (2 in 24 h); next allowed at ")
    assert reason.split("next allowed at ")[1].startswith(free.strftime("%Y-%m-%d %H:"))
    assert not {"send_code", "type_code", "submit_code"} & set(driver.events)
    assert entries() == before and len(before) == 2 and not reason.lower().startswith(tw._RETRYABLE)


def test_the_send_is_on_disk_before_the_click_and_stays_when_the_click_raises(login_run, use, code_file):
    # the real driver: find, then the hook, then the click. No button: no hook. A refusal: no click.
    calls = []
    driver = browser.PlaywrightDriver.__new__(browser.PlaywrightDriver)
    driver._page = None
    button = type("Button", (), {"click": lambda self: calls.append("click")})()
    driver._visible = lambda key: button
    assert driver.click_send_code(before_click=lambda: calls.append("log")) and calls == ["log", "click"]

    def refuse():
        raise login.LoginFailed("2FA: no")

    calls.clear()
    with pytest.raises(login.LoginFailed):
        driver.click_send_code(before_click=refuse)
    driver._visible = lambda key: None
    assert not driver.click_send_code(before_click=lambda: calls.append("log")) and calls == []

    class Broken(CodeDriver):
        def click_send_code(self, before_click=None):
            before_click()
            self.on_disk = entries()  # what a kill at this moment would leave
            raise RuntimeError("the browser went away")

    broken = Broken(code_file)
    code, reason = attempt(login_run, use, broken)
    assert code == 8 and reason.startswith("2FA: browser error")
    assert broken.on_disk == entries() and len(broken.on_disk) == 1


def test_a_damaged_or_unreadable_log_fails_closed(login_run, use, code_file):
    path = sms_code.send_log_path()
    bad = (b"", b"{", b"[]", b"{}", b'{"sends": 1}', b'{"sends": [5]}', b'{"sends": ["soon"]}',
           b'{"sends": ["2026-10-12T14:00:00"]}', b'{"sends": ["9999-12-31T23:00:00+00:00"]}', b"\xff",
           b" " * (sms_code.MAX_LOG_BYTES + 1))
    for data in bad:
        path.write_bytes(data)
        driver = CodeDriver(code_file)
        code, reason = attempt(login_run, use, driver)
        assert (code, reason) == (8, "2FA: the SMS send log sms-sends.json is damaged; no code sent"), data[:40]
        assert "send_code" not in driver.events and path.read_bytes() == data
    path.unlink()
    path.mkdir()  # cannot be read
    driver = CodeDriver(code_file)
    code, reason = attempt(login_run, use, driver)
    assert code == 8 and reason.startswith("2FA: the SMS send log sms-sends.json cannot be read")
    assert "send_code" not in driver.events


def test_sends_older_than_24_hours_do_not_count(login_run, use, code_file):
    write_log(timedelta(hours=30), timedelta(hours=24), timedelta(hours=1))
    assert attempt(login_run, use, CodeDriver(code_file)) == (0, None)
    assert len(entries()) == 2  # the old ones are dropped
    write_log(timedelta(hours=23, minutes=59), timedelta(hours=1))
    code, reason = attempt(login_run, use, CodeDriver(code_file))
    assert code == 8 and "SMS limit reached" in reason
    write_log(-timedelta(hours=3), -timedelta(hours=2))  # the PC clock went back: they still count
    assert "SMS limit reached" in attempt(login_run, use, CodeDriver(code_file))[1]


def test_a_second_login_cannot_pass_while_the_log_is_locked(login_run, use, code_file):
    path = sms_code.send_log_path()
    with sms_code._locked(path.with_name(f"{path.name}.lock")):
        driver = CodeDriver(code_file)
        code, reason = attempt(login_run, use, driver)
    assert code == 8 and reason.startswith("2FA: cannot write the SMS send log sms-sends.json")
    assert "send_code" not in driver.events and not path.exists()
    assert attempt(login_run, use, CodeDriver(code_file)) == (0, None)  # the lock is free again


def test_a_run_that_starts_too_late_sends_and_logs_nothing(login_run, use, code_file):
    driver = CodeDriver(code_file)
    code, reason = attempt(login_run, use, driver, "--timeout", "89")
    assert (code, reason) == (8, login.TWOFA_NO_TIME) and reason.startswith("2FA: the run started too late")
    assert "send_code" not in driver.events and not sms_code.send_log_path().exists()
    assert attempt(login_run, use, CodeDriver(code_file), "--timeout", "100") == (0, None)


def test_the_code_file_is_gone_after_a_failed_run_and_a_late_code(login_run, use, code_file, monkeypatch):
    at_exit = []
    monkeypatch.setattr(login.atexit, "register", lambda function, *args: at_exit.append((function, args)))

    class Late(CodeDriver):
        def log_out(self):  # the reply arrives after the wait ended
            super().log_out()
            self.path.write_bytes(CODE.encode())

    code, reason = attempt(login_run, use, Late(code_file, (LOGIN, TWOFA), code=None))
    assert (code, reason) == (8, login.TWOFA_NO_CODE) and not code_file.exists()
    code_file.write_bytes(CODE.encode())  # even later: the try at process exit
    ((function, args),) = at_exit
    function(*args)
    assert not code_file.exists()
    # a failure that has nothing to do with the code, and a run with no 2FA page at all
    for states, expected in (((LOGIN, ACCEPT, VERIFIER), 0), ((LOGIN, LOGIN), 8)):
        assert attempt(login_run, use, Late(code_file, states))[0] == expected
        assert not code_file.exists()


def test_token_watch_stops_after_a_failed_run_that_logged_a_send(code_file):
    class Sending(Fake):
        def do_login(self):
            sms_code.record_send(sms_code.send_log_path())
            return super().do_login()

    # a timeout, the watchdog, a kill, and "OK" with no token
    for result in ((124, "login timed out"), (8, "timeout after 240 s"), (-9, ""), (0, "")):
        sms_code.send_log_path().unlink(missing_ok=True)
        state, probe = {}, Sending(state=("DEAD", None), login=result)
        out = tw.run(T0, state, probe, claude=False)
        assert out["etrade"] == "DOWN" and out["lines"][0].startswith("E*TRADE API LOGIN FAILING (our automatic login, not an E*TRADE outage): login needs an SMS code"), result
        for minutes in (5, 45, 700):
            tw.run(T0 + timedelta(minutes=minutes), state, probe, claude=False)
        assert probe.logins == 1, result
    # a timeout with no send is tried again, as before, also with an old send in the log
    state, probe = {}, Fake(state=("DEAD", None), login=(124, "login timed out"))
    tw.run(T0, state, probe, claude=False)
    tw.run(T0 + timedelta(minutes=5), state, probe, claude=False)
    assert probe.logins == 2 and "sms_needed" not in state["etrade"]


def test_without_the_variable_or_with_a_window_no_send_log_is_touched(login_run, use, tmp_path, monkeypatch):
    def forbidden(*_args):
        raise AssertionError("the send log was touched")

    monkeypatch.delenv(sms_code.CODE_FILE_ENV, raising=False)
    monkeypatch.setenv(sms_code.SEND_LOG_ENV, str(tmp_path / "log" / "sms-sends.json"))
    monkeypatch.setattr(sms_code, "read_sends", forbidden)
    monkeypatch.setattr(sms_code, "record_send", forbidden)
    path = tmp_path / "sms-code.txt"
    code, reason = attempt(login_run, use, CodeDriver(path, (LOGIN, TWOFA)))
    assert (code, reason) == (8, login.TWOFA_HEADLESS)
    state, probe = {}, Fake(state=("DEAD", None), login=(124, "login timed out"))
    tw.run(T0, state, probe, claude=False)
    assert probe.logins == 1 and "sms_needed" not in state["etrade"]
    monkeypatch.setenv(sms_code.CODE_FILE_ENV, str(path))  # headed: the variable changes nothing
    driver = CodeDriver(path, (LOGIN, TWOFA, ACCEPT, VERIFIER), code=None)
    assert attempt(login_run, use, driver, "--headed")[0] == 0 and driver.events.count("send_code") == 1
    assert not (tmp_path / "log").exists()
