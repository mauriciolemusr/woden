"""The login command: renew first, browser flow, failure contract. No browser starts here.

A fake page driver stands in for Playwright. All names and passwords are fake.
"""

import json
import pathlib
import re
from types import SimpleNamespace

import keyring
import pytest

from woden_etrade import browser, cli, clock, login
from woden_etrade.deadline import Watchdog
from woden_etrade.errors import LoginFailed
from woden_etrade.login import ACCEPT, AUTH_REFUSED, BAD_LOGIN, LOGIN, TWOFA, UNKNOWN, VERIFIER

from conftest import ALL_FAKE_SECRETS, FAKE_CONSUMER_KEY, R, put_token, stored_token_json, text

FAKE_USER = "webuser_FAKE_01"
FAKE_PASSWORD = "webpass_FAKE_01"
FAKE_VERIFIER = "zQ7k2"
WEB_SECRETS = (FAKE_USER, FAKE_PASSWORD, FAKE_VERIFIER, "REQTOK_FAKE_0001", "REQSEC_FAKE_0001")
HAPPY = [LOGIN, ACCEPT, VERIFIER]
MATCHED = {"password": ("css", "input[name='PASSWORD']"), "login_error": ("text", login.ERROR_TEXT)}

SRC = pathlib.Path(login.__file__).parent


class FakeDriver:
    """Scripted page. `states` are returned one per `state()` call; the last one repeats."""

    def __init__(
        self,
        states=HAPPY,
        *,
        verifier=FAKE_VERIFIER,
        accept=True,
        logout_error=None,
        state_error=None,
        type_error=None,
        verifiers=None,
        gate_verifier=False,
        closed_after=None,
        busy=(False,),
        window=True,
        send_code=True,
        code_field=False,
        open_error=None,
        key_service=None,
    ):
        self.states = list(states)
        self.verifiers = list(verifiers) if verifiers is not None else None
        self.gate_verifier = gate_verifier  # like the real driver: no VERIFIER before accept_clicked
        self.closed_after = closed_after  # assist: the window is gone after this many looks
        self.looks = 0
        self.busy_script = list(busy)  # one value per `busy()` call; the last repeats
        self.window = window
        self.window_calls = 0
        self.send_code = send_code  # the "Send code" button shows
        self.code_field = code_field  # the SMS code field shows
        self.progress: list[tuple] = []  # (accept_clicked, seconds) per save_progress call
        self.count_calls = 0
        self.verifier, self.accept = verifier, accept
        self.logout_error, self.state_error = logout_error, state_error
        self.type_error = type_error
        self.open_error = open_error  # the first navigation raises this
        self.key_service = key_service  # the status of E*TRADE's API key service, or an error to raise
        self.events: list[str] = []
        self.signed_in: tuple[str, str] | None = None
        self.opened_url: str | None = None
        self.debug_folders: list = []
        self.accept_clicked = False  # set by the flow
        self.screenshots: list[bool] = []  # one entry per save_debug call
        self.debug_notes: list[str] = []

    @property
    def closed(self):
        return "close" in self.events

    def open(self, url):
        self.events.append("open")
        self.opened_url = url
        if self.open_error:
            raise self.open_error

    def state(self):
        if self.state_error:
            raise self.state_error
        state = self.states.pop(0) if len(self.states) > 1 else self.states[0]
        if state == VERIFIER and self.gate_verifier and not self.accept_clicked:
            return UNKNOWN
        return state

    # assist mode: the human types, so the flow only looks
    def window_closed(self):
        self.looks += 1
        return self.closed_after is not None and self.looks > self.closed_after

    def where(self):
        return "us.etrade.com/e/t/etws/authorize"

    def count_matches(self):
        self.count_calls += 1  # 1st call (login): one match each; later calls: none
        one = 1 if self.count_calls == 1 else 0
        return {key: [one] * len(login.SELECTORS[key]) for key in login.COUNT_KEYS}

    def window_visible(self):
        self.window_calls += 1
        return self.window

    def click_send_code(self):
        self.events.append("send_code")
        return self.send_code

    def code_field_visible(self):
        return self.code_field

    def busy(self):
        return self.busy_script.pop(0) if len(self.busy_script) > 1 else self.busy_script[0]

    def save_progress(self, folder, seconds):
        self.progress.append((folder, seconds, self.accept_clicked))

    def type_credentials(self, username, password):
        self.events.append("type")
        if self.type_error:
            raise self.type_error
        self.signed_in = (username, password)

    def submit(self):
        self.events.append("submit")

    def click_accept(self):
        self.events.append("accept")
        return self.accept

    def key_service_status(self):
        self.events.append("key_service")
        if isinstance(self.key_service, Exception):
            raise self.key_service
        return self.key_service

    def read_verifier(self):
        if self.verifiers is not None:
            return self.verifiers.pop(0) if len(self.verifiers) > 1 else self.verifiers[0]
        return self.verifier

    def log_out(self):
        self.events.append("logout")
        if self.logout_error:
            raise self.logout_error

    def save_debug(self, folder, trace):
        self.debug_folders.append(folder)
        shot = login.screenshot_status(trace, self.accept_clicked)
        self.screenshots.append(shot == "saved")
        title = f"Log on to E*TRADE {FAKE_USER}"  # a page title can hold a user name
        self.debug_notes.append(login.debug_note("us.etrade.com", title, trace, MATCHED, shot))

    def close(self):
        self.events.append("close")


@pytest.fixture
def web(monkeypatch):
    """The web credential in the (fake) keyring."""
    credential = SimpleNamespace(username=FAKE_USER, password=FAKE_PASSWORD)
    monkeypatch.setattr(keyring, "get_credential", lambda service, user: credential)
    return credential


@pytest.fixture
def oauth_routes(etrade):
    etrade.add(r"/oauth/request_token$", text("request_token.txt"))
    etrade.add(r"/oauth/access_token$", text("access_token.txt"))
    return etrade


@pytest.fixture
def use(monkeypatch):
    """Install a fake driver. Returns the list of factory calls."""
    calls: list[tuple] = []

    def install(driver):
        def factory(browser_name, mode, profile, timeout):
            calls.append((browser_name, mode, profile, timeout))
            if isinstance(driver, Exception):
                raise driver
            return driver.pop(0) if isinstance(driver, list) else driver  # a list: one per start

        monkeypatch.setattr(browser, "make_driver", factory)

    install.calls = calls
    return install


@pytest.fixture
def login_run(capsys, web, oauth_routes, use):
    """Run `login`. Checks that no secret, verifier or authorize URL reaches the output."""

    def runner(*argv):
        code = cli.main(["login", *argv])
        captured = capsys.readouterr()
        both = captured.out + captured.err
        for secret in ALL_FAKE_SECRETS + WEB_SECRETS:
            assert secret not in both
        assert "authorize" not in both and FAKE_CONSUMER_KEY not in both
        out = json.loads(captured.out) if captured.out.strip() else None
        lines = [line for line in captured.err.splitlines() if line.strip()]
        return code, out, lines

    return runner


def last_error(lines):
    return json.loads(lines[-1])


# ---- renew first ----------------------------------------------------------


def test_renew_first_skips_the_browser(login_run, oauth_routes, store, use):
    put_token(store)
    oauth_routes.add(r"/oauth/renew_access_token$", text("renewed.txt"))
    driver = FakeDriver()
    use(driver)
    code, out, _ = login_run()
    assert code == 0 and out["command"] == "login" and out["method"] == "renew"
    assert out["expiresAt"] == "2026-10-13T00:00:00-04:00" and out["warnings"] == []
    assert driver.events == [] and use.calls == []
    assert oauth_routes.count(r"request_token") == 0


