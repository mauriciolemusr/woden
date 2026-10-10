"""Automatic E*TRADE login: renew first, then a browser flow with no typed input.

This module holds the flow logic and the selector table. It never imports a
browser. The flow talks to a small page driver (see `PageDriver`). Production
uses `browser.PlaywrightDriver`. Tests use a fake driver.

Failure contract: any login failure is a `LoginFailed` (exit 8) with a short
reason that is safe to send to Telegram. The reason never holds a page text, a
URL, a user name, a password or a verifier.

NOTE: this lane had no live E*TRADE run. Every selector and URL below is a
first guess from notes 14 and 22. If a live run fails, fix the table here.
"""

import re
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

import keyring

from . import api, config, oauth, secrets, tokens
from .deadline import Deadline
from .errors import (
    ApiError,
    ConfigError,
    DeadlineExceeded,
    ETradeError,
    LoginFailed,
    LoginNeeded,
    UsageError,
)

# ---- selector and URL table: the one place to fix after a live run ----------
#
# Each step has several candidates. The driver tries them one by one and uses the
# first one that is visible. A candidate is (kind, value):
#   css          a CSS selector
#   label        a regular expression, matched against the field label
#   role:<role>  a regular expression, matched against the accessible name
#   text         a regular expression, matched against the visible text
# Regular expressions are case-insensitive.
ERROR_TEXT = r"(invalid|incorrect).{0,40}(user|password|id)|does not match|unable to log"
SELECTORS: dict[str, list[tuple[str, str]]] = {
    "username": [
        ("css", "input[name='USER']"),
        ("css", "#USER"),
        ("label", r"user ?(id|name)"),
        ("role:textbox", r"user ?(id|name)"),
    ],
    "password": [
        ("css", "input[name='PASSWORD']"),
        ("css", "input[type='password']"),
        ("label", r"password"),
    ],
    "submit": [
        ("css", "#logon_button"),
        ("role:button", r"log ?(on|in)|sign ?in"),
        ("css", "input[type='submit']"),
    ],
    # The text of a failed log on. It counts only after the submit (the flow decides).
    # An empty or unrelated error or alert element is not an error: only text that
    # matches ERROR_TEXT counts, in any element or in an alert element.
    "login_error": [
        ("text", ERROR_TEXT),
        ("css", f"[role='alert']:text-matches(\"{ERROR_TEXT}\", \"i\")"),
    ],
    # A second factor: a code field, or words that name it.
    "twofa": [
        ("css", "input[name*='otp' i], input[name*='securityCode' i], input[name*='passcode' i]"),
        ("text", r"verification code|security id|symantec vip|one-time|text message"),
    ],
    "accept": [
        ("role:button", r"^accept$"),
        ("css", "input[type='submit'][value='Accept' i], input[type='button'][value='Accept' i]"),
        ("css", "button:has-text('Accept')"),
        ("text", r"^accept$"),
    ],
    # Where the verifier shows. Old flows show it in an <input> value. The driver
    # looks here only after the Accept click (these candidates are wide).
    "verifier": [
        ("css", "input#verifierCode, input[name='verifier'], input[name='oauth_verifier']"),
        ("css", "input[type='text'][readonly]"),
        ("css", "input[type='text']"),
    ],
    "logout": [
        ("role:link", r"log ?(off|out)"),
        ("css", "a[href*='logoff' i], a[href*='logout' i]"),
        ("role:button", r"log ?(off|out)"),
    ],
}

# The authorize page path (after the log on). Matched against the URL path.
AUTHORIZE_PATH = re.compile(r"/e/t/etws/authorize", re.IGNORECASE)
# UNVERIFIED guesses. Used only if no logout link is found. A wrong URL is a
# warning ("web logout failed"), never a login failure.
LOGOUT_URLS = [
    "https://us.etrade.com/e/t/user/logoff",
    "https://us.etrade.com/etx/pxy/logoff",
]

# ---- flow constants --------------------------------------------------------

VERIFIER_FORMAT = re.compile(r"^[A-Za-z0-9]{4,8}$")
POLL_SECONDS = 0.5
MAX_UNKNOWN_POLLS = 20  # a page we do not know: wait 10 s, then fail
MAX_RELOGIN_POLLS = 30  # the log on form is still there after submit: wait 15 s, then fail
MAX_ACCEPT_POLLS = 20  # Accept was clicked but the page did not move on: wait 10 s, then fail
FORM_STILL_SHOWN = (
    f"login form still shown {MAX_RELOGIN_POLLS * POLL_SECONDS:g} s after submit "
    "(rejected or page changed)"
)
TWOFA_HINT = "2FA needed: approve the E*TRADE login on your phone or in the browser window"

# page states
LOGIN = "login"  # a log on form is shown
BAD_LOGIN = "bad_login"  # the log on form shows an error
TWOFA = "twofa"  # a second factor is asked
ACCEPT = "accept"  # the authorize page, Accept is the next step
VERIFIER = "verifier"  # the verifier is shown
UNKNOWN = "unknown"  # a page the driver does not know (or still loading)


