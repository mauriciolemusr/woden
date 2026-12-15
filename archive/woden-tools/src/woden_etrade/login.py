"""Automatic E*TRADE login: renew first, then a browser flow (typed, or assist: typed by a human).

This module holds the flow logic and the selector table. It never imports a
browser. The flow talks to a small page driver (see `PageDriver`). Production
uses `browser.PlaywrightDriver`. Tests use a fake driver.

Failure contract: any login failure is a `LoginFailed` (exit 8) with a short
reason that is safe to send to Telegram. The reason never holds a page text, a
URL, a user name, a password or a verifier.

NOTE: this lane had no live E*TRADE run. Every selector and URL below is a
first guess from notes 14 and 22. If a live run fails, fix the table here.
"""

import atexit
import re
import sys
from urllib.parse import urlsplit
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

import keyring

from . import api, clock, config, dpapi_store, oauth, secrets, sms_code, tokens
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
NOT_CODE_FIELD = ":not([name*='otp' i]):not([name*='securityCode' i]):not([name*='passcode' i])"
ERROR_TEXT = r"(invalid|incorrect).{0,40}(user|password|id)|does not match|unable to log"
AUTH_REFUSED_TEXT = r"logon delay or other issue|authentication could not be completed"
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
    # The "Send code" button of the 2FA page. The anchors keep "Resend code" out on purpose:
    # the tool never clicks Resend. It clicks this button one time in a headed run.
    "send_code": [
        ("role:button", r"^send code$"),
        ("css", "button:text-is('Send code'), input[type='submit'][value='Send code' i]"),
        ("css", "input[type='button'][value='Send code' i]"),
    ],
    # The field for the SMS code (page B). It marks a page that can show a typed code. With a code
    # file (see sms_code.py) the tool also types into it.
    "twofa_code": [
        ("css", "input[name*='otp' i], input[name*='securityCode' i], input[name*='passcode' i]"),
        ("label", r"verification code"),
        ("css", "input[placeholder*='6-digit' i]"),
    ],
    # UNPROVEN: first guesses from the page text ("Submit", "Yes, save this device"). No live run
    # has used these two rows. The tool uses them only with a code file. Fix them here.
    "twofa_submit": [
        ("role:button", r"^submit$"),
        ("css", "input[type='submit'][value='Submit' i], input[type='button'][value='Submit' i]"),
        ("css", "button:text-is('Submit')"),
    ],
    "save_device_yes": [
        ("label", r"yes,? save this device"),
        ("role:radio", r"yes,? save this device"),
        ("css", "input[type='radio'][name*='save' i][value^='y' i]"),
    ],
    "accept": [
        ("role:button", r"^accept$"),
        ("css", "input[type='submit'][value='Accept' i], input[type='button'][value='Accept' i]"),
        ("css", "button:has-text('Accept')"),
        ("text", r"^accept$"),
    ],
    # Where the verifier shows. The driver looks here only after the Accept click.
    # Tier a, narrow: the names and ids of an old flow. Any value of the wide format counts.
    "verifier": [
        ("css", "input#verifierCode, input[name='verifier'], input[name='oauth_verifier']"),
    ],
    # Tier a, any text field (not a 2FA code field): only the strict format counts.
    "verifier_input": [
        ("css", "input[type='text'][readonly], textarea[readonly]"),
        ("css", f"input[type='text']{NOT_CODE_FIELD}, input:not([type]){NOT_CODE_FIELD}, textarea"),
    ],
    # The page is busy after the submit: a spinner or a progress element. The driver counts
    # it only with the log on form still shown. The candidates are wide on purpose.
    "busy": [
        ("css", "[role='progressbar']"),
        ("css", "[aria-busy='true']"),
        ("css", "[class*='spinner' i]"),
        ("css", "[class*='loading' i]"),
        ("css", "[class*='loader' i]"),
    ],
    # E*TRADE's refusal page on the authorize URL after a good log on (seen 11/27-11/28: web log
    # on fine, accounts open, every request token refused, Edge 158 and Chromium 151 alike).
    "auth_refused": [
        ("text", AUTH_REFUSED_TEXT),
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
# Assist, human-clicked Accept: the strict format. The E*TRADE verifier has 5 characters.
# A 2FA code (6 digits) or a lower case word is not taken.
HAND_VERIFIER_FORMAT = re.compile(r"^[A-Z0-9]{5}$")
VERIFIER_STRICT = HAND_VERIFIER_FORMAT  # the format of every tier except the narrow input candidates
# Tier c: a strict token that follows one of these words within WORD_WINDOW characters.
VERIFIER_WORDS = re.compile(r"code|verifier|verification", re.IGNORECASE)
STRICT_TOKEN = re.compile(r"(?<![A-Za-z0-9])[A-Z0-9]{5}(?![A-Za-z0-9])")
WORD_WINDOW = 100
BRAND = re.compile(r"E\*TRADE", re.IGNORECASE)  # "TRADE" must never be a token
POLL_SECONDS = 0.5
MAX_UNKNOWN_POLLS = 20  # a page we do not know: wait 10 s, then fail
MAX_RELOGIN_POLLS = 30  # the log on form is still there after submit: wait 15 s, then fail
MAX_ACCEPT_POLLS = 20  # no Accept button on the Accept page: wait 10 s, then fail
MAX_REFUSED_POLLS = 4  # the refusal page on this many polls in a row (2 s): fail with its own reason
AUTH_REFUSED_REASON = (
    "E*TRADE refused the API approval step after a good log on (its page: 'logon delay or other "
    "issue'); the web log on works; a retry later is the only fix"
)
# After a refusal the tool asks E*TRADE's own API key service one read (see `key_service_status`).
# 11/30 live: every call of that service gave HTTP 502 (also with a wrong validator header and from
# a plain HTTP client with 4 cookies) while the approval page refused every key, also a made-up one.
# token_watch reads the start of the reason (REFUSED_MARK): every refusal reason starts the same.
KEY_SERVICE_DOWN_MARK = "E*TRADE's own API key service is failing"
KEY_SERVICE_UP_MARK = "E*TRADE's API key service answers"


def auth_refused_reason(status: int | None) -> str:
    """The reason of a refusal on the approval page. `status` is the HTTP status of E*TRADE's own
    API key service in the same web session, or None when it could not be read."""
    start = "E*TRADE refused the API approval step after a good log on"
    if status is not None and 500 <= status <= 599:
        return (
            f"{start}: {KEY_SERVICE_DOWN_MARK} (HTTP {status} behind its API key and agreement "
            "pages); the web log on works; only E*TRADE can fix it; a retry later is the only fix"
        )
    if status == 200:
        return (
            f"{start}; {KEY_SERVICE_UP_MARK} (HTTP 200), so this is not its outage: the key, the API "
            "agreement or the yearly attestation may need the owner on the E*TRADE site"
        )
    return AUTH_REFUSED_REASON
MAX_VERIFIER_POLLS = 60  # after the Accept click: wait 30 s for the verifier, then fail
MAX_BUSY_SECONDS = 90.0  # busy after the submit (disabled button or spinner): wait this long
BUSY_TOO_LONG = (
    f"login still processing {MAX_BUSY_SECONDS:g} s after submit "
    "(E*TRADE did not answer; bot check?)"
)
WINDOW_HIDDEN = (
    "browser window is not visible on the desktop (start the command from your own PowerShell)"
)
SHOT_EVERY_SECONDS = 10.0  # --debug: one screenshot this often after the submit
MAX_PROGRESS_SHOTS = 10  # with the note and the final screenshot: 12 files at most per run
FORM_STILL_SHOWN = (
    f"login form still shown {MAX_RELOGIN_POLLS * POLL_SECONDS:g} s after submit "
    "(rejected or page changed)"
)
TWOFA_HINT_SENT = (
    "2FA: E*TRADE sent an SMS code to your phone. Type the 6-digit code in the browser window, "
    "keep 'Yes, save this device', then click Submit."
)
TWOFA_HINT_MANUAL = (
    "2FA: in the browser window click 'Send code', type the 6-digit SMS code, "
    "keep 'Yes, save this device', then click Submit."
)
TWOFA_HEADLESS = (
    "2FA needed (SMS code): run `woden-etrade login --headed` one time and type the code in the window"
)
MAX_SEND_CODE_POLLS = 6  # the tool looks for "Send code" on this many 2FA polls (3 s), then stops
SHOT_SKIPPED_CODE = "skipped (2FA code page)"
# The SMS code from a file (an unattended run with WODEN_ETRADE_SMS_CODE_FILE). Every reason of
# this path starts with "2FA": token_watch then stops all retries, so no second SMS is sent.
SMS_CODE_MARGIN_SECONDS = 30.0  # stop the wait for the file this long before the deadline
SMS_SEND_MIN_SECONDS = 90.0  # click "Send code" only with this much time left: else the SMS is wasted
MAX_CODE_FIELD_POLLS = 6  # the code field can show late: look this many times (3 s)
MAX_CODE_PAGE_POLLS = 30  # 2FA polls after the submit (15 s): then the code was not taken
TWOFA_NO_TIME = (
    f"2FA: the run started too late: less than {SMS_SEND_MIN_SECONDS:g} s left before the deadline; "
    "no code sent"
)
TWOFA_STALE_FILE = "2FA: cannot delete the old SMS code file; no code sent"
TWOFA_NO_BUTTON = "2FA: 'Send code' button not found (page changed?); no code sent"
TWOFA_NO_CODE = "2FA: no SMS code arrived in the code file before the deadline"
TWOFA_FILE_ERROR = "2FA: the SMS code file cannot be read or deleted"
TWOFA_NO_FIELD = "2FA: SMS code field not found (page changed?)"
TWOFA_NO_SUBMIT = "2FA: 'Submit' button not found on the code page (page changed?)"
TWOFA_STILL_SHOWN = (
    f"2FA: the code page is still shown {MAX_CODE_PAGE_POLLS * POLL_SECONDS:g} s after the code "
    "submit (code refused or page changed); no second try"
)
SAVE_DEVICE_NOT_FOUND = "the 'save this device' choice was not found: E*TRADE's own choice was left"
ASSIST_HINT = "assist: log on by hand in the browser window; do not close it"
ASSIST_CLOSED = "assist: the browser window was closed"
VERIFIER_POLLS = 4  # human-clicked Accept: the same verifier on this many polls in a row (2 s)
# Assist trace: the selector keys whose candidates are counted (visible matches, numbers only).
COUNT_KEYS = (
    "username",
    "password",
    "submit",
    "login_error",
    "twofa",
    "send_code",
    "accept",
    "logout",
)


def assist_timeout_reason(timeout: float) -> str:
    return f"assist: no verifier before the timeout of {timeout:g} s"


def twofa_timeout_reason(timeout: float) -> str:
    return f"2FA: SMS code not entered in the browser window before the timeout of {timeout:g} s"

# page states
LOGIN = "login"  # a log on form is shown
BAD_LOGIN = "bad_login"  # the log on form shows an error
TWOFA = "twofa"  # a second factor is asked
ACCEPT = "accept"  # the authorize page, Accept is the next step
VERIFIER = "verifier"  # the verifier is shown
UNKNOWN = "unknown"  # a page the driver does not know (or still loading)
AUTH_REFUSED = "auth_refused"  # E*TRADE's "logon delay or other issue" page on the authorize URL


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

    def window_visible(self) -> bool:
        """Headed only: show the browser window and say if it is visible on the desktop."""

    def click_send_code(self, before_click: Callable[[], None] | None = None) -> bool:
        """Click the "Send code" button of the 2FA page. False if there is none. Never clicks
        "Resend code". The flow calls it one time at most in a run. `before_click` runs after
        the button is found and before the click; if it raises, there is no click."""

    def type_sms_code(self, code: str) -> bool:
        """Code file only. Type the code with real key events. False if there is no code field."""

    def keep_device_saved(self) -> bool:
        """Code file only. Make "save this device" yes (leave a yes). False if not found."""

    def submit_sms_code(self) -> bool:
        """Code file only. Click Submit of the code page one time. False if there is none."""

    def code_field_visible(self) -> bool:
        """True if the 2FA page shows the field for the SMS code (a typed code can show)."""

    def busy(self) -> bool:
        """Only after the submit: the log on form is still shown AND the submit control is
        disabled (`aria-disabled`, `aria-busy`) or a `busy` candidate is visible."""

    def type_credentials(self, username: str, password: str) -> None:
        """Type both values with real key events. Raise LoginFailed if no form."""

    def submit(self) -> None:
        """Click the log on button (or press Enter)."""

    def click_accept(self) -> bool:
        """Click Accept. False if there is no Accept button."""

    def key_service_status(self) -> int | None:
        """Only after a refusal on the approval page: the HTTP status of E*TRADE's own API key
        service for this web session. One read; the page does not change. None if not known."""

    def read_verifier(self) -> str | None:
        """The text of the verifier, or None."""

    def log_out(self) -> None:
        """End the E*TRADE web session. Raise if it cannot."""

    def save_progress(self, folder: Path, seconds: int) -> None:
        """--debug: save `<stamp>-s<NN>.png`, NN = seconds after the submit. Does nothing
        after Accept. Never called in assist mode."""

    def save_debug(self, folder: Path, trace: "Trace") -> None:
        """Save the debug note. Save a screenshot only while `accept_clicked` is False,
        `trace.code_page` is False and never in assist mode (`trace.assist`)."""

    def close(self) -> None:
        """Close the browser and every process it started. Must not raise."""


class AssistDriver(PageDriver, Protocol):
    """What the assist flow needs on top of `PageDriver`. It never types or submits."""

    def window_closed(self) -> bool:
        """True if the human closed the browser window."""

    def where(self) -> str:
        """The URL host and path of the page. Never the query string, never a fragment."""

    def count_matches(self) -> dict[str, list[int]]:
        """For each key in COUNT_KEYS: the number of visible matches of each table candidate."""


DriverFactory = Callable[[str, str, Path, float], PageDriver]  # (browser, mode, profile, timeout)

# Modes of a browser run. "auto" is not a run mode: it means headless, then hidden (see `_plan`).
HEADED, HEADLESS, HIDDEN, AUTO = "headed", "headless", "hidden", "auto"
MODE_CHOICES = (HEADLESS, HIDDEN, AUTO)
MAX_ERROR_TEXT = 160
URL_IN_TEXT = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://[^\s'\"<>)\]]+")


def _cut_url(match: re.Match) -> str:
    """A URL in an error text: scheme, host and path only. No user info, query or fragment."""
    parts = urlsplit(match.group(0))
    return f"{parts.scheme}://{parts.hostname or ''}{f':{parts.port}' if parts.port else ''}{parts.path}"


def safe_error_text(error: BaseException) -> str:
    """`Class: message` for a browser error. Safe to print: the first line of the message only,
    every URL cut to scheme, host and path, every registered secret scrubbed, white space
    collapsed, at most MAX_ERROR_TEXT characters of message."""
    lines = str(error).splitlines()
    text = URL_IN_TEXT.sub(_cut_url, lines[0] if lines else "")
    text = " ".join(secrets.scrub(text).split())[:MAX_ERROR_TEXT].rstrip()
    return f"{type(error).__name__}: {text}" if text else type(error).__name__


class NavigationFailed(Exception):
    """The first navigation of a run raised a browser or network error. Nothing was typed.
    `error` is the original exception. The `login` command may try one more mode."""

    def __init__(self, error: Exception) -> None:
        super().__init__(type(error).__name__)
        self.error = error


def _first_open(driver: PageDriver, url: str, trace: "Trace") -> None:
    try:
        driver.open(url)
    except ETradeError:
        raise
    except Exception as error:
        raise NavigationFailed(error) from None
    trace.step("opened")


class Trace:
    """Facts about a run: the steps that ran and the last page states. No page text."""

    MAX_STATES = 10
    MAX_CHANGES = 30

    def __init__(self, assist: bool = False) -> None:
        self.assist = assist
        self.modes: list[str] = []  # the mode of each browser start, first to last
        self.steps: list[str] = []
        self.states: list[str] = []
        self.changes: list[tuple[str, str]] = []  # assist: (state, host + path) per change
        self.dropped = 0  # changes that fell off the front of `changes`
        self.counts: dict[str, dict[str, list[int]]] = {}  # assist: "login" / "accept" -> counts
        self.busy_seconds = 0.0  # time the page was busy after the submit
        self.code_page = False  # the SMS code page is (or was) shown: no screenshot of it
        self.sms_run = False  # code file only: the run met 2FA, so no failure may be retried
        self.warnings: list[str] = []  # warnings of the flow, for the result
        self.failed = False  # the run failed (set before the debug note is saved)
        self.structure: list[str] = []  # note lines: the page shape after Accept, no content

    def step(self, name: str) -> None:
        if name not in self.steps:
            self.steps.append(name)

    def started(self, mode: str) -> None:
        """A browser started in `mode`. A second start (the fallback) is a new step name."""
        self.modes.append(mode)
        self.step("browser_started" if len(self.modes) == 1 else "browser_restarted")

    def seen(self, state: str) -> None:
        if not self.states or self.states[-1] != state:  # one entry per change
            self.states.append(state)
            del self.states[: -self.MAX_STATES]

    def moved(self, state: str, where: str) -> None:
        """Assist: record a change of state or of page (host and path only)."""
        entry = (state, where)
        if not self.changes or self.changes[-1] != entry:
            self.changes.append(entry)
            if len(self.changes) > self.MAX_CHANGES:
                del self.changes[0]
                self.dropped += 1


def screenshot_status(trace: Trace, accept_clicked: bool) -> str:
    """The `screenshot:` value of the debug note. The drivers take a screenshot only on "saved"."""
    if trace.assist:
        return "skipped (assist)"
    if trace.code_page:
        return SHOT_SKIPPED_CODE
    if accept_clicked:
        return "skipped (after Accept)"
    return "saved" if "opened" in trace.steps else "skipped (before the page opened)"


def debug_note(
    host: str, title: str, trace: Trace, matched: dict[str, tuple[str, str]], screenshot: str
) -> str:
    """The text of the debug note. Facts only: `matched` holds table entries, never page text.

    In assist mode the human types in the window, so the title is left out too.
    """
    lines = [f"host: {host}", f"mode: {', '.join(trace.modes) or '-'}"]
    if not trace.assist:
        lines.append(f"title: {secrets.scrub(' '.join(title.split()))}")
    lines += [
        f"screenshot: {screenshot}",
        f"states: {', '.join(trace.states) or '-'}",
        f"steps: {', '.join(trace.steps) or '-'}",
    ]
    if trace.busy_seconds:
        lines.append(f"busy seconds: {trace.busy_seconds:.1f}")
    lines += [f"matched {key}: {kind} {value}" for key, (kind, value) in matched.items()]
    lines += trace.structure
    if trace.assist:
        lines += _assist_lines(trace)
    return "\n".join(lines) + "\n"


def _assist_lines(trace: Trace) -> list[str]:
    """Assist facts: state changes with host and path, and candidate match counts (numbers only)."""
    lines = []
    if trace.dropped:
        lines.append(f"changes dropped: {trace.dropped}")
    for number, (state, where) in enumerate(trace.changes, 1):
        lines.append(f"change {number}: {state} {secrets.scrub(where)}")
    for moment in ("login", "accept"):
        counts = trace.counts.get(moment)
        if counts is None:
            continue
        for key in COUNT_KEYS:
            table = SELECTORS[key]
            numbers = counts.get(key, [])
            pairs = [f"{kind} {value}={n}" for (kind, value), n in zip(table, numbers)]
            lines.append(f"count at {moment} {key}: {' | '.join(pairs) or '-'}")
    return lines


# ---- the flow --------------------------------------------------------------


def pick_one(values) -> str | None:
    """The value, if there is exactly one distinct value. Otherwise None."""
    distinct = set(values)
    return next(iter(distinct)) if len(distinct) == 1 else None


def tokens_in_text(text: str) -> list[str]:
    """Tier c: strict tokens that follow a word like code, verifier or verification within
    WORD_WINDOW characters. "E*TRADE" is removed first."""
    text = BRAND.sub(" ", text)
    found: list[str] = []
    for word in VERIFIER_WORDS.finditer(text):
        found += STRICT_TOKEN.findall(text[word.end() : word.end() + WORD_WINDOW])
    return found


def shape_of(text: str) -> str:
    """A letter is `A`, a digit is `9`, any other character is `-`. At most 12 characters."""
    return "".join("A" if c.isalpha() else "9" if c.isdigit() else "-" for c in text[:12])


def structure_line(tag: str, ident: str, name: str, css: str, length: int, shape: str) -> str:
    """One note line about one element: names and a length, never its text or value."""

    def cut(value: str) -> str:
        return " ".join((value or "").split())[:40]

    line = f"element: {cut(tag)} id={cut(ident)} name={cut(name)} class={cut(css)} length={length} shape={shape[:12]}"
    return secrets.scrub(line)


def valid_verifier(value: str | None) -> str:
    text = (value or "").strip()
    if not VERIFIER_FORMAT.fullmatch(text):
        raise LoginFailed("verifier not found on page")
    return text


def _fail_on_deadline(timeout: float, waiting_2fa: bool) -> LoginFailed:
    if waiting_2fa:
        return LoginFailed(twofa_timeout_reason(timeout))
    return LoginFailed(f"timeout after {timeout:g} s")


class _SmsCodeStep:
    """The second factor of one unattended run with a code file: at most one "Send code" click,
    one code and one submit. The code goes only to the driver: no trace, reason or file holds it.
    The send log (see sms_code.py) allows at most 2 clicks in 24 hours, across runs."""

    def __init__(self, driver: PageDriver, code_file: Path, deadline: Deadline, trace: Trace) -> None:
        self.driver, self.code_file, self.deadline, self.trace = driver, code_file, deadline, trace
        self.submitted = False
        self.polls = 0  # before the submit: no button found; after it: a 2FA page still shows

    def on_twofa_page(self) -> bool:
        """One poll of a 2FA page. True on the poll that submitted the code."""
        self.trace.sms_run = True
        if self.submitted:  # the same page or a second 2FA page: wait a little, never try again
            self.polls += 1
            if self.polls > MAX_CODE_PAGE_POLLS:
                raise LoginFailed(TWOFA_STILL_SHOWN)
            return False
        if self.deadline.remaining() < SMS_SEND_MIN_SECONDS:
            raise LoginFailed(TWOFA_NO_TIME)
        try:
            sms_code.discard(self.code_file)  # a file from before the SMS cannot hold its code
        except OSError:
            raise LoginFailed(TWOFA_STALE_FILE) from None
        if not self.driver.click_send_code(before_click=self._log_send):
            self.polls += 1
            if self.polls >= MAX_SEND_CODE_POLLS:
                raise LoginFailed(TWOFA_NO_BUTTON)
            return False
        self.trace.code_page = True  # no more screenshots
        self.trace.step("send_code_clicked")
        self._enter(self._wait())
        self.submitted, self.polls = True, 0
        return True

    def _log_send(self) -> None:
        """The button is there and the click is next: the log gets the send first."""
        try:
            sms_code.record_send(sms_code.send_log_path())
        except sms_code.SendLogError as error:
            raise LoginFailed(f"2FA: {error}; no code sent") from None

    def _wait(self) -> str:
        """The code from the file. A bad file fails at once: there is no second read."""
        self.trace.step("sms_code_wait")
        while self.deadline.remaining() > SMS_CODE_MARGIN_SECONDS:
            try:
                code = sms_code.take(self.code_file)
            except sms_code.SmsCodeError as error:
                raise LoginFailed(f"2FA: {error}") from None
            except OSError:
                raise LoginFailed(TWOFA_FILE_ERROR) from None
            if code is not None:
                secrets.register(code)  # `scrub` removes it from any later text
                return code
            self.deadline.sleep(POLL_SECONDS)
        raise LoginFailed(TWOFA_NO_CODE)

    def _enter(self, code: str) -> None:
        for _ in range(MAX_CODE_FIELD_POLLS):
            if self.driver.type_sms_code(code):
                break
            self.deadline.sleep(POLL_SECONDS)
        else:
            raise LoginFailed(TWOFA_NO_FIELD)
        self.trace.step("sms_code_typed")
        if not self.driver.keep_device_saved():
            self.trace.step("save_device_not_found")
            self.trace.warnings.append(SAVE_DEVICE_NOT_FOUND)
        if not self.driver.submit_sms_code():
            raise LoginFailed(TWOFA_NO_SUBMIT)
        self.trace.step("sms_code_submitted")


def run_flow(
    driver: PageDriver,
    authorize_url: str,
    username: str,
    password: str,
    *,
    headed: bool,
    deadline: Deadline,
    trace: Trace | None = None,
    debug_folder: Path | None = None,
    code_file: Path | None = None,
) -> str:
    """Drive the page from the authorize URL to the verifier. Return the verifier.

    Without `code_file` the tool never types the SMS code and never clicks Submit on the code
    page: an unattended run fails at the 2FA page; a headed run clicks "Send code" one time and
    the human does the rest. With `code_file` an unattended run does the 2FA step itself, one
    time (see `_SmsCodeStep`). A headed run ignores `code_file`.
    The credential is typed and submitted at most one time. A login error counts
    only after the submit, and only when it shows on 2 polls in a row. If an error
    candidate was visible before the submit (static text), it never counts that way:
    only the slow "form still shown" path can fail.

    After the submit the page can be busy (the form is still shown, the submit control
    is disabled or a spinner shows). Busy time waits up to MAX_BUSY_SECONDS and does not
    count for the "form still shown" limit. With `debug_folder`, one screenshot is
    requested each SHOT_EVERY_SECONDS between the submit and Accept.
    """
    trace = trace if trace is not None else Trace()
    timeout = deadline.seconds
    submitted = accepted = hinted = error_before = False
    relogin = bad_polls = unknown = accept_polls = accept_missing = shots = refused = 0
    waiting_2fa = was_busy = send_clicked = False
    twofa_polls = 0
    submit_at = last_poll = 0.0
    busy_total = 0.0
    sms = None if headed or code_file is None else _SmsCodeStep(driver, code_file, deadline, trace)
    _first_open(driver, authorize_url, trace)
    while True:
        try:
            deadline.check()
        except DeadlineExceeded:
            raise _fail_on_deadline(timeout, waiting_2fa) from None
        now = clock.monotonic()
        if was_busy:
            busy_total += now - last_poll  # the page was busy since the last poll
            trace.busy_seconds = busy_total
        last_poll, was_busy = now, False
        state = driver.state()
        trace.seen(state)
        waiting_2fa = state == TWOFA and sms is None  # picks the timeout reason of a headed run
        if state == TWOFA and not trace.code_page and driver.code_field_visible():
            trace.code_page = True  # a typed code can show: no more screenshots
        if state == VERIFIER and not accepted:
            state = UNKNOWN  # a text field on an earlier page can look like a verifier
        if state != BAD_LOGIN:
            bad_polls = 0
        refused = refused + 1 if state == AUTH_REFUSED else 0
        if state == VERIFIER:
            return valid_verifier(driver.read_verifier())
        due = SHOT_EVERY_SECONDS * (shots + 1)
        if (
            debug_folder is not None
            and submitted
            and not accepted
            and not trace.code_page
            and shots < MAX_PROGRESS_SHOTS
            and now - submit_at >= due
        ):
            shots += 1
            try:
                driver.save_progress(debug_folder, int(now - submit_at))
            except Exception:
                pass  # a debug file must never change the result
        if state in (LOGIN, BAD_LOGIN):
            if not submitted:  # an error shown before the submit is not an error
                if state == BAD_LOGIN:
                    error_before = True  # static text: BAD_LOGIN cannot prove a rejection later
                    trace.step("error_text_before_submit")
                driver.type_credentials(username, password)
                trace.step("typed")
                driver.submit()
                submitted = True
                submit_at = clock.monotonic()
                trace.step("submitted")
            elif driver.busy():  # E*TRADE is processing: wait, never submit again
                was_busy, bad_polls = True, 0
                trace.step("busy_seen")
                if busy_total >= MAX_BUSY_SECONDS:
                    raise LoginFailed(BUSY_TOO_LONG)
            else:  # only time with the form shown and not busy counts here
                relogin += 1
                bad_polls += 1 if state == BAD_LOGIN and not error_before else 0
                if bad_polls >= 2:
                    raise LoginFailed("E*TRADE rejected the username or password")
                if relogin > MAX_RELOGIN_POLLS:
                    raise LoginFailed(FORM_STILL_SHOWN)
        elif state == TWOFA and sms is not None:
            trace.step("twofa_seen")
            if sms.on_twofa_page():
                unknown = 0  # the pages after the code get their own wait
        elif state == TWOFA:
            trace.step("twofa_seen")
            if not headed:
                raise LoginFailed(TWOFA_HEADLESS)  # nobody can type the SMS code: send none
            twofa_polls += 1
            if not send_clicked and twofa_polls <= MAX_SEND_CODE_POLLS and not trace.code_page:
                if driver.click_send_code():  # one time in the run; the human types the code
                    send_clicked = trace.code_page = True
                    trace.step("send_code_clicked")
            if not hinted:
                sys.stderr.write((TWOFA_HINT_SENT if send_clicked else TWOFA_HINT_MANUAL) + "\n")
                sys.stderr.flush()
                hinted = True
        elif state == AUTH_REFUSED:
            if refused == 1:
                trace.step("auth_refused_seen")
            if refused >= MAX_REFUSED_POLLS:
                raise LoginFailed(auth_refused_reason(_key_service_status(driver, trace)))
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
                if accept_polls > MAX_VERIFIER_POLLS:
                    raise LoginFailed("verifier not found on page")
        else:
            unknown += 1
            if accepted and unknown > MAX_VERIFIER_POLLS:
                raise LoginFailed("verifier not found on page")
            if not accepted and unknown > MAX_UNKNOWN_POLLS:
                if submitted:
                    raise LoginFailed("page after login not recognised (page changed?)")
                raise LoginFailed("login form not found (page changed?)")
        try:
            deadline.sleep(POLL_SECONDS)
        except DeadlineExceeded:
            raise _fail_on_deadline(timeout, waiting_2fa) from None


def _key_service_status(driver: PageDriver, trace: Trace) -> int | None:
    """Ask the driver one time why the approval page refused. A failed read is "not known": it
    never changes the result of the run. The step name holds the status, for the failure report."""
    try:
        status = driver.key_service_status()
    except Exception:
        status = None
    status = status if isinstance(status, int) and not isinstance(status, bool) else None
    trace.step(f"key_service_{status if status is not None else 'unknown'}")
    return status


def _assist_look(driver: AssistDriver, trace: Trace) -> tuple[str, str]:
    """One poll: the state and the page place. A closed window ends the run, with no hang."""
    if driver.window_closed():
        raise LoginFailed(ASSIST_CLOSED)
    try:
        state = driver.state()
        where = driver.where()
        _count_once(driver, trace, state)
    except ETradeError:
        raise
    except Exception:
        if driver.window_closed():  # the window went away during the poll
            raise LoginFailed(ASSIST_CLOSED) from None
        raise
    return state, where


def _count_once(driver: AssistDriver, trace: Trace, state: str) -> None:
    """Count the visible matches of each candidate the first time the page is LOGIN and ACCEPT."""
    moment = "login" if state in (LOGIN, BAD_LOGIN) else "accept" if state == ACCEPT else None
    if moment is not None and moment not in trace.counts:
        try:
            trace.counts[moment] = driver.count_matches()
        except Exception:
            pass  # a page that is moving: try again on the next poll


def run_assist_flow(
    driver: AssistDriver,
    authorize_url: str,
    *,
    deadline: Deadline,
    trace: Trace | None = None,
) -> str:
    """Open the authorize page and let the human log on. Return the verifier.

    The flow never types and never submits. LOGIN, BAD_LOGIN, TWOFA and UNKNOWN mean
    "wait for the human". Only the deadline and a closed window fail the run.
    The tool clicks Accept when a button shows. If the human clicks Accept, the flow
    sees that the Accept page came and the log on form went: it then watches for a
    verifier and takes it only when the same value, in the strict `HAND_VERIFIER_FORMAT`,
    shows on `VERIFIER_POLLS` polls in a row. The driver checks TWOFA before VERIFIER
    so a code typed in a 2FA step is never read as a verifier.
    """
    trace = trace if trace is not None else Trace(assist=True)
    timeout = deadline.seconds
    accepted = by_hand = accept_seen = False
    last_value: str | None = None
    streak = 0
    _first_open(driver, authorize_url, trace)
    sys.stderr.write(ASSIST_HINT + "\n")
    sys.stderr.flush()
    while True:
        try:
            deadline.check()
        except DeadlineExceeded:
            raise LoginFailed(assist_timeout_reason(timeout)) from None
        state, where = _assist_look(driver, trace)
        if state == VERIFIER and not (accepted or by_hand):
            state = UNKNOWN  # a text field on an earlier page can look like a verifier
        trace.seen(state)
        trace.moved(state, where)
        if state != VERIFIER:
            last_value, streak = None, 0
        if state == VERIFIER:
            value = (driver.read_verifier() or "").strip()
            if accepted:
                return valid_verifier(value)
            streak = streak + 1 if value == last_value else 1
            last_value = value
            if HAND_VERIFIER_FORMAT.fullmatch(value) and streak >= VERIFIER_POLLS:
                return value
        elif state in (LOGIN, BAD_LOGIN):
            if by_hand:  # the form came back: Accept was not done
                by_hand = accept_seen = driver.accept_clicked = False
        else:
            if state == ACCEPT:
                accept_seen = True
                if not accepted and driver.click_accept():
                    accepted = True
                    by_hand = False
                    driver.accept_clicked = True
                    trace.step("accept_clicked")
            if accept_seen and not accepted and not by_hand:
                by_hand = driver.accept_clicked = True  # the human may click Accept
                trace.step("verifier_watch")
        try:
            deadline.sleep(POLL_SECONDS)
        except DeadlineExceeded:
            raise LoginFailed(assist_timeout_reason(timeout)) from None


# ---- the command -----------------------------------------------------------


_DPAPI_WEB_USER = "ETRADE_WEB_USERNAME"
_DPAPI_WEB_PASS = "ETRADE_WEB_PASSWORD"
WEB_MIRROR_FAILED = (
    "warning: the web credential was not copied to the encrypted store file: "
    "a run without the Credential Manager may use an old copy or find none"
)


def web_credential() -> tuple[str, str]:
    username = password = None
    try:
        credential = keyring.get_credential(config.KEYRING_WEB_SERVICE, None)
        username = getattr(credential, "username", None)
        password = getattr(credential, "password", None)
    except Exception:  # a broken backend must not leak its message
        username = password = None
    if username and password:
        # Mirror into the same-user DPAPI fallback (see dpapi_store.py) so a
        # headless cron subprocess without window-station access still works.
        try:
            dpapi_store.set_value(_DPAPI_WEB_USER, username)
            dpapi_store.set_value(_DPAPI_WEB_PASS, password)
        except dpapi_store.SecretStoreError as error:
            # A mirror only: this run has both values. The reason holds no value.
            sys.stderr.write(f"{WEB_MIRROR_FAILED} ({error.reason})\n")
            sys.stderr.flush()
    else:
        username = dpapi_store.get(_DPAPI_WEB_USER)
        password = dpapi_store.get(_DPAPI_WEB_PASS)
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


def _result(
    method: str, token: tokens.StoredToken, warnings: list[str], mode: str | None = None
) -> api.Result:
    expires = token.expires_at.astimezone(tokens.NY).isoformat(timespec="seconds")
    data = {"method": method, "expiresAt": expires}
    if mode is not None:
        data["mode"] = mode  # the browser mode of the run that logged in
    return api.Result(data, warnings, extra=dict(data))


def _debug_folder() -> Path:
    return config.ROOT / config.LOGIN_DEBUG_DIR


def _plan(mode: str) -> list[str]:
    """The browser modes to try, first to last. Only `auto` has a second try: hidden, after headless."""
    return [HEADLESS, HIDDEN] if mode == AUTO else [mode]


def run(
    *,
    mode: str,
    force: bool,
    browser: str,
    debug: bool,
    deadline: Deadline,
    driver_factory: DriverFactory,
    assist: bool = False,
) -> api.Result:
    """The `login` command. Returns the envelope data; raises ETradeError on failure.

    `mode` is "headed" (also for assist), "headless", "hidden" or "auto" (headless, then one
    try in hidden mode if the first navigation fails).
    """
    trace = Trace(assist=assist)
    code_file = None if assist or mode == HEADED else sms_code.code_file_from_env()
    try:
        return _run(mode, force, browser, debug, deadline, driver_factory, trace, assist, code_file)
    except DeadlineExceeded:
        failure = LoginFailed(f"timeout after {deadline.seconds:g} s")
    except LoginFailed as error:
        failure = error
    except Exception as error:
        if not trace.sms_run:
            raise
        reason = error.reason if isinstance(error, ETradeError) else f"unexpected {type(error).__name__}"
        failure = LoginFailed(reason)
    finally:
        if code_file is not None:  # also after a failure, and a code that came after the wait ended
            _remove_code_file(code_file)
            atexit.register(_remove_code_file, code_file)  # one more try when the process ends
    if trace.sms_run and not failure.reason.startswith("2FA"):
        failure = LoginFailed(f"2FA: {failure.reason}")  # token_watch must not retry: no second SMS
    failure.extra["steps"] = list(trace.steps)  # a failure without --debug still says how far it went
    if trace.modes:
        failure.extra["modes"] = list(trace.modes)  # one entry per browser start
    raise failure from None


def _remove_code_file(path: Path) -> None:
    """Never raises. A file that stays is tried again: at process exit, and at the next run."""
    try:
        sms_code.discard(path)
    except OSError:
        pass


def _run(mode, force, browser, debug, deadline, driver_factory, trace, assist, code_file) -> api.Result:
    if code_file is not None:
        # A file from before this run holds a stale code. If it stays, it is tried again before
        # "Send code": no code is sent while the file stays.
        _remove_code_file(code_file)
    if not force:
        renewed = _renew_first(deadline)
        if renewed is not None:
            return _result("renew", renewed, [])
    # Assist: the human types the credential. The tool never reads it.
    username, password = (None, None) if assist else web_credential()
    request_token, request_secret, url = oauth.get_request_token(deadline)
    secrets.register(url)

    driver: PageDriver | None = None
    warnings: list[str] = []
    logout = True
    try:
        modes = _plan(mode)
        for index, run_mode in enumerate(modes):
            driver = _start(driver_factory, browser, run_mode, deadline, trace)
            try:
                verifier = _drive(
                    driver, run_mode, url, username, password, debug, deadline, trace, assist, code_file
                )
                break
            except NavigationFailed as failed:
                logout = False  # the page never opened: no web session to end
                if index + 1 >= len(modes):
                    raise LoginFailed(f"browser error ({safe_error_text(failed.error)})") from None
                # Nothing was typed in this try. Close it and try the next mode one time.
                trace.step("navigation_failed")
                trace.step(f"fallback_{modes[index + 1]}")
                _cleanup(driver, logout=False)
                driver, logout = None, True
        secrets.register(verifier)
        try:
            token = oauth.exchange_verifier(request_token, request_secret, verifier, deadline)
        except (ApiError, UsageError) as error:
            raise LoginFailed(f"token exchange failed: {error.reason}") from None
    finally:
        warnings = _cleanup(driver, logout=logout)
    # The token is stored. A web logout failure is only a warning.
    method = "assist" if assist else "browser"
    return _result(method, token, trace.warnings + warnings, trace.modes[-1])


def _start(driver_factory, browser: str, run_mode: str, deadline: Deadline, trace: Trace) -> PageDriver:
    profile = config.ROOT / config.LOGIN_PROFILE_DIR
    try:
        driver = driver_factory(browser, run_mode, profile, deadline.remaining())
    except ETradeError:
        raise
    except Exception:
        raise LoginFailed(f"browser could not start ({browser})") from None
    trace.started(run_mode)  # `steps` is never empty after this point
    return driver


def _drive(driver, run_mode, url, username, password, debug, deadline, trace, assist, code_file) -> str:
    """One browser try: the window check (headed), then the flow. Return the verifier."""
    headed = run_mode == HEADED
    try:
        if headed:
            _require_window(driver, trace)
        if assist:
            verifier = run_assist_flow(driver, url, deadline=deadline, trace=trace)
            if debug:
                _save_debug(driver, trace)  # assist keeps a note on success too
            return verifier
        return run_flow(
            driver,
            url,
            username,
            password,
            headed=headed,
            deadline=deadline,
            trace=trace,
            debug_folder=_debug_folder() if debug else None,
            code_file=code_file,
        )
    except ETradeError:
        trace.failed = True
        if debug:
            _save_debug(driver, trace)
        raise
    except NavigationFailed:
        trace.failed = True
        if debug:
            _save_debug(driver, trace)  # a note, no screenshot: the page never opened
        raise
    except Exception as error:  # a driver or browser error: class and a safe text, never a URL query
        trace.failed = True
        if debug:
            _save_debug(driver, trace)
        raise LoginFailed(f"browser error ({safe_error_text(error)})") from None


def _require_window(driver: PageDriver, trace: Trace) -> None:
    """Headed run: stop before E*TRADE opens if the window cannot be seen on the desktop."""
    if not driver.window_visible():
        raise LoginFailed(WINDOW_HIDDEN)
    trace.step("window_visible")


def _save_debug(driver: PageDriver, trace: Trace) -> None:
    try:
        driver.save_debug(_debug_folder(), trace)
    except Exception:
        pass  # a debug file must never change the result


def _cleanup(driver: PageDriver | None, logout: bool = True) -> list[str]:
    """Log out of the web session, then close the browser. Always runs. `logout` is False only
    when the first page never opened (no session can exist)."""
    warnings: list[str] = []
    if driver is None:
        return warnings
    if logout:
        try:
            driver.log_out()
        except Exception:
            warnings.append("web logout failed: the E*TRADE web session may stay open")
    try:
        driver.close()
    except Exception:
        warnings.append("browser close failed")
    return warnings