def test_force_skips_renew_and_a_refused_renew_falls_through(login_run, oauth_routes, store, use):
    put_token(store)
    use(FakeDriver())
    code, out, _ = login_run("--force")
    assert code == 0 and out["method"] == "browser"
    assert oauth_routes.count(r"renew_access_token") == 0
    assert "ACCTOK_FAKE_0002" in stored_token_json(store)
    # no --force, but E*TRADE refuses the renew (401): the browser runs
    put_token(store)
    oauth_routes.add(r"/oauth/renew_access_token$", R(401, "", "text/html"))
    use(FakeDriver())
    code, out, _ = login_run()
    assert code == 0 and out["method"] == "browser"
    assert oauth_routes.count(r"renew_access_token") == 1


def test_missing_web_credential_is_exit_9(login_run, monkeypatch, use, oauth_routes):
    monkeypatch.setattr(keyring, "get_credential", lambda service, user: None)
    use(FakeDriver())
    code, out, lines = login_run()
    assert (code, out) == (9, None)
    assert last_error(lines) == {
        "ok": False,
        "error": "config",
        "reason": "web credential woden-etrade-web not found",
    }
    assert use.calls == [] and oauth_routes.calls == []  # no browser, no E*TRADE call


# ---- happy path -----------------------------------------------------------


def test_happy_path_stores_token_logs_out_and_closes(login_run, oauth_routes, store, use):
    driver = FakeDriver()
    use(driver)
    code, out, lines = login_run()
    assert code == 0 and lines == []
    assert out["ok"] is True and out["method"] == "browser" and out["warnings"] == []
    assert out["expiresAt"] == "2026-10-13T00:00:00-04:00"
    assert driver.signed_in == (FAKE_USER, FAKE_PASSWORD)
    assert driver.events == ["open", "type", "submit", "accept", "logout", "close"]  # logout before close
    assert driver.opened_url.startswith("https://us.etrade.com/e/t/etws/authorize?")
    verifier_call = oauth_routes.calls[-1]
    assert f'oauth_verifier="{FAKE_VERIFIER}"' in verifier_call["headers"]["Authorization"]
    assert "ACCTOK_FAKE_0002" in stored_token_json(store)
    browser_name, mode, profile, timeout = use.calls[0]
    assert (browser_name, mode) == ("msedge", "headless") and 179 < timeout <= 180
    assert out["mode"] == "headless" and out["data"]["mode"] == "headless"
    assert profile.parts[-2:] == ("var", "browser-profile")


# ---- second factor --------------------------------------------------------


def test_2fa_in_headless_is_exit_8(login_run, use):
    driver = FakeDriver([LOGIN, TWOFA])
    use(driver)
    code, out, lines = login_run()
    assert (code, out) == (8, None)
    assert last_error(lines) == {
        "ok": False,
        "error": "login_failed",
        "reason": "2FA needed (SMS code): run `woden-etrade login --headed` one time and type the code in the window",
        "steps": ["browser_started", "opened", "typed", "submitted", "twofa_seen"],
        "modes": ["headless"],
    }
    assert driver.events[-2:] == ["logout", "close"]
    assert "send_code" not in driver.events  # no SMS when nobody can type it


def test_2fa_in_headed_waits_then_continues(login_run, use, fake_clock):
    driver = FakeDriver([LOGIN, TWOFA, TWOFA, TWOFA, ACCEPT, VERIFIER])
    use(driver)
    code, out, lines = login_run("--headed")
    assert code == 0 and out["method"] == "browser"
    assert use.calls[0][1] == "headed" and 299 < use.calls[0][3] <= 300  # headed deadline: 300 s
    assert lines == [login.TWOFA_HINT_SENT]  # one short line, once
    assert lines[0] == (
        "2FA: E*TRADE sent an SMS code to your phone. Type the 6-digit code in the browser window, "
        "keep 'Yes, save this device', then click Submit."
    )
    assert driver.events.count("send_code") == 1  # one click in the run, never Resend
    assert "accept" in driver.events and driver.events[-2:] == ["logout", "close"]
    assert sum(fake_clock.sleeps) >= 3 * login.POLL_SECONDS


def test_2fa_headed_without_send_button_hints_the_manual_text_and_times_out(login_run, use):
    driver = FakeDriver([LOGIN, TWOFA], send_code=False)
    use(driver)
    code, _, lines = login_run("--headed", "--timeout", "3")
    assert code == 8
    assert lines[0] == (
        "2FA: in the browser window click 'Send code', type the 6-digit SMS code, "
        "keep 'Yes, save this device', then click Submit."
    )
    error = last_error(lines)
    assert error["reason"] == "2FA: SMS code not entered in the browser window before the timeout of 3 s"
    assert "send_code_clicked" not in error["steps"] and "twofa_seen" in error["steps"]
    assert 1 <= driver.events.count("send_code") <= login.MAX_SEND_CODE_POLLS  # tries, finds none
    assert "type" in driver.events and driver.events.count("submit") == 1  # never a second submit
    assert driver.events[-2:] == ["logout", "close"]


def test_2fa_assist_never_clicks_send_code(assist_run, use):
    driver = FakeDriver([LOGIN, TWOFA, TWOFA, TWOFA, ACCEPT, VERIFIER])
    use(driver)
    code, out, lines = assist_run()
    assert code == 0 and out["method"] == "assist" and lines == [login.ASSIST_HINT]
    assert "send_code" not in driver.events
    assert "type" not in driver.events and "submit" not in driver.events


def test_no_screenshot_once_the_sms_code_page_shows(login_run, use):
    # "Send code" is clicked at once: the progress shots stop and the final shot is skipped
    driver = FakeDriver([LOGIN, TWOFA])
    use(driver)
    code, _, _ = login_run("--headed", "--debug", "--timeout", "25")
    assert code == 8 and driver.progress == []
    (note,) = driver.debug_notes
    assert "send_code_clicked" in note and "screenshot: skipped (2FA code page)" in note
    assert driver.screenshots == [False]
    # a code field that shows with no click (the human clicked): the same
    driver = FakeDriver([LOGIN, TWOFA], send_code=False, code_field=True)
    use(driver)
    login_run("--headed", "--debug", "--force", "--timeout", "25")
    assert driver.progress == [] and driver.screenshots == [False]
    assert "screenshot: skipped (2FA code page)" in driver.debug_notes[0]
    # page A only (no click, no field): the shots go on and the final one is saved
    driver = FakeDriver([LOGIN, TWOFA], send_code=False)
    use(driver)
    login_run("--headed", "--debug", "--force", "--timeout", "25")
    assert len(driver.progress) == 2 and driver.screenshots == [True]
    assert "screenshot: saved" in driver.debug_notes[0]


# ---- failure reasons ------------------------------------------------------


def test_bad_credentials_is_exit_8(login_run, use):
    use(FakeDriver([LOGIN, BAD_LOGIN]))
    code, _, lines = login_run()
    assert code == 8
    assert last_error(lines)["reason"] == "E*TRADE rejected the username or password"
    # the form comes back after submit and stays: the slow reason
    use(FakeDriver([LOGIN]))
    code, _, lines = login_run()
    assert code == 8
    assert last_error(lines)["reason"] == login.FORM_STILL_SHOWN
    assert login.FORM_STILL_SHOWN == "login form still shown 15 s after submit (rejected or page changed)"


def test_accept_not_found_is_exit_8(login_run, use):
    use(FakeDriver([LOGIN, ACCEPT], accept=False))
    code, _, lines = login_run()
    assert code == 8 and last_error(lines)["reason"] == "Accept button not found"


def test_authorize_refusal_page_has_its_own_reason(login_run, use):
    # 11/27-11/28: good log on, then E*TRADE's "logon delay or other issue" page on the authorize URL
    driver = FakeDriver([LOGIN, AUTH_REFUSED], accept=False)
    use(driver)
    code, _, lines = login_run()
    error = last_error(lines)
    assert code == 8 and error["reason"] == login.AUTH_REFUSED_REASON
    assert "auth_refused_seen" in error["steps"] and "Accept" not in error["reason"]
    assert driver.events.count("submit") == 1  # never a second log on in the same run
    # a short blip of the page that then goes away is not a refusal
    use(FakeDriver([LOGIN, AUTH_REFUSED, ACCEPT, VERIFIER]))
    code, _, _ = login_run()
    assert code == 0


