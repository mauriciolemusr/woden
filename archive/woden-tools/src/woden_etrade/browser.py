"""Playwright page driver for the login flow (see login.py for the flow).

One persistent browser context with a dedicated profile folder, so the E*TRADE
"trusted device" cookie survives between runs. The default browser is the
installed Microsoft Edge; no bundled browser is downloaded. Text goes in with
real key events only: E*TRADE rejects input set by script (note 22, 3.2).

`close()` never raises and leaves no process behind: it closes the context,
stops Playwright, then kills any child process that is still alive.
"""

import re
import threading
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from . import clock, procs, winwin
from .errors import LoginFailed
from .login import (
    ACCEPT,
    AUTH_REFUSED,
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
    VERIFIER_STRICT,
    Trace,
    debug_note,
    pick_one,
    screenshot_status,
    shape_of,
    structure_line,
    tokens_in_text,
)

ACTION_TIMEOUT_MS = 10_000  # one click, type or navigation
# After a refusal on the approval page (see `key_service_status`): two reads E*TRADE's own API key
# and agreement pages make for the logged-on user. The first gives the validator value those pages
# send; the second is the key service itself.
USERINFO_URL = "https://us.etrade.com/etx/hw/userinfo.json"
KEY_SERVICE_URL = "https://us.etrade.com/phx/apiAuditProfile/survey"
KEY_SERVICE_TIMEOUT_MS = 8_000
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
# Hidden mode: a normal headed window, off every monitor, then hidden with win32. The extra
# switches keep a hidden window working like a shown one (no occlusion or background throttling).
HIDDEN_ARGS = [
    "--window-position=-32000,-32000",
    "--window-size=1280,900",
    "--disable-features=CalculateNativeWinOcclusion",
    "--disable-backgrounding-occluded-windows",
    "--disable-renderer-backgrounding",
    "--disable-background-timer-throttling",
]
HIDE_POLL_SECONDS = 0.02  # while the browser starts: how often a new window is hidden
HEADED, HEADLESS, HIDDEN = "headed", "headless", "hidden"
HEADLESS_MARK = "HeadlessChrome"
IGNORED_DEFAULT_ARGS = ["--enable-automation"]
# Tier b of the verifier: a visible element with no child element, outside links, buttons and
# page chrome. Its own text must be the strict token. `all_inner_texts` reads them in one call.
LEAF_TEXT = (
    "body *:visible:not(:has(*)):not(a, button, nav, header, footer, select, label, option, script, style,"
    " a *, button *, nav *, header *, footer *, select *, label *)"
)
# Debug structure dump (after a failed run past Accept): tags to look at. No text is saved.
STRUCTURE_TAGS = (
    "div", "span", "p", "td", "th", "li", "dt", "dd", "h1", "h2", "h3", "h4", "h5", "h6",
    "strong", "b", "em", "i", "code", "pre", "small", "font", "input", "textarea",
)
MAX_STRUCTURE = 60


def clean_user_agent(user_agent: str) -> str:
    """The user agent of a headed browser: the same string with no "Headless" mark."""
    return user_agent.replace(HEADLESS_MARK, "Chrome")


def launch_options(
    browser: str, mode: str, profile: Path, timeout: float, user_agent: str | None = None
) -> dict:
    """The options for `launch_persistent_context`. Pure: no browser starts here.

    `mode` is "headed", "headless" or "hidden" (a headed window, off screen and hidden). Headless
    gets `user_agent` (see `clean_user_agent`) so it does not announce itself.
    """
    if mode == HEADED:
        extra = HEADED_ARGS
    elif mode == HIDDEN:
        extra = HIDDEN_ARGS
    else:
        extra = [f"--user-agent={user_agent}"] if user_agent else []
    options = {
        "user_data_dir": str(profile),
        "headless": mode == HEADLESS,
        "timeout": max(5_000, min(30_000, int(timeout * 1000))),
        "args": LAUNCH_ARGS + extra,
        "ignore_default_args": list(IGNORED_DEFAULT_ARGS),
    }
    if browser != "chromium":  # "msedge" or "chrome": the installed browser
        options["channel"] = browser
    return options


def installed_user_agent(pw, browser: str) -> str | None:
    """The user agent this PC's browser sends when it is headed. One short headless start reads
    the real value (so no version is hard-coded) and the "Headless" mark is replaced. None if the
    start fails: the run then goes on with the default user agent."""
    options: dict = {"headless": True, "args": list(LAUNCH_ARGS), "timeout": 20_000}
    if browser != "chromium":
        options["channel"] = browser
    try:
        probe = pw.chromium.launch(**options)
        try:
            session = probe.new_browser_cdp_session()
            return clean_user_agent(session.send("Browser.getVersion")["userAgent"])
        finally:
            probe.close()
    except Exception:
        return None


