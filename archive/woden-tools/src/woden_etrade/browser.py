"""Playwright page driver for the login flow (see login.py for the flow).

One persistent browser context with a dedicated profile folder, so the E*TRADE
"trusted device" cookie survives between runs. The default browser is the
installed Microsoft Edge; no bundled browser is downloaded. Text goes in with
real key events only: E*TRADE rejects input set by script (note 22, 3.2).

`close()` never raises and leaves no process behind: it closes the context,
stops Playwright, then kills any child process that is still alive.
"""

import re
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from . import clock, procs, winwin
from .errors import LoginFailed
from .login import (
    ACCEPT,
    AUTHORIZE_PATH,
    BAD_LOGIN,
    LOGIN,
    LOGOUT_URLS,
    COUNT_KEYS,
    SELECTORS,
    TWOFA,
    UNKNOWN,
    VERIFIER,
    VERIFIER_FORMAT,
    Trace,
    debug_note,
    screenshot_status,
)

ACTION_TIMEOUT_MS = 10_000  # one click, type or navigation
LOGOUT_TIMEOUT_MS = 8_000
LOAD_WAIT_MS = 6_000
# Human-like typing: a random delay per key and a short pause between steps (seconds).
KEY_DELAY_RANGE = (0.060, 0.160)
STEP_PAUSE_RANGE = (0.3, 0.8)  # between the two fields and before the submit click
WINDOW_WAIT_SECONDS = 5.0  # headed: how long to wait for the browser window to show
WINDOW_POLL_SECONDS = 0.25
# The browser looks like a normal installed browser: no automation switch.
LAUNCH_ARGS = [
    "--no-first-run",
    "--no-default-browser-check",
    "--disable-blink-features=AutomationControlled",
]
HEADED_ARGS = ["--window-position=80,80", "--window-size=1280,900"]
IGNORED_DEFAULT_ARGS = ["--enable-automation"]
# Extra text candidates for the verifier when it is not in an <input>.
VERIFIER_TEXT = ("css", "[id*='verif' i], [class*='verif' i]")


def launch_options(browser: str, headed: bool, profile: Path, timeout: float) -> dict:
    """The options for `launch_persistent_context`. Pure: no browser starts here."""
    options = {
        "user_data_dir": str(profile),
        "headless": not headed,
        "timeout": max(5_000, min(30_000, int(timeout * 1000))),
        "args": LAUNCH_ARGS + (HEADED_ARGS if headed else []),
        "ignore_default_args": list(IGNORED_DEFAULT_ARGS),
    }
    if browser != "chromium":  # "msedge" or "chrome": the installed browser
        options["channel"] = browser
    return options