def test_refusal_names_a_failing_key_service_at_etrade(login_run, use):
    # 11/30 live: the approval page refused every key (also a made-up one) while every call of
    # E*TRADE's own API key service gave HTTP 502. The reason says which side fails.
    from woden_etrade import token_watch

    driver = FakeDriver([LOGIN, AUTH_REFUSED], accept=False, key_service=502)
    use(driver)
    code, _, lines = login_run()
    error = last_error(lines)
    assert code == 8 and error["reason"] == login.auth_refused_reason(502)
    assert login.KEY_SERVICE_DOWN_MARK in error["reason"] and "HTTP 502" in error["reason"]
    assert "the web log on works" in error["reason"] and "only E*TRADE can fix it" in error["reason"]
    assert error["steps"][-2:] == ["auth_refused_seen", "key_service_502"]
    assert driver.events.count("key_service") == 1 and driver.events.count("submit") == 1
    assert driver.events.index("key_service") > driver.events.index("submit")  # only after the refusal
    # the service answers: not its outage, so the reason points at the key, agreement or attestation
    use(FakeDriver([LOGIN, AUTH_REFUSED], accept=False, key_service=200))
    error = last_error(login_run()[2])
    assert login.KEY_SERVICE_UP_MARK in error["reason"] and login.KEY_SERVICE_DOWN_MARK not in error["reason"]
    assert "attestation" in error["reason"] and error["steps"][-1] == "key_service_200"
    # no proof either way (no status, a status that proves nothing, or a failed read): the plain reason
    for unknown in (None, 401, 404, RuntimeError("https://us.etrade.com/x?stk1=SECRET"), True):
        use(FakeDriver([LOGIN, AUTH_REFUSED], accept=False, key_service=unknown))
        code, _, lines = login_run()
        error = last_error(lines)
        assert code == 8 and error["reason"] == login.AUTH_REFUSED_REASON, unknown
        assert "SECRET" not in json.dumps(error)
    assert last_error(lines)["steps"][-1] == "key_service_unknown"
    # every refusal reason starts the same: token_watch keeps its 3 hour gap for all of them
    for status in (None, 200, 401, 500, 502, 503):
        assert login.auth_refused_reason(status).lower().startswith(token_watch.REFUSED_MARK), status
    assert token_watch.KEY_SERVICE_DOWN_MARK == login.KEY_SERVICE_DOWN_MARK.lower()
    # a run that logs in never asks the key service
    happy = FakeDriver()
    use(happy)
    assert login_run()[0] == 0 and "key_service" not in happy.events


def test_driver_reads_the_key_service_with_the_validator_of_the_session():
    calls = []

    def make(userinfo_status, userinfo_json, service_status):
        def get(url, **options):
            calls.append((url, options))
            if url == browser.USERINFO_URL:
                return SimpleNamespace(status=userinfo_status, json=lambda: userinfo_json)
            return SimpleNamespace(status=service_status)

        driver = browser.PlaywrightDriver.__new__(browser.PlaywrightDriver)
        driver._context = SimpleNamespace(request=SimpleNamespace(get=get))
        return driver

    good = {"data": {"uaa_validator_token": "VALIDATOR_FAKE_01"}, "success": True}
    assert make(200, good, 502).key_service_status() == 502
    (first, first_options), (second, second_options) = calls
    assert first == browser.USERINFO_URL and second == browser.KEY_SERVICE_URL
    assert second_options["headers"]["stk1"] == "VALIDATOR_FAKE_01"
    assert first_options["max_redirects"] == 0 and second_options["max_redirects"] == 0  # reads; no page moves
    assert make(200, good, 200).key_service_status() == 200
    # no web session or no validator value: a status would prove nothing, so no second call
    calls.clear()
    assert make(401, {}, 502).key_service_status() is None
    assert make(200, {"data": {}}, 502).key_service_status() is None
    assert make(200, {"data": None}, 502).key_service_status() is None
    assert [url for url, _ in calls] == [browser.USERINFO_URL] * 3


def test_refusal_text_matches_the_live_page():
    live = "Due to a logon delay or other issue, your authentication could not be completed at this time. Please try again."
    assert re.search(login.AUTH_REFUSED_TEXT, live, re.IGNORECASE)
    assert not re.search(login.AUTH_REFUSED_TEXT, "Log on | User ID | Password", re.IGNORECASE)


def test_unknown_page_names_the_step_that_failed(login_run, use):
    use(FakeDriver([UNKNOWN]))
    _, _, lines = login_run()
    assert last_error(lines)["reason"] == "login form not found (page changed?)"
    use(FakeDriver([LOGIN, UNKNOWN]))
    _, _, lines = login_run()
    assert last_error(lines)["reason"] == "page after login not recognised (page changed?)"
    use(FakeDriver([LOGIN, ACCEPT, UNKNOWN]))
    _, _, lines = login_run()
    assert last_error(lines)["reason"] == "verifier not found on page"


def test_verifier_format_is_checked(login_run, use, store):
    for bad in ("", "abc", "ab-12", "abcdefghi", "ab 12", None):
        use(FakeDriver(verifier=bad))
        code, _, lines = login_run()
        assert code == 8, bad
        assert last_error(lines)["reason"] == "verifier not found on page"
    assert stored_token_json(store) is None  # nothing was exchanged
    assert login.valid_verifier(" ab12C \n") == "ab12C"
    assert login.valid_verifier("abcd") == "abcd" and login.valid_verifier("abcd1234") == "abcd1234"


def test_accept_race_recovers_when_the_page_is_still_loading(login_run, use):
    # the authorize path shows (ACCEPT) before the Accept button exists; the form comes first
    driver = FakeDriver([ACCEPT, ACCEPT, LOGIN, ACCEPT, VERIFIER])
    clicks = iter([False, False, True])
    driver.click_accept = lambda: (driver.events.append("accept"), next(clicks))[1]
    use(driver)
    code, out, lines = login_run()
    assert code == 0 and out["method"] == "browser" and lines == []
    assert driver.events[:6] == ["open", "accept", "accept", "type", "submit", "accept"]


def test_verifier_before_accept_is_not_used(login_run, use, store):
    driver = FakeDriver([LOGIN, VERIFIER])  # a look-alike (a filled text field) on an earlier page
    use(driver)
    code, _, lines = login_run()
    assert code == 8 and last_error(lines)["reason"] == "page after login not recognised (page changed?)"
    assert "accept" not in driver.events and stored_token_json(store) is None
    assert driver.events[-2:] == ["logout", "close"]


# ---- login error timing, steps, debug --------------------------------------


def test_error_before_submit_does_not_fail_and_a_blip_after_submit_is_not_an_error(login_run, use):
    # the error element is on the fresh page (BAD_LOGIN before the submit): type and submit anyway
    driver = FakeDriver([BAD_LOGIN, BAD_LOGIN, LOGIN, BAD_LOGIN, ACCEPT, VERIFIER])
    use(driver)
    code, out, _ = login_run()
    assert code == 0 and out["method"] == "browser"
    # BAD_LOGIN after the submit needs 2 polls in a row: these were never in a row
    assert driver.events[:3] == ["open", "type", "submit"]
    use(FakeDriver([LOGIN, BAD_LOGIN, BAD_LOGIN, ACCEPT, VERIFIER]))
    code, _, lines = login_run("--force")  # a token is stored now: skip the renew
    assert code == 8
    assert last_error(lines)["reason"] == "E*TRADE rejected the username or password"


def test_error_text_before_submit_cannot_trigger_the_fast_rejection(login_run, use):
    # static text matches the error regex on the fresh page and stays while the page works
    driver = FakeDriver([BAD_LOGIN])
    use(driver)
    code, _, lines = login_run()
    assert code == 8 and last_error(lines)["reason"] == login.FORM_STILL_SHOWN
    assert last_error(lines)["steps"] == ["browser_started", "opened", "error_text_before_submit", "typed", "submitted"]
    assert driver.events.count("type") == 1
    # the page moves on after 2 s: no failure
    use(FakeDriver([BAD_LOGIN] * 5 + [ACCEPT, VERIFIER]))
    code, out, _ = login_run("--force")
    assert code == 0 and out["method"] == "browser"