class PageDriver(Protocol):
    """What the flow needs from a browser. Nothing else may reach the browser."""

    accept_clicked: bool  # the flow sets it to True after a successful `click_accept`

    def open(self, url: str) -> None:
        """Go to the URL."""

    def state(self) -> str:
        """One of LOGIN, BAD_LOGIN, TWOFA, ACCEPT, VERIFIER, UNKNOWN. Must not wait long.

        Never VERIFIER while `accept_clicked` is False. A visible password field is
        LOGIN or BAD_LOGIN, whatever else the page shows.
        """

    def type_credentials(self, username: str, password: str) -> None:
        """Type both values with real key events. Raise LoginFailed if no form."""

    def submit(self) -> None:
        """Click the log on button (or press Enter)."""

    def click_accept(self) -> bool:
        """Click Accept. False if there is no Accept button."""

    def read_verifier(self) -> str | None:
        """The text of the verifier, or None."""

    def log_out(self) -> None:
        """End the E*TRADE web session. Raise if it cannot."""

    def save_debug(self, folder: Path, trace: "Trace") -> None:
        """Save the debug note. Save a screenshot only while `accept_clicked` is False."""

    def close(self) -> None:
        """Close the browser and every process it started. Must not raise."""


DriverFactory = Callable[[str, bool, Path, float], PageDriver]


class Trace:
    """Facts about a run: the steps that ran and the last page states. No page text."""

    MAX_STATES = 10

    def __init__(self) -> None:
        self.steps: list[str] = []
        self.states: list[str] = []

    def step(self, name: str) -> None:
        if name not in self.steps:
            self.steps.append(name)

    def seen(self, state: str) -> None:
        if not self.states or self.states[-1] != state:  # one entry per change
            self.states.append(state)
            del self.states[: -self.MAX_STATES]


def debug_note(
    host: str, title: str, trace: Trace, matched: dict[str, tuple[str, str]], screenshot: str
) -> str:
    """The text of the debug note. Facts only: `matched` holds table entries, never page text."""
    lines = [
        f"host: {host}",
        f"title: {secrets.scrub(' '.join(title.split()))}",
        f"screenshot: {screenshot}",
        f"states: {', '.join(trace.states) or '-'}",
        f"steps: {', '.join(trace.steps) or '-'}",
    ]
    lines += [f"matched {key}: {kind} {value}" for key, (kind, value) in matched.items()]
    return "\n".join(lines) + "\n"


# ---- the flow --------------------------------------------------------------


def valid_verifier(value: str | None) -> str:
    text = (value or "").strip()
    if not VERIFIER_FORMAT.fullmatch(text):
        raise LoginFailed("verifier not found on page")
    return text


def _fail_on_deadline(timeout: float, waiting_2fa: bool) -> LoginFailed:
    if waiting_2fa:
        return LoginFailed(f"2FA not approved: timeout after {timeout:g} s")
    return LoginFailed(f"timeout after {timeout:g} s")


def run_flow(
    driver: PageDriver,
    authorize_url: str,
    username: str,
    password: str,
    *,
    headed: bool,
    deadline: Deadline,
    trace: Trace | None = None,
) -> str:
    """Drive the page from the authorize URL to the verifier. Return the verifier.

    The credential is typed and submitted at most one time. A login error counts
    only after the submit, and only when it shows on 2 polls in a row. If an error
    candidate was visible before the submit (static text), it never counts that way:
    only the slow "form still shown" path can fail.
    """
    trace = trace if trace is not None else Trace()
    timeout = deadline.seconds
    submitted = accepted = hinted = error_before = False
    relogin = bad_polls = unknown = accept_polls = accept_missing = 0
    waiting_2fa = False
    driver.open(authorize_url)
    trace.step("opened")
    while True:
        try:
            deadline.check()
        except DeadlineExceeded:
            raise _fail_on_deadline(timeout, waiting_2fa) from None
        state = driver.state()
        trace.seen(state)
        waiting_2fa = state == TWOFA
        if state == VERIFIER and not accepted:
            state = UNKNOWN  # a text field on an earlier page can look like a verifier
        if state != BAD_LOGIN:
            bad_polls = 0
        if state == VERIFIER:
            return valid_verifier(driver.read_verifier())
        if state in (LOGIN, BAD_LOGIN):
            if not submitted:  # an error shown before the submit is not an error
                if state == BAD_LOGIN:
                    error_before = True  # static text: BAD_LOGIN cannot prove a rejection later
                    trace.step("error_text_before_submit")
                driver.type_credentials(username, password)
                trace.step("typed")
                driver.submit()
                submitted = True
                trace.step("submitted")
            else:
                relogin += 1
                bad_polls += 1 if state == BAD_LOGIN and not error_before else 0
                if bad_polls >= 2:
                    raise LoginFailed("E*TRADE rejected the username or password")
                if relogin > MAX_RELOGIN_POLLS:
                    raise LoginFailed(FORM_STILL_SHOWN)
        elif state == TWOFA:
            trace.step("twofa_seen")
            if not headed:
                raise LoginFailed("2FA needed: run `woden-etrade login --headed` one time")
            if not hinted:
                sys.stderr.write(TWOFA_HINT + "\n")
                sys.stderr.flush()
                hinted = True
        elif state == ACCEPT:
            if not accepted:
                if driver.click_accept():
                    accepted = True
                    driver.accept_clicked = True
                    trace.step("accept_clicked")
                else:  # the page may still be loading or on its way to the log on form
                    accept_missing += 1
                    if accept_missing > MAX_ACCEPT_POLLS:
                        raise LoginFailed("Accept button not found")
            else:
                accept_polls += 1
                if accept_polls > MAX_ACCEPT_POLLS:
                    raise LoginFailed("verifier not found on page")
        else:
            unknown += 1
            if unknown > MAX_UNKNOWN_POLLS:
                if accepted:
                    raise LoginFailed("verifier not found on page")
                if submitted:
                    raise LoginFailed("page after login not recognised (page changed?)")
                raise LoginFailed("login form not found (page changed?)")
        try:
            deadline.sleep(POLL_SECONDS)
        except DeadlineExceeded:
            raise _fail_on_deadline(timeout, waiting_2fa) from None