class PlaywrightDriver:
    def __init__(self, browser: str, headed: bool, profile: Path, timeout: float):
        self._pw = None
        self._context = None
        self._page = None
        self._headed = headed
        self._stamp: str | None = None  # one name stem for the files of this run
        self.accept_clicked = False  # set by the flow; the verifier is only read after it
        self.matched: dict[str, tuple[str, str]] = {}  # selector key -> table entry that matched
        try:
            from playwright.sync_api import sync_playwright

            profile.mkdir(parents=True, exist_ok=True)
            self._pw = sync_playwright().start()
            options = launch_options(browser, headed, profile, timeout)
            self._context = self._pw.chromium.launch_persistent_context(**options)
            self._context.set_default_timeout(ACTION_TIMEOUT_MS)
            pages = self._context.pages
            self._page = pages[0] if pages else self._context.new_page()
        except Exception:
            self.close()
            raise LoginFailed(
                f"browser could not start ({browser}); check that it is installed"
            ) from None

    # ---- finding things ----------------------------------------------------

    def _roots(self):
        """The page and its frames. The log on form may sit in a frame."""
        page = self._page
        return [page] + [f for f in page.frames if f != page.main_frame]

    @staticmethod
    def _locator(root, kind: str, value: str):
        if kind == "css":
            return root.locator(value)
        pattern = re.compile(value, re.IGNORECASE)
        if kind == "label":
            return root.get_by_label(pattern)
        if kind == "text":
            return root.get_by_text(pattern)
        if kind.startswith("role:"):
            return root.get_by_role(kind[5:], name=pattern)
        raise ValueError(f"unknown selector kind {kind}")

    def _visible(self, key: str):
        """The first visible element of the first candidate that has one. No waiting."""
        for kind, value in SELECTORS[key]:
            for root in self._roots():
                try:
                    element = self._locator(root, kind, value).first
                    if element.is_visible():
                        self.matched[key] = (kind, value)  # a table entry, never page text
                        return element
                except Exception:
                    continue
        return None

    def _verifier_values(self) -> list[str]:
        values: list[str] = []
        for kind, value in SELECTORS["verifier"] + [VERIFIER_TEXT]:
            for root in self._roots():
                try:
                    for element in self._locator(root, kind, value).all()[:10]:
                        if not element.is_visible():
                            continue
                        try:
                            text = element.input_value(timeout=500)
                        except Exception:
                            text = element.inner_text(timeout=500)
                        text = (text or "").strip()
                        if VERIFIER_FORMAT.fullmatch(text):
                            values.append(text)
                            self.matched["verifier"] = (kind, value)
                except Exception:
                    continue
        return values

    # ---- the PageDriver interface -----------------------------------------

    def open(self, url: str) -> None:
        self._page.goto(url, wait_until="domcontentloaded", timeout=ACTION_TIMEOUT_MS)

    def state(self) -> str:
        if self._visible("password"):  # a form wins over anything else on the page
            return BAD_LOGIN if self._visible("login_error") else LOGIN
        if self._visible("accept"):
            return ACCEPT
        if self._visible("twofa"):
            return TWOFA
        # The verifier candidates are wide (any text field). Look only after Accept.
        if self.accept_clicked and self._verifier_values():
            return VERIFIER
        if AUTHORIZE_PATH.search(urlsplit(self._page.url).path):
            return ACCEPT  # the authorize page without a known Accept button
        return UNKNOWN

    def window_visible(self) -> bool:
        """Headed: force the window to show, then check it. Not Windows or headless: True."""
        if not self._headed or not winwin.available():
            return True
        waited = 0.0
        while True:
            pids = {pid for pid, _name in procs.descendants()}
            winwin.force_show(pids)
            if winwin.any_shown(pids):
                return True
            if waited >= WINDOW_WAIT_SECONDS:
                return False
            clock.sleep(WINDOW_POLL_SECONDS)
            waited += WINDOW_POLL_SECONDS

    def raise_window(self) -> None:
        """Headed: show the window above the others again. No click, no key."""
        if not self._headed or not winwin.available():
            return
        winwin.force_show({pid for pid, _name in procs.descendants()})

    def click_send_code(self) -> bool:
        """Click "Send code" (never "Resend code": the table anchors the name). False if none."""
        button = self._visible("send_code")
        if button is None:
            return False
        button.click()
        self._wait_load()
        return True

    def code_field_visible(self) -> bool:
        return self._visible("twofa_code") is not None

    def busy(self) -> bool:
        """The log on form is still shown AND (the submit control is disabled or busy, or a
        spinner candidate is visible)."""
        if self._visible("password") is None:
            return False
        button = self._visible("submit")
        if button is not None:
            try:
                if button.is_disabled():
                    return True
                if "true" in (
                    (button.get_attribute("aria-disabled", timeout=500) or "").lower(),
                    (button.get_attribute("aria-busy", timeout=500) or "").lower(),
                ):
                    return True
            except Exception:
                pass
        return self._visible("busy") is not None

    @staticmethod
    def _pause() -> None:
        clock.sleep(clock.uniform(*STEP_PAUSE_RANGE))

    @staticmethod
    def _type_text(field, text: str) -> None:
        """Real key events, one key at a time, with a random delay after each key."""
        for key in text:
            field.press_sequentially(key, delay=0)
            clock.sleep(clock.uniform(*KEY_DELAY_RANGE))

    def type_credentials(self, username: str, password: str) -> None:
        user, secret = self._visible("username"), self._visible("password")
        if user is None or secret is None:
            raise LoginFailed("login form not found (page changed?)")
        for number, (field, text) in enumerate(((user, username), (secret, password))):
            if number:
                self._pause()  # between the two fields
            field.click()
            field.press("Control+A")
            field.press("Delete")
            self._type_text(field, text)

    def submit(self) -> None:
        self._pause()  # a short pause before the click
        button = self._visible("submit")
        if button is not None:
            button.click()
        else:
            secret = self._visible("password")
            if secret is None:
                raise LoginFailed("login form not found (page changed?)")
            secret.press("Enter")
        self._wait_load()

    def click_accept(self) -> bool:
        button = self._visible("accept")
        if button is None:
            return False
        button.click()
        self._wait_load()
        return True

    def read_verifier(self) -> str | None:
        values = self._verifier_values()
        return values[0] if values else None

    # ---- assist mode (the human types; none of these types or submits) -------

    def window_closed(self) -> bool:
        """True if the human closed the window (the page or the whole browser)."""
        if self._page is None or self._context is None:
            return True
        try:
            if not self._page.is_closed():
                return False
            # The human closed the tab but another one lives: follow it.
            alive = [p for p in self._context.pages if not p.is_closed()]
            if alive:
                self._page = alive[-1]
            return not alive
        except Exception:
            return True  # the browser is gone

    def where(self) -> str:
        """URL host and path. Never the query string, never a fragment."""
        parts = urlsplit(self._page.url)
        return f"{parts.hostname or ''}{parts.path}"[:200]

    def count_matches(self) -> dict[str, list[int]]:
        """Visible matches per table candidate, for COUNT_KEYS. Numbers only."""
        counts: dict[str, list[int]] = {}
        for key in COUNT_KEYS:
            row = []
            for kind, value in SELECTORS[key]:
                total = 0
                for root in self._roots():
                    try:
                        found = self._locator(root, kind, value).all()[:20]
                        total += sum(1 for element in found if element.is_visible())
                    except Exception:
                        continue
                row.append(total)
            counts[key] = row
        return counts

    def log_out(self) -> None:
        if self._page is None or self._page.is_closed():
            raise RuntimeError("no page")
        link = self._visible("logout")
        if link is not None:
            link.click(timeout=LOGOUT_TIMEOUT_MS)
            self._wait_load()
            return
        for url in LOGOUT_URLS:
            reply = self._page.goto(url, wait_until="domcontentloaded", timeout=LOGOUT_TIMEOUT_MS)
            if reply is not None and reply.ok:
                return
        raise RuntimeError("no logout link or URL worked")

    def _run_stamp(self) -> str:
        if getattr(self, "_stamp", None) is None:
            self._stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        return self._stamp

    def save_progress(self, folder: Path, seconds: int) -> None:
        """A screenshot `<stamp>-s<NN>.png`, NN = seconds after the submit. None after Accept
        (the verifier may show). The page can show the typed user name."""
        if self.accept_clicked or self._page is None:
            return
        folder.mkdir(parents=True, exist_ok=True)
        self._page.screenshot(path=str(folder / f"{self._run_stamp()}-s{seconds:02d}.png"))

    def save_debug(self, folder: Path, trace: Trace) -> None:
        """Debug note plus a screenshot. No screenshot after Accept (the verifier may show),
        none on the SMS code page (a typed code may show) and none in assist mode (the human
        types the credential in the window). Never HTML."""
        folder.mkdir(parents=True, exist_ok=True)
        stamp = self._run_stamp()
        host = urlsplit(self._page.url).hostname or "?"
        shot = screenshot_status(trace, self.accept_clicked)
        title = "" if trace.assist else self._page.title()  # no page text in assist mode
        note = debug_note(host, title, trace, self.matched, shot)
        (folder / f"{stamp}.txt").write_text(note, encoding="utf-8")
        if shot == "saved":
            self._page.screenshot(path=str(folder / f"{stamp}.png"))

    def close(self) -> None:
        for step in (
            getattr(self._context, "close", None),
            getattr(self._pw, "stop", None),
        ):
            if step is not None:
                try:
                    step()
                except Exception:
                    pass
        self._context = self._pw = self._page = None
        try:
            procs.kill_descendants()  # a browser helper that survived the close
        except Exception:
            pass

    # ---- helpers -----------------------------------------------------------

    def _wait_load(self) -> None:
        try:
            self._page.wait_for_load_state("domcontentloaded", timeout=LOAD_WAIT_MS)
        except Exception:
            pass


def make_driver(browser: str, headed: bool, profile: Path, timeout: float) -> PlaywrightDriver:
    return PlaywrightDriver(browser, headed, profile, timeout)