def test_credential_is_typed_and_submitted_at_most_once(login_run, use):
    for states in ([LOGIN], [BAD_LOGIN], [LOGIN, BAD_LOGIN, LOGIN, BAD_LOGIN, LOGIN]):
        driver = FakeDriver(states)
        use(driver)
        code, _, _ = login_run()
        assert code == 8, states
        assert driver.events.count("type") == 1 and driver.events.count("submit") == 1, states


def test_failure_before_the_submit_never_says_rejected(login_run, use):
    use(FakeDriver([UNKNOWN]))
    _, _, lines = login_run()
    assert last_error(lines)["reason"] == "login form not found (page changed?)"
    assert last_error(lines)["steps"] == ["browser_started", "opened"]
    # an error text on a page with no fields to type into
    missing = LoginFailed("login form not found (page changed?)")
    driver = FakeDriver([BAD_LOGIN], type_error=missing)
    use(driver)
    _, _, lines = login_run()
    assert last_error(lines)["reason"] == "login form not found (page changed?)"
    assert last_error(lines)["steps"] == ["browser_started", "opened", "error_text_before_submit"]
    assert "submit" not in driver.events


def test_verifier_and_screenshot_wait_for_the_accept_click(tmp_path):
    shots = []
    page = SimpleNamespace(
        url="https://us.etrade.com/login", title=lambda: "Log on", screenshot=lambda path: shots.append(path)
    )
    driver = browser.PlaywrightDriver.__new__(browser.PlaywrightDriver)
    driver._page, driver.accept_clicked, driver.matched = page, False, {}
    seen = {"password": True, "login_error": True}
    driver._visible = lambda key: object() if seen.get(key) else None
    driver._find_verifier = lambda: "ab12C"  # a look-alike: a filled text field
    assert driver.state() == BAD_LOGIN  # the form wins over a verifier look-alike
    seen.clear()
    assert driver.state() == UNKNOWN  # before Accept, never VERIFIER
    trace = login.Trace()
    trace.step("opened")
    driver.save_debug(tmp_path, trace)
    assert len(shots) == 1 and "screenshot: saved" in next(tmp_path.glob("*.txt")).read_text()
    driver.accept_clicked = True
    assert driver.state() == VERIFIER
    for old in tmp_path.glob("*"):
        old.unlink()
    shots.clear()
    driver.save_debug(tmp_path, trace)
    assert shots == [] and "skipped (after Accept)" in next(tmp_path.glob("*.txt")).read_text()
    # the SMS code page: no screenshot, whatever else is true
    for old in tmp_path.glob("*"):
        old.unlink()
    driver.accept_clicked, trace.code_page = False, True
    driver.save_debug(tmp_path, trace)
    assert shots == [] and "screenshot: skipped (2FA code page)" in next(tmp_path.glob("*.txt")).read_text()


def test_steps_and_debug_note_hold_facts_and_no_secret(login_run, use):
    driver = FakeDriver([LOGIN, BAD_LOGIN])
    use(driver)
    _, _, lines = login_run("--debug")
    assert last_error(lines)["steps"] == ["browser_started", "opened", "typed", "submitted"]
    (note,) = driver.debug_notes
    assert "host: us.etrade.com" in note and "title: Log on to E*TRADE" in note
    assert "states: login, bad_login" in note and "steps: browser_started, opened, typed, submitted" in note
    assert "mode: headless" in note
    assert "matched password: css input[name='PASSWORD']" in note
    for secret in WEB_SECRETS:
        assert secret not in note
    assert "authorize" not in note and "oauth" not in note.lower()
    # without --debug there is no note, but `steps` stays
    use(FakeDriver([LOGIN, ACCEPT], accept=False))
    _, _, lines = login_run()
    assert last_error(lines)["steps"] == ["browser_started", "opened", "typed", "submitted"]


# ---- busy page after the submit, debug screenshots, window, launch ----------


def test_busy_page_waits_past_15_s_and_the_credential_goes_in_once(login_run, use, fake_clock):
    # 50 polls (25 s) busy with the form shown: the 15 s form limit does not run
    driver = FakeDriver([LOGIN] * 51 + [ACCEPT, VERIFIER], busy=[False] + [True] * 50 + [False])
    use(driver)
    code, out, lines = login_run()
    assert code == 0 and out["method"] == "browser" and lines == []
    assert driver.events.count("type") == 1 and driver.events.count("submit") == 1
    assert sum(fake_clock.sleeps) >= 25
    # busy time is not form-still-shown time: 10 s busy, then 15 s not busy fails
    use(FakeDriver([LOGIN], busy=[True] * 20 + [False]))
    code, _, lines = login_run("--force")
    assert code == 8 and last_error(lines)["reason"] == login.FORM_STILL_SHOWN
    assert last_error(lines)["steps"] == ["browser_started", "opened", "typed", "submitted", "busy_seen"]


def test_busy_longer_than_90_s_fails_with_the_busy_reason_after_one_submit(login_run, use, fake_clock):
    driver = FakeDriver([LOGIN], busy=[True])
    use(driver)
    code, out, lines = login_run()
    assert (code, out) == (8, None)
    error = last_error(lines)
    assert error["reason"] == login.BUSY_TOO_LONG
    assert error["reason"] == "login still processing 90 s after submit (E*TRADE did not answer; bot check?)"
    assert 90 <= sum(fake_clock.sleeps) < 92
    assert driver.events.count("type") == 1 and driver.events.count("submit") == 1
    assert error["steps"] == ["browser_started", "opened", "typed", "submitted", "busy_seen"]
    assert driver.events[-2:] == ["logout", "close"]


def test_debug_screenshots_every_10_s_after_the_submit_stop_at_accept_and_are_capped(login_run, use):
    # busy 36 s, then the Accept page: shots at 10, 20, 30 s; none after Accept
    driver = FakeDriver([LOGIN] * 73 + [ACCEPT, VERIFIER], busy=[False] + [True] * 72 + [False])
    use(driver)
    code, _, _ = login_run("--debug")
    assert code == 0
    assert [seconds for _, seconds, _ in driver.progress] == [10, 20, 30]
    assert all(not accepted for _, _, accepted in driver.progress)
    assert driver.progress[0][0].parts[-2:] == ("var", "login-debug")
    # a long 2FA wait in a headed run: at most 10 shots (with the note and the final one: 12 files)
    driver = FakeDriver([LOGIN] + [TWOFA] * 400 + [ACCEPT, VERIFIER], send_code=False)
    use(driver)
    code, _, _ = login_run("--force", "--headed", "--debug")
    assert code == 0 and len(driver.progress) == login.MAX_PROGRESS_SHOTS == 10
    # no --debug: no screenshot; assist: no screenshot
    driver = FakeDriver([LOGIN] + [TWOFA] * 40 + [ACCEPT, VERIFIER])
    use(driver)
    login_run("--force", "--headed")
    assert driver.progress == []
    driver = FakeDriver([LOGIN] * 60 + [ACCEPT, VERIFIER])
    use(driver)
    login_run("--force", "--assist", "--debug")
    assert driver.progress == []


def test_busy_seconds_and_step_reach_the_debug_note(login_run, use):
    driver = FakeDriver([LOGIN] * 23 + [UNKNOWN], busy=[False] + [True] * 20 + [False])
    use(driver)
    login_run("--debug")
    (note,) = driver.debug_notes
    assert "busy_seen" in note and "busy seconds: 10.0" in note


