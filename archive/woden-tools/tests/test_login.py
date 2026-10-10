"""The login command: renew first, browser flow, failure contract. No browser starts here.

A fake page driver stands in for Playwright. All names and passwords are fake.
"""

import json
import pathlib
import re
from types import SimpleNamespace

import keyring
import pytest

from woden_etrade import browser, cli, login
from woden_etrade.deadline import Watchdog
from woden_etrade.errors import LoginFailed
from woden_etrade.login import ACCEPT, BAD_LOGIN, LOGIN, TWOFA, UNKNOWN, VERIFIER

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
    ):
        self.states = list(states)
        self.verifier, self.accept = verifier, accept
        self.logout_error, self.state_error = logout_error, state_error
        self.type_error = type_error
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

    def state(self):
        if self.state_error:
            raise self.state_error
        return self.states.pop(0) if len(self.states) > 1 else self.states[0]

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

    def read_verifier(self):
        return self.verifier

    def log_out(self):
        self.events.append("logout")
        if self.logout_error:
            raise self.logout_error

    def save_debug(self, folder, trace):
        self.debug_folders.append(folder)
        self.screenshots.append(not self.accept_clicked)
        shot = "skipped (after Accept)" if self.accept_clicked else "saved"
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
        def factory(browser_name, headed, profile, timeout):
            calls.append((browser_name, headed, profile, timeout))
            if isinstance(driver, Exception):
                raise driver
            return driver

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
    browser_name, headed, profile, timeout = use.calls[0]
    assert (browser_name, headed) == ("msedge", False) and 119 < timeout <= 120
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
        "reason": "2FA needed: run `woden-etrade login --headed` one time",
        "steps": ["opened", "typed", "submitted", "twofa_seen"],
    }
    assert driver.events[-2:] == ["logout", "close"]


def test_2fa_in_headed_waits_then_continues(login_run, use, fake_clock):
    driver = FakeDriver([LOGIN, TWOFA, TWOFA, TWOFA, ACCEPT, VERIFIER])
    use(driver)
    code, out, lines = login_run("--headed")
    assert code == 0 and out["method"] == "browser"
    assert use.calls[0][1] is True and 299 < use.calls[0][3] <= 300  # headed deadline: 300 s
    assert lines == [login.TWOFA_HINT]  # one short line, once
    assert sum(fake_clock.sleeps) >= 3 * login.POLL_SECONDS
    assert driver.events[-2:] == ["logout", "close"]


def test_2fa_in_headed_times_out_with_the_deadline(login_run, use):
    driver = FakeDriver([TWOFA])
    use(driver)
    code, _, lines = login_run("--headed", "--timeout", "3")
    assert code == 8
    assert last_error(lines)["reason"] == "2FA not approved: timeout after 3 s"
    assert driver.events[-2:] == ["logout", "close"]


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
    assert last_error(lines)["steps"] == ["opened", "error_text_before_submit", "typed", "submitted"]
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
    assert last_error(lines)["steps"] == ["opened"]
    # an error text on a page with no fields to type into
    missing = LoginFailed("login form not found (page changed?)")
    driver = FakeDriver([BAD_LOGIN], type_error=missing)
    use(driver)
    _, _, lines = login_run()
    assert last_error(lines)["reason"] == "login form not found (page changed?)"
    assert last_error(lines)["steps"] == ["opened", "error_text_before_submit"]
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
    driver._verifier_values = lambda: ["ab12C"]  # a look-alike: a filled text field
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


def test_steps_and_debug_note_hold_facts_and_no_secret(login_run, use):
    driver = FakeDriver([LOGIN, BAD_LOGIN])
    use(driver)
    _, _, lines = login_run("--debug")
    assert last_error(lines)["steps"] == ["opened", "typed", "submitted"]
    (note,) = driver.debug_notes
    assert "host: us.etrade.com" in note and "title: Log on to E*TRADE" in note
    assert "states: login, bad_login" in note and "steps: opened, typed, submitted" in note
    assert "matched password: css input[name='PASSWORD']" in note
    for secret in WEB_SECRETS:
        assert secret not in note
    assert "authorize" not in note and "oauth" not in note.lower()
    # without --debug there is no note, but `steps` stays
    use(FakeDriver([LOGIN, ACCEPT], accept=False))
    _, _, lines = login_run()
    assert last_error(lines)["steps"] == ["opened", "typed", "submitted"]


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
    # a driver error shows its class, never its text
    use(FakeDriver(state_error=RuntimeError("boom: secret text must not show")))
    _, _, lines = login_run()
    assert last_error(lines)["reason"] == "browser error (RuntimeError)"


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