class _HideWatcher:
    """While the hidden browser starts: hide each new window of our process tree at once, so no
    window shows on the desktop and no taskbar button stays. Best effort; never raises."""

    def __init__(self) -> None:
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                winwin.hide({pid for pid, _name in procs.descendants()})
            except Exception:
                pass
            self._stop.wait(HIDE_POLL_SECONDS)

    def __enter__(self):
        if winwin.available():
            self._thread.start()
        return self

    def __exit__(self, *_exc) -> None:
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join(timeout=2)


class PlaywrightDriver:
    mode = HEADLESS

    def __init__(self, browser: str, mode: str, profile: Path, timeout: float):
        self._pw = None
        self._context = None
        self._page = None
        self.mode = mode
        self._headed = mode == HEADED
        self._stamp: str | None = None  # one name stem for the files of this run
        self.accept_clicked = False  # set by the flow; the verifier is only read after it
        self._found: str | None = None  # the verifier `state()` found on its last poll
        self.matched: dict[str, tuple[str, str]] = {}  # selector key -> table entry that matched
        try:
            from playwright.sync_api import sync_playwright

            profile.mkdir(parents=True, exist_ok=True)
            self._pw = sync_playwright().start()
            agent = installed_user_agent(self._pw, browser) if mode == HEADLESS else None
            options = launch_options(browser, mode, profile, timeout, agent)
            if mode == HIDDEN:
                with _HideWatcher():
                    self._context = self._pw.chromium.launch_persistent_context(**options)
                    self._hide_windows()
            else:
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

    def _input_values(self, key: str, pattern) -> list[str]:
        """Values of the visible <input> and <textarea> elements of a table key that fit `pattern`."""
        values: list[str] = []
        for kind, value in SELECTORS[key]:
            for root in self._roots():
                try:
                    for element in self._locator(root, kind, value).all()[:10]:
                        if not element.is_visible():
                            continue
                        text = (element.input_value(timeout=500) or "").strip()
                        if pattern.fullmatch(text):
                            values.append(text)
                            self.matched["verifier"] = (kind, value)
                except Exception:
                    continue
        return values

    def _tier_input(self) -> list[str]:
        """Tier a: the narrow name and id candidates (wide format), then any text field (strict)."""
        narrow = self._input_values("verifier", VERIFIER_FORMAT)
        return narrow if pick_one(narrow) else self._input_values("verifier_input", VERIFIER_STRICT)

    def _tier_leaf(self) -> list[str]:
        """Tier b: a visible leaf element whose own text is exactly a strict token."""
        values: list[str] = []
        for root in self._roots():
            try:
                for text in self._locator(root, "css", LEAF_TEXT).all_inner_texts()[:500]:
                    if VERIFIER_STRICT.fullmatch(text.strip()):
                        values.append(text.strip())
                        self.matched["verifier"] = ("tier", "leaf text")
            except Exception:
                continue
        return values

    def _tier_text(self) -> list[str]:
        """Tier c: a strict token after a word like code or verifier in the visible body text."""
        values: list[str] = []
        for root in self._roots():
            try:
                values += tokens_in_text(root.locator("body").inner_text(timeout=1_000))
            except Exception:
                continue
        if values:
            self.matched["verifier"] = ("tier", "body text")
        return values

    def _find_verifier(self) -> str | None:
        """The first tier with exactly one distinct value. None if no tier has one."""
        for tier in (self._tier_input, self._tier_leaf, self._tier_text):
            value = pick_one(tier())
            if value is not None:
                return value
        return None

    def _structure(self) -> list[str]:
        """Debug: what the page is made of after Accept. Tag, id, name, class, the LENGTH of the
        text or value and its shape (A letter, 9 digit, - other). Never a text, never a value."""
        lines: list[str] = []
        for tag in STRUCTURE_TAGS:
            field = tag in ("input", "textarea")
            selector = f"{tag}:visible" if field else f"{tag}:visible:not(:has(*))"
            for root in self._roots():
                try:
                    found = self._locator(root, "css", selector).all()
                except Exception:
                    continue
                for element in found:
                    if len(lines) >= MAX_STRUCTURE:
                        return lines
                    try:
                        text = element.input_value(timeout=500) if field else element.inner_text(timeout=500)
                        text = (text or "").strip()
                        lines.append(
                            structure_line(
                                tag,
                                element.get_attribute("id", timeout=500) or "",
                                element.get_attribute("name", timeout=500) or "",
                                element.get_attribute("class", timeout=500) or "",
                                len(text),
                                shape_of(text),
                            )
                        )
                    except Exception:
                        continue
        return lines

    # ---- the PageDriver interface -----------------------------------------

    def _hide_windows(self) -> None:
        """Hidden mode: hide every browser window of this run. A new window (a popup) is hidden
        at the next call. Never raises. Never raises a window or takes the focus."""
        if self.mode != HIDDEN:
            return
        try:
            winwin.hide({pid for pid, _name in procs.descendants()})
        except Exception:
            pass

    def open(self, url: str) -> None:
        self._hide_windows()
        self._page.goto(url, wait_until="domcontentloaded", timeout=ACTION_TIMEOUT_MS)

    def state(self) -> str:
        self._hide_windows()
        if self._visible("password"):  # a form wins over anything else on the page
            return BAD_LOGIN if self._visible("login_error") else LOGIN
        if self._visible("accept"):
            return ACCEPT
        if self._visible("auth_refused"):
            return AUTH_REFUSED  # before the authorize-path fallback: it shows on that URL
        if self.accept_clicked:
            # After Accept the verifier page can match the 2FA text, so the verifier wins. Only a
            # code field makes it a 2FA page. Anything else is a page we wait on.
            self._found = self._find_verifier()
            if self._found:
                return VERIFIER
            return TWOFA if self._visible("twofa_code") else UNKNOWN
        if self._visible("twofa"):
            return TWOFA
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

    def click_send_code(self, before_click: Callable[[], None] | None = None) -> bool:
        """Click "Send code" (never "Resend code": the table anchors the name). False if none.
        `before_click` runs between the find and the click; if it raises, there is no click."""
        button = self._visible("send_code")
        if button is None:
            return False
        if before_click is not None:
            before_click()
        button.click()
        self._wait_load()
        return True

    def code_field_visible(self) -> bool:
        return self._visible("twofa_code") is not None

    # ---- the SMS code from a file (see login.py). None of these clicks "Resend code" ----

    def type_sms_code(self, code: str) -> bool:
        """Real key events into the code field. No click: the keys focus the field."""
        field = self._visible("twofa_code")
        if field is None:
            return False
        field.press("Control+A")
        field.press("Delete")
        self._type_text(field, code)
        return True

    def keep_device_saved(self) -> bool:
        """Check "Yes, save this device" if it is not checked. False if there is no such choice."""
        choice = self._visible("save_device_yes")
        if choice is None:
            return False
        if not choice.is_checked():
            choice.check()
        return True

    def submit_sms_code(self) -> bool:
        self._pause()  # a short pause before the click
        button = self._visible("twofa_submit")
        if button is None:
            return False
        button.click()
        self._wait_load()
        return True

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
        return getattr(self, "_found", None) or self._find_verifier()

    def key_service_status(self) -> int | None:
        """The HTTP status of E*TRADE's own API key service for this web session: 200 when it
        works, 502 on 11/28-11/30 while the approval page refused. Two GET requests with the
        cookies of the context; no page moves and nothing is written. None when the web session
        gives no validator value (then a status would prove nothing)."""
        request = self._context.request
        reply = request.get(USERINFO_URL, max_redirects=0, timeout=KEY_SERVICE_TIMEOUT_MS)
        if reply.status != 200:
            return None
        token = ((reply.json() or {}).get("data") or {}).get("uaa_validator_token")
        if not token:
            return None
        reply = request.get(
            KEY_SERVICE_URL,
            headers={"stk1": str(token), "content-type": "application/json"},
            max_redirects=0,
            timeout=KEY_SERVICE_TIMEOUT_MS,
        )
        return int(reply.status)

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
            mode = getattr(self, "mode", "")  # a second try (the fallback) must not reuse the name
            self._stamp = datetime.now().strftime("%Y%m%d-%H%M%S") + (f"-{mode}" if mode else "")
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
        types the credential in the window). Never HTML. A failed run past Accept adds the page
        structure to the note: names and lengths, no text and no value."""
        folder.mkdir(parents=True, exist_ok=True)
        stamp = self._run_stamp()
        host = urlsplit(self._page.url).hostname or "?"
        shot = screenshot_status(trace, self.accept_clicked)
        if self.accept_clicked and trace.failed:
            try:
                trace.structure = self._structure()
            except Exception:
                trace.structure = []
        # No page text in assist mode, and none if the page never opened (an error page).
        title = "" if trace.assist or "opened" not in trace.steps else self._page.title()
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


def make_driver(browser: str, mode: str, profile: Path, timeout: float) -> PlaywrightDriver:
    return PlaywrightDriver(browser, mode, profile, timeout)