def test_headed_run_with_no_visible_window_stops_before_the_page_opens(login_run, use):
    driver = FakeDriver(window=False)
    use(driver)
    code, out, lines = login_run("--headed")
    assert (code, out) == (8, None)
    error = last_error(lines)
    assert error["reason"] == login.WINDOW_HIDDEN
    assert error["reason"].endswith("(start the command from your own PowerShell)")
    assert error["steps"] == ["browser_started"]  # the browser started, the page never opened
    assert driver.events == ["logout", "close"]  # nothing opened, nothing typed
    assert driver.window_calls == 1
    # a visible window adds the step before `opened`; a headless run never asks
    use(FakeDriver([LOGIN, BAD_LOGIN, BAD_LOGIN]))
    _, _, lines = login_run("--headed", "--force")
    assert last_error(lines)["steps"][:3] == ["browser_started", "window_visible", "opened"]
    driver = FakeDriver(window=False)
    use(driver)
    code, _, _ = login_run("--force")
    assert code == 0 and driver.window_calls == 0
    # the assist window is checked as well
    driver = FakeDriver(window=False)
    use(driver)
    assert login_run("--assist", "--force")[0] == 8 and driver.events == ["logout", "close"]


def test_launch_options_hold_the_two_argument_changes(tmp_path):
    options = browser.launch_options("msedge", "headless", tmp_path, 120)
    assert "--disable-blink-features=AutomationControlled" in options["args"]
    assert options["ignore_default_args"] == ["--enable-automation"]
    assert options["channel"] == "msedge" and options["headless"] is True
    assert options["user_data_dir"] == str(tmp_path)
    assert not any(a.startswith(("--window-", "--user-agent")) for a in options["args"])
    headed = browser.launch_options("msedge", "headed", tmp_path, 300)
    assert headed["headless"] is False and "--window-position=80,80" in headed["args"]
    assert "--disable-blink-features=AutomationControlled" in headed["args"]
    assert "channel" not in browser.launch_options("chromium", "headed", tmp_path, 300)


def test_typing_delays_come_from_the_replaceable_clock(monkeypatch, fake_clock):
    asked = []
    monkeypatch.setattr(clock, "uniform", lambda low, high: asked.append((low, high)) or low)
    keys = []

    class Field:
        def click(self):
            pass

        def press(self, key):
            pass

        def press_sequentially(self, text, delay=0):
            keys.append((text, delay))

    driver = browser.PlaywrightDriver.__new__(browser.PlaywrightDriver)
    driver._visible = lambda key: Field() if key in ("username", "password") else None
    driver._page = SimpleNamespace(wait_for_load_state=lambda *a, **k: None)
    driver.type_credentials("ab", "cde")
    assert keys == [("a", 0), ("b", 0), ("c", 0), ("d", 0), ("e", 0)]  # one real key event each
    assert asked.count(browser.KEY_DELAY_RANGE) == 5 and asked.count(browser.STEP_PAUSE_RANGE) == 1
    assert browser.KEY_DELAY_RANGE == (0.06, 0.16) and browser.STEP_PAUSE_RANGE == (0.3, 0.8)
    assert len(fake_clock.sleeps) == 6 and fake_clock.sleeps[2] == 0.3  # the pause between fields
    driver.submit()
    assert asked.count(browser.STEP_PAUSE_RANGE) == 2  # a pause before the submit click


def test_driver_reports_busy_from_the_submit_control_or_a_spinner():
    def make(**seen):
        driver = browser.PlaywrightDriver.__new__(browser.PlaywrightDriver)
        driver._visible = lambda key: seen.get(key)
        return driver

    class Button:
        def __init__(self, disabled=False, aria=None):
            self.disabled, self.aria = disabled, aria

        def is_disabled(self):
            return self.disabled

        def get_attribute(self, name, timeout=0):
            return self.aria if name == "aria-busy" else None

    form = object()
    assert make(password=form, submit=Button(disabled=True)).busy() is True
    assert make(password=form, submit=Button(aria="true")).busy() is True
    assert make(password=form, submit=Button(), busy=object()).busy() is True  # a spinner
    assert make(password=form, submit=Button()).busy() is False
    assert make(submit=Button(disabled=True), busy=object()).busy() is False  # no form shown
    assert len(login.SELECTORS["busy"]) >= 4


# ---- exchange failure and clean up -----------------------------------------


def test_exchange_failure_is_exit_8_and_the_old_token_stays(login_run, oauth_routes, store, use):
    put_token(store)
    before = stored_token_json(store)
    oauth_routes.routes.clear()
    oauth_routes.add(r"/oauth/request_token$", text("request_token.txt"))
    oauth_routes.add(r"/oauth/access_token$", R(401, "", "text/html"))
    driver = FakeDriver()
    use(driver)
    code, out, lines = login_run("--force")
    assert (code, out) == (8, None)
    assert last_error(lines)["reason"] == "token exchange failed: E*TRADE rejected the verifier"
    assert stored_token_json(store) == before
    assert driver.events[-2:] == ["logout", "close"]


def test_browser_close_runs_on_every_failure(login_run, use):
    scripts = [
        FakeDriver([LOGIN, BAD_LOGIN]),
        FakeDriver([LOGIN, TWOFA]),
        FakeDriver([LOGIN, ACCEPT], accept=False),
        FakeDriver(verifier="no"),
        FakeDriver(state_error=RuntimeError("boom: secret text must not show")),
        FakeDriver([UNKNOWN]),
    ]
    for driver in scripts:
        use(driver)
        code, _, lines = login_run()
        assert code == 8
        assert driver.events[-2:] == ["logout", "close"], driver.states
    use(RuntimeError("never"))  # the browser does not start: nothing to close
    code, _, lines = login_run()
    assert code == 8 and last_error(lines)["reason"] == "browser could not start (msedge)"
    # a driver error shows its class and a safe text (see test_browser_error_text_*)
    use(FakeDriver(state_error=RuntimeError("boom: text of the error")))
    _, _, lines = login_run()
    assert last_error(lines)["reason"] == "browser error (RuntimeError: boom: text of the error)"


def test_logout_failure_is_a_warning_when_the_token_is_stored(login_run, use, store):
    driver = FakeDriver(logout_error=RuntimeError("no link"))
    use(driver)
    code, out, _ = login_run()
    assert code == 0 and driver.closed
    assert out["warnings"] == ["web logout failed: the E*TRADE web session may stay open"]
    assert "ACCTOK_FAKE_0002" in stored_token_json(store)


def test_debug_only_on_failure_and_only_with_the_flag(login_run, use):
    driver = FakeDriver([LOGIN, BAD_LOGIN])
    use(driver)
    login_run()
    assert driver.debug_folders == []  # off by default
    driver = FakeDriver([LOGIN, BAD_LOGIN])
    use(driver)
    login_run("--debug")
    assert [f.parts[-2:] for f in driver.debug_folders] == [("var", "login-debug")]
    driver = FakeDriver()
    use(driver)
    login_run("--debug")
    assert driver.debug_folders == []  # success: nothing saved


# ---- assist: the human logs on by hand --------------------------------------


@pytest.fixture
def assist_run(login_run, monkeypatch):
    """`login --assist`. The web credential is not readable: a read fails the test."""

    def no_read(service, user):
        raise AssertionError("assist read the web credential")

    monkeypatch.setattr(keyring, "get_credential", no_read)
    return lambda *argv: login_run("--assist", *argv)


def test_assist_types_nothing_reads_no_credential_and_sets_the_method(assist_run, use, store):
    driver = FakeDriver([LOGIN, ACCEPT, VERIFIER])
    use(driver)
    code, out, lines = assist_run()
    assert code == 0 and out["method"] == "assist" and out["data"]["method"] == "assist"
    assert lines == [login.ASSIST_HINT]  # one short line: no URL, no secret
    assert driver.events == ["open", "accept", "logout", "close"]  # never type, never submit
    assert driver.signed_in is None
    assert use.calls[0][1] == "headed" and 299 < use.calls[0][3] <= 300  # implies headed, 300 s
    assert "ACCTOK_FAKE_0002" in stored_token_json(store)