# ---- the command -----------------------------------------------------------


def web_credential() -> tuple[str, str]:
    try:
        credential = keyring.get_credential(config.KEYRING_WEB_SERVICE, None)
    except Exception:  # a broken backend must not leak its message
        raise ConfigError("keyring read failed") from None
    username = getattr(credential, "username", None)
    password = getattr(credential, "password", None)
    if not username or not password:
        raise ConfigError(f"web credential {config.KEYRING_WEB_SERVICE} not found")
    secrets.register(username, password)
    return username, password


def _renew_first(deadline: Deadline) -> tokens.StoredToken | None:
    """Renew a stored token that is not past its expiry. None if a login is needed."""
    token = tokens.load()
    if token is None or tokens.state_of(token) == tokens.DEAD:
        return None
    try:
        return oauth.renew(deadline)
    except LoginNeeded:
        return None  # E*TRADE refused the renew: a full login is the way back


def _result(method: str, token: tokens.StoredToken, warnings: list[str]) -> api.Result:
    expires = token.expires_at.astimezone(tokens.NY).isoformat(timespec="seconds")
    return api.Result(
        {"method": method, "expiresAt": expires},
        warnings,
        extra={"method": method, "expiresAt": expires},
    )


def _debug_folder() -> Path:
    return config.ROOT / config.LOGIN_DEBUG_DIR


def run(
    *,
    headed: bool,
    force: bool,
    browser: str,
    debug: bool,
    deadline: Deadline,
    driver_factory: DriverFactory,
) -> api.Result:
    """The `login` command. Returns the envelope data; raises ETradeError on failure."""
    trace = Trace()
    try:
        return _run(headed, force, browser, debug, deadline, driver_factory, trace)
    except DeadlineExceeded:
        failure = LoginFailed(f"timeout after {deadline.seconds:g} s")
    except LoginFailed as error:
        failure = error
    failure.extra["steps"] = list(trace.steps)  # a failure without --debug still says how far it went
    raise failure from None


def _run(headed, force, browser, debug, deadline, driver_factory, trace) -> api.Result:
    if not force:
        renewed = _renew_first(deadline)
        if renewed is not None:
            return _result("renew", renewed, [])
    username, password = web_credential()
    request_token, request_secret, url = oauth.get_request_token(deadline)
    secrets.register(url)

    driver: PageDriver | None = None
    warnings: list[str] = []
    try:
        profile = config.ROOT / config.LOGIN_PROFILE_DIR
        try:
            driver = driver_factory(browser, headed, profile, deadline.remaining())
        except ETradeError:
            raise
        except Exception:
            raise LoginFailed(f"browser could not start ({browser})") from None
        try:
            verifier = run_flow(
                driver, url, username, password, headed=headed, deadline=deadline, trace=trace
            )
        except ETradeError:
            if debug:
                _save_debug(driver, trace)
            raise
        except Exception as error:  # a driver or browser error: say the class, never the text
            if debug:
                _save_debug(driver, trace)
            raise LoginFailed(f"browser error ({type(error).__name__})") from None
        secrets.register(verifier)
        try:
            token = oauth.exchange_verifier(request_token, request_secret, verifier, deadline)
        except (ApiError, UsageError) as error:
            raise LoginFailed(f"token exchange failed: {error.reason}") from None
    finally:
        warnings = _cleanup(driver)
    # The token is stored. A web logout failure is only a warning.
    return _result("browser", token, warnings)


def _save_debug(driver: PageDriver, trace: Trace) -> None:
    try:
        driver.save_debug(_debug_folder(), trace)
    except Exception:
        pass  # a debug file must never change the result


def _cleanup(driver: PageDriver | None) -> list[str]:
    """Log out of the web session, then close the browser. Always runs."""
    warnings: list[str] = []
    if driver is None:
        return warnings
    try:
        driver.log_out()
    except Exception:
        warnings.append("web logout failed: the E*TRADE web session may stay open")
    try:
        driver.close()
    except Exception:
        warnings.append("browser close failed")
    return warnings