def test_assist_waits_for_the_human_through_long_login_2fa_and_unknown(assist_run, use, fake_clock):
    states = [LOGIN] * 40 + [BAD_LOGIN] * 10 + [TWOFA] * 30 + [UNKNOWN] * 40 + [LOGIN, ACCEPT, VERIFIER]
    driver = FakeDriver(states)
    use(driver)
    code, out, lines = assist_run()
    assert code == 0 and out["method"] == "assist"  # 20 s of UNKNOWN: non-assist fails at 10 s
    assert sum(fake_clock.sleeps) >= 120 * login.POLL_SECONDS
    assert "type" not in driver.events and "submit" not in driver.events
    assert lines == [login.ASSIST_HINT]


def test_assist_human_accept_takes_a_verifier_only_after_four_equal_polls(assist_run, use):
    # no Accept button the tool can click: the human clicks it and the page moves on
    states = [LOGIN, ACCEPT, UNKNOWN, VERIFIER, VERIFIER, VERIFIER]
    driver = FakeDriver(states, accept=False, gate_verifier=True, verifiers=["AAA11", "BBB22", "BBB22", "BBB22", "BBB22"])
    use(driver)
    code, out, _ = assist_run()
    assert code == 0 and out["method"] == "assist"
    assert driver.verifiers == ["BBB22"]  # AAA11 showed 1 poll only; BBB22 showed 4 in a row
    assert "type" not in driver.events and "submit" not in driver.events
    # a value that never repeats is never taken: the run ends at the deadline
    changing = ["A1B2C", "D3E4F", "G5H6I", "J7K8L"] * 20
    use(FakeDriver([ACCEPT, UNKNOWN, VERIFIER], accept=False, gate_verifier=True, verifiers=changing))
    code, _, lines = assist_run("--force", "--timeout", "5")
    assert code == 8 and last_error(lines)["reason"] == "assist: no verifier before the timeout of 5 s"
    # a verifier look-alike before any Accept page is never used
    use(FakeDriver([LOGIN, VERIFIER], gate_verifier=True))
    code, _, lines = assist_run("--force", "--timeout", "5")
    assert code == 8 and "no verifier" in last_error(lines)["reason"]


def test_assist_human_path_never_takes_a_2fa_code_or_a_loose_value(assist_run, use):
    # a fallback ACCEPT page (no Accept button, no 2FA selector): the human types a 6-digit
    # code and stops; the value stays the same on many polls, but it is not 5 capitals/digits
    for value in ("123456", "ab12C", "1234"):
        driver = FakeDriver([ACCEPT, VERIFIER], accept=False, gate_verifier=True, verifiers=[value])
        use(driver)
        code, out, lines = assist_run("--force", "--timeout", "10")
        assert (code, out) == (8, None), value
        assert last_error(lines)["reason"] == "assist: no verifier before the timeout of 10 s"
        assert "type" not in driver.events and "submit" not in driver.events
    # TWOFA wins over VERIFIER: the driver never says VERIFIER in a 2FA step
    driver = FakeDriver([ACCEPT, TWOFA], accept=False, gate_verifier=True, verifiers=["AB123"])
    use(driver)
    code, _, _ = assist_run("--force", "--timeout", "10")
    assert code == 8


def test_assist_deadline_and_closed_window_reasons(assist_run, use):
    driver = FakeDriver([TWOFA])
    use(driver)
    code, out, lines = assist_run("--timeout", "3")
    assert (code, out) == (8, None)
    error = last_error(lines)
    assert error["reason"] == "assist: no verifier before the timeout of 3 s"
    assert error["steps"] == ["browser_started", "window_visible", "opened"]  # `steps` stays
    assert driver.events[-2:] == ["logout", "close"] and "type" not in driver.events
    # the human closes the window: exit 8 at once, no hang
    driver = FakeDriver([LOGIN], closed_after=4)
    use(driver)
    code, _, lines = assist_run("--force")
    assert code == 8 and last_error(lines)["reason"] == "assist: the browser window was closed"
    assert driver.events[-2:] == ["logout", "close"]
    # the window goes away during a look: the same reason, not a browser error
    driver = FakeDriver([LOGIN], state_error=RuntimeError("Target closed"), closed_after=1)
    use(driver)
    _, _, lines = assist_run("--force")
    assert last_error(lines)["reason"] == "assist: the browser window was closed"


def test_assist_debug_note_has_states_paths_counts_and_no_secret(assist_run, use):
    driver = FakeDriver([LOGIN, LOGIN, ACCEPT, VERIFIER])
    use(driver)
    code, _, _ = assist_run("--debug")
    assert code == 0 and len(driver.debug_notes) == 1  # success: the note is written too
    (note,) = driver.debug_notes
    assert driver.screenshots == [False] and "screenshot: skipped (assist)" in note
    assert "title:" not in note
    assert "change 1: login us.etrade.com/e/t/etws/authorize" in note
    assert "change 3: verifier us.etrade.com/e/t/etws/authorize" in note
    assert "count at login username: css input[name='USER']=1 | css #USER=1" in note
    assert "count at accept accept: role:button ^accept$=0" in note
    for key in login.COUNT_KEYS:
        assert f"count at login {key}:" in note and f"count at accept {key}:" in note
    for secret in WEB_SECRETS:
        assert secret not in note
    assert "oauth" not in note.lower() and "token" not in note.lower()
    # a failure writes it as well; without --debug nothing is written
    driver = FakeDriver([LOGIN])
    use(driver)
    assist_run("--force", "--debug", "--timeout", "2")
    assert len(driver.debug_notes) == 1
    driver = FakeDriver()
    use(driver)
    assist_run("--force")
    assert driver.debug_folders == []


def test_assist_driver_hides_query_and_fragment_and_keeps_30_changes(tmp_path):
    page = SimpleNamespace(
        url="https://us.etrade.com/e/t/etws/authorize?key=K_SECRET&token=T_SECRET#frag_SECRET"
    )
    driver = browser.PlaywrightDriver.__new__(browser.PlaywrightDriver)
    driver._page, driver.accept_clicked, driver.matched = page, False, {}
    assert driver.where() == "us.etrade.com/e/t/etws/authorize"
    trace = login.Trace(assist=True)
    for number in range(45):
        trace.moved(LOGIN if number % 2 else UNKNOWN, f"us.etrade.com/p{number}")
    trace.moved(UNKNOWN, "us.etrade.com/p44")  # no change: not a new entry
    assert len(trace.changes) == 30 and trace.dropped == 15
    driver.save_debug(tmp_path, trace)
    note = next(tmp_path.glob("*.txt")).read_text()
    assert "SECRET" not in note and "title:" not in note and not list(tmp_path.glob("*.png"))
    assert "changes dropped: 15" in note and "change 30: unknown us.etrade.com/p44" in note


# ---- watchdog and source rules --------------------------------------------


def test_login_watchdog_ends_with_exit_8_and_the_timeout_reason(capsys):
    fired = []
    dog = Watchdog(
        0.01,
        exit_fn=fired.append,
        error="login_failed",
        reason="timeout after 120 s",
        exit_code=8,
    )
    dog.start()
    dog._thread.join(2)
    dog.stop()
    assert fired == [8]
    assert json.loads(capsys.readouterr().err) == {
        "ok": False,
        "error": "login_failed",
        "reason": "timeout after 120 s",
    }


def test_selector_table_has_fallbacks_and_the_driver_types_real_keys():
    for step in ("username", "password", "submit", "accept", "logout"):
        assert len(login.SELECTORS[step]) >= 2, step
    source = (SRC / "browser.py").read_text(encoding="utf-8")
    assert "press_sequentially" in source
    assert not re.search(r"\.fill\(|\.value\s*=|evaluate|dispatch_event|\.content\(\)", source)
    for kind, value in login.SELECTORS["send_code"]:  # never "Resend code"
        assert "has-text" not in value and not re.search("resend", value, re.IGNORECASE)
        if kind.startswith("role:"):
            assert value.startswith("^") and value.endswith("$") and not re.search(value, "Resend code", re.I)
    assert "send_code" in login.COUNT_KEYS and "twofa" in login.COUNT_KEYS
    for name in re.findall(r'_visible\("(\w+)"\)', source):
        assert name in login.SELECTORS, name



def test_process_tree_walk_finds_every_descendant_and_not_the_root():
    from woden_etrade import procs

    rows = [
        (1, 0, "init"),
        (10, 1, "python.exe"),  # the root
        (20, 10, "node.exe"),
        (21, 10, "msedge.exe"),
        (22, 21, "msedge.exe"),  # a grandchild
        (23, 22, "msedge.exe"),
        (30, 1, "python.exe"),  # another tree
    ]
    assert sorted(pid for pid, _ in procs.descendants(10, rows)) == [20, 21, 22, 23]
    assert procs.descendants(30, rows) == []


# ---- the verifier page after Accept (round 2) ------------------------------------------------


def stub_driver(**visible):
    """A real driver with no browser. `_visible(key)` answers from `visible`."""
    driver = browser.PlaywrightDriver.__new__(browser.PlaywrightDriver)
    driver._page = SimpleNamespace(url="https://us.etrade.com/e/t/etws/authorize", title=lambda: "t")
    driver.accept_clicked, driver.matched, driver._found = False, {}, None
    driver._visible = lambda key: object() if visible.get(key) else None
    return driver


def test_verifier_page_that_matches_the_2fa_text_gives_the_verifier_after_accept():
    # live run 5: the verifier page says "verification code", so the twofa text candidate matches
    driver = stub_driver(twofa=True)
    driver._find_verifier = lambda: "AB12C"
    assert driver.state() == TWOFA  # before Accept: a 2FA step, the run waits for the human
    driver.accept_clicked = True
    assert driver.state() == VERIFIER and driver.read_verifier() == "AB12C"
    # after Accept, no verifier and no code field: not a 2FA page, keep polling
    driver._find_verifier = lambda: None
    assert driver.state() == UNKNOWN
    # after Accept, a code field and no verifier: a 2FA step
    driver._visible = lambda key: object() if key in ("twofa", "twofa_code") else None
    assert driver.state() == TWOFA


def test_verifier_tiers_use_the_first_one_with_exactly_one_value():
    driver = stub_driver()
    calls = []

    def tier(name, values):
        def run():
            calls.append(name)
            return values

        return run

    driver._tier_input, driver._tier_leaf, driver._tier_text = (
        tier("a", ["AB12C", "ZZ99Z"]),  # two different values: next tier
        tier("b", ["QQ11Q", "QQ11Q"]),  # one distinct value: taken
        tier("c", ["XX00X"]),
    )
    assert driver._find_verifier() == "QQ11Q" and calls == ["a", "b"]
    driver._tier_leaf = tier("b", ["AB12C", "ZZ99Z"])
    driver._tier_text = tier("c", [])
    assert driver._find_verifier() is None  # no tier has exactly one: the state is UNKNOWN
    # tier a: the narrow candidates keep the old wide format, any other field is strict
    values = {"verifier": ["zQ7k2"], "verifier_input": ["AB12C", "ZZ99Z"]}
    driver = stub_driver()
    driver._input_values = lambda key, pattern: values[key]
    assert driver._tier_input() == ["zQ7k2"]
    values["verifier"] = []
    assert driver._tier_input() == ["AB12C", "ZZ99Z"]


def test_plain_text_code_is_read_by_the_leaf_and_the_body_tiers_and_trade_is_no_token():
    text = "Verification code\nPlease enter this code in your application\nAB12C\nE*TRADE Securities"
    assert set(login.tokens_in_text(text)) == {"AB12C"}  # repeats are fine: only distinct values count
    for word in ("E*TRADE", "e*trade", "E*Trade"):
        assert login.tokens_in_text(f"Your verification code: {word} Log off") == []
    assert login.tokens_in_text("Verification code 123456 or AB12 or abcde") == []  # not strict tokens
    assert login.tokens_in_text("code " + "x" * 120 + " AB12C") == []  # too far from the word
    assert login.pick_one(login.tokens_in_text("code AB12C then ZZ99Z")) is None  # two values
    assert login.pick_one(login.tokens_in_text("code AB12C then code AB12C")) == "AB12C"
    # tier b: the own text of a leaf element, exactly a token; tier c: the body text
    root = SimpleNamespace(
        locator=lambda sel: SimpleNamespace(
            all_inner_texts=lambda: ["Menu", "AB12C", " ", "Welcome back"],
            inner_text=lambda timeout=None: text,
        )
    )
    driver = stub_driver()
    driver._roots = lambda: [root]
    assert driver._tier_leaf() == ["AB12C"] and set(driver._tier_text()) == {"AB12C"}
    assert driver._find_verifier() == "AB12C"
    # the leaf rule excludes links, buttons and page chrome
    for tag in ("a", "button", "nav", "header", "footer", "select", "label"):
        assert f"{tag} *" in browser.LEAF_TEXT


def test_failed_run_after_accept_saves_the_page_shape_with_no_text_and_no_value(tmp_path):
    secret_text, secret_value = "AB12C", "zz9Z9"

    class Element:
        def __init__(self, text, **attrs):
            self.text, self.attrs = text, attrs

        def inner_text(self, timeout=None):
            return self.text

        input_value = inner_text

        def get_attribute(self, name, timeout=None):
            return self.attrs.get(name)

    pages = {
        "div:visible:not(:has(*))": [Element(secret_text, id="codeBox", **{"class": "c " + "x" * 80})],
        "input:visible": [Element(secret_value, name="verifier")],
    }
    root = SimpleNamespace(
        locator=lambda sel: SimpleNamespace(all=lambda: pages.get(sel, []))
    )
    driver = stub_driver()
    driver._roots = lambda: [root]
    driver._page.screenshot = lambda path: pytest.fail("no screenshot after Accept")
    driver.accept_clicked = True
    trace = login.Trace()
    driver.save_debug(tmp_path, trace)  # the run did not fail: no structure
    assert "element:" not in next(tmp_path.glob("*.txt")).read_text()
    trace.failed = True
    driver.save_debug(tmp_path, trace)
    note = next(tmp_path.glob("*.txt")).read_text()
    assert f"element: div id=codeBox name= class=c {'x' * 38} length=5 shape=AA99A" in note
    assert "element: input id= name=verifier class= length=5 shape=AA9A9" in note
    assert secret_text not in note and secret_value not in note and "screenshot: skipped (after Accept)" in note
    assert login.shape_of("Ab-1 xyz 0123456789") == "AA-9-AAA-999" and len(login.shape_of("a" * 30)) == 12
    assert len(login.structure_line("div", "i" * 60, "n", "c", 3, "A" * 20).split()[2]) == 3 + 40


def test_the_verifier_gets_30_s_after_accept_then_fails(login_run, use, fake_clock):
    driver = FakeDriver([LOGIN, ACCEPT] + [UNKNOWN] * 50 + [VERIFIER])  # the page shows it at 25 s
    use(driver)
    code, out, lines = login_run()
    assert code == 0 and out["method"] == "browser" and sum(fake_clock.sleeps) >= 25
    use(FakeDriver([LOGIN, ACCEPT, UNKNOWN]))
    before = sum(fake_clock.sleeps)
    code, _, lines = login_run("--force")
    assert code == 8 and last_error(lines)["reason"] == "verifier not found on page"
    assert 29 <= sum(fake_clock.sleeps) - before < 40  # about 30 s
    use(FakeDriver([LOGIN, ACCEPT, ACCEPT], accept=True))
    code, _, lines = login_run("--force")
    assert code == 8 and last_error(lines)["reason"] == "verifier not found on page"


def test_failed_run_after_accept_with_debug_keeps_the_verifier_and_the_screenshot_out(login_run, use):
    driver = FakeDriver([LOGIN, ACCEPT, UNKNOWN])
    use(driver)
    code, _, lines = login_run("--debug")
    assert code == 8 and last_error(lines)["steps"] == ["browser_started", "opened", "typed", "submitted", "accept_clicked"]
    (note,) = driver.debug_notes
    assert driver.screenshots == [False] and "screenshot: skipped (after Accept)" in note
    assert FAKE_VERIFIER not in note and FAKE_VERIFIER not in "\n".join(lines)


# ---- unattended modes: error text, fallback, hidden (lane headless) ----------------------------

NAV_ERROR = "Page.goto: net::ERR_HTTP2_PROTOCOL_ERROR at {url}\nCall log:\n  - navigating to {url}"
AUTHORIZE_LIKE = "https://us.etrade.com/e/t/etws/authorize?key=KEYVAL_FAKE_77&token=TOKVAL_FAKE_88#frag_FAKE_99"


def test_safe_error_text_cuts_urls_scrubs_secrets_and_the_length():
    from woden_etrade import secrets

    error = RuntimeError(NAV_ERROR.format(url=AUTHORIZE_LIKE))
    text = login.safe_error_text(error)
    assert text == "RuntimeError: Page.goto: net::ERR_HTTP2_PROTOCOL_ERROR at https://us.etrade.com/e/t/etws/authorize"
    for value in ("KEYVAL_FAKE_77", "TOKVAL_FAKE_88", "frag_FAKE_99", "key=", "token=", "Call log"):
        assert value not in text  # the query, the fragment and the 2nd line are gone
    secrets.register("hunter2_FAKE")
    assert login.safe_error_text(ValueError("bad  hunter2_FAKE\t value")) == "ValueError: bad *** value"
    long = login.safe_error_text(ValueError("x" * 500))
    assert len(long) == len("ValueError: ") + login.MAX_ERROR_TEXT
    assert login.safe_error_text(ValueError("")) == "ValueError"


def test_browser_error_reason_has_class_and_text_and_steps_are_not_empty(login_run, use):
    use(FakeDriver(open_error=RuntimeError(NAV_ERROR.format(url="https://us.etrade.com/x?a=1"))))
    code, _, lines = login_run("--mode", "headless", "--debug")
    error = last_error(lines)
    assert code == 8 and error["reason"] == (
        "browser error (RuntimeError: Page.goto: net::ERR_HTTP2_PROTOCOL_ERROR at https://us.etrade.com/x)"
    )
    assert error["steps"] == ["browser_started"] and error["modes"] == ["headless"]  # never empty


def test_auto_mode_tries_hidden_one_time_after_a_failed_first_navigation(login_run, use, store):
    first = FakeDriver(open_error=RuntimeError("net::ERR_FAILED"))
    second = FakeDriver()
    use([first, second])
    code, out, lines = login_run("--debug")
    assert code == 0 and out["mode"] == "hidden" and lines == []
    assert [call[1] for call in use.calls] == ["headless", "hidden"]  # the default mode is auto
    assert first.events == ["open", "close"]  # nothing typed, no logout (no page ever opened)
    assert first.signed_in is None and second.signed_in == (FAKE_USER, FAKE_PASSWORD)
    assert second.events == ["open", "type", "submit", "accept", "logout", "close"]
    assert second.window_calls == 0  # the window check does not run in hidden mode
    (note,) = first.debug_notes  # a failure before `opened` writes the note: no screenshot
    assert "mode: headless" in note and "screenshot: skipped (before the page opened)" in note
    assert "ACCTOK_FAKE_0002" in stored_token_json(store)


def test_auto_mode_fails_after_both_tries_and_records_both(login_run, use):
    use([FakeDriver(open_error=RuntimeError("net::ERR_ONE")), FakeDriver(open_error=OSError("net::ERR_TWO"))])
    code, out, lines = login_run()
    error = last_error(lines)
    assert (code, out) == (8, None) and len(lines) == 1
    assert error["reason"] == "browser error (OSError: net::ERR_TWO)"
    assert error["modes"] == ["headless", "hidden"]
    assert error["steps"] == [
        "browser_started", "navigation_failed", "fallback_hidden", "browser_restarted",
    ]


def test_no_fallback_after_the_credential_was_typed(login_run, use):
    driver = FakeDriver(type_error=RuntimeError("net::ERR_RESET"))
    use([driver, FakeDriver()])
    code, _, lines = login_run()
    assert code == 8 and len(use.calls) == 1  # one browser start: the credential is typed once
    assert last_error(lines)["modes"] == ["headless"] and driver.events.count("type") == 1
    assert driver.events[-2:] == ["logout", "close"]
    # a named mode never falls back, not even on a failed first navigation
    use([FakeDriver(open_error=RuntimeError("net::ERR_X")), FakeDriver()])
    use.calls.clear()
    assert login_run("--mode", "headless", "--force")[0] == 8 and len(use.calls) == 1


@pytest.mark.parametrize("mode", ["headless", "hidden"])
def test_2fa_in_an_unattended_mode_fails_at_once_and_sends_no_code(login_run, use, mode):
    driver = FakeDriver([LOGIN, TWOFA], code_field=True)
    use(driver)
    code, out, lines = login_run("--mode", mode)
    assert (code, out) == (8, None) and len(use.calls) == 1 and use.calls[0][1] == mode
    assert last_error(lines)["reason"] == login.TWOFA_HEADLESS
    assert "send_code" not in driver.events and driver.events.count("type") == 1
    assert driver.events[-2:] == ["logout", "close"]


def test_mode_option_parsing_and_conflicts(login_run, use):
    parser = cli.build_parser()
    assert parser.parse_args(["login"]).mode == "auto"
    for value in ("headless", "hidden", "auto"):
        assert parser.parse_args(["login", "--mode", value]).mode == value
    for argv in (["login", "--mode", "headed"], ["login", "--mode", "x"]):
        with pytest.raises(SystemExit):
            parser.parse_args(argv)
    use(FakeDriver())
    for flags in (("--headed", "--mode", "hidden"), ("--assist", "--mode", "headless")):
        code, out, lines = login_run(*flags)
        assert (code, out) == (2, None) and last_error(lines)["error"] == "usage"
    assert use.calls == []  # a usage error starts no browser
    use(FakeDriver())
    assert login_run("--headed", "--mode", "auto")[1]["mode"] == "headed"


def test_launch_options_per_mode(tmp_path):
    agent = "Mozilla/5.0 (X) Chrome/9.0.0.0 Safari/537.36 Edg/9.0.0.0"
    headless = browser.launch_options("msedge", "headless", tmp_path, 120, agent)
    assert headless["headless"] is True and f"--user-agent={agent}" in headless["args"]
    assert not any(a.startswith("--window-") for a in headless["args"])
    assert not any(a.startswith("--user-agent") for a in browser.launch_options("msedge", "headless", tmp_path, 1)["args"])
    hidden = browser.launch_options("msedge", "hidden", tmp_path, 120, agent)
    assert hidden["headless"] is False and "--window-position=-32000,-32000" in hidden["args"]
    assert not any(a.startswith("--user-agent") for a in hidden["args"])  # a real headed browser
    headed = browser.launch_options("msedge", "headed", tmp_path, 120, agent)
    assert headed["headless"] is False and "--window-position=80,80" in headed["args"]
    for options in (headless, hidden, headed):
        assert "--disable-blink-features=AutomationControlled" in options["args"]
    assert browser.clean_user_agent("A HeadlessChrome/155.0.0.0 B") == "A Chrome/155.0.0.0 B"
    assert browser.clean_user_agent("A Chrome/155.0.0.0 B") == "A Chrome/155.0.0.0 B"


def test_hidden_mode_envelope_and_no_window_check(login_run, use):
    driver = FakeDriver()
    use(driver)
    code, out, lines = login_run("--mode", "hidden")
    assert code == 0 and lines == [] and out["method"] == "browser" and out["mode"] == "hidden"
    assert use.calls[0][1] == "hidden" and driver.window_calls == 0
    assert driver.events == ["open", "type", "submit", "accept", "logout", "close"]
