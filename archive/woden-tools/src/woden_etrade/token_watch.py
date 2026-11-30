"""token-watch: no-model watcher for the E*TRADE token and the Claude login. One run, then exit.

Run it from a scheduler every 5 minutes, 24 hours a day, 7 days a week:

    python -m woden_etrade.token_watch [--verbose | --dry-run]

Each run does three things:
1. E*TRADE keepalive. A token that has not renewed for 30 minutes is renewed (one GET, no browser).
   An idle token (IDLE_RISK) is renewed at once. After the midnight New York expiry (DEAD) or with no
   token, the first run at or after midnight runs `login --mode auto` at once. It does not log in in the
   last 5 minutes before midnight: that token would end at midnight. A failed login is tried again on the
   next run, then every 3 hours, and at most 3 tries per New York day (owner 11/28: no spam to E*TRADE).
   The alert comes after 2 failed logins in a row. Exit 8 of `login`
   is every browser failure: only the reasons in _RETRYABLE are tried again. An SMS code request, a
   refused password or an unknown reason gets one alert at once and no retry; it waits for a human.
   With a code file (WODEN_ETRADE_SMS_CODE_FILE), a failed login during which an SMS send was logged
   is the same as an SMS code request, whatever its exit code or reason says.
2. Claude login probe. `claude auth status` (the check Hermes itself makes), plus a scan of the
   Hermes errors.log for a ClaudeCodeLoggedOut or HTTP 401 line in the last 10 minutes.
3. One alert line per incident on stdout (E*TRADE login: after the second failed try), and one line when
   it ends. The E*TRADE line names our login, never "E*TRADE is down", and it does not repeat. The Claude
   line repeats every 60 minutes while the failure lasts. Nothing prints on success.

It never prints a token, a key or an account number. It sends no write call. It uses no model.
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from pathlib import Path

from . import clock, config, output, secrets, sms_code, tokens

RENEW_AFTER_MIN = 30
LOGIN_FAST_TRIES = 2  # a 1st failed login retries on the next run (5 min): a browser blip
LOGIN_RETRY_MIN = 180  # after that: 3 hours between tries (owner 11/28: no spam to E*TRADE)
LOGIN_DAILY_MAX = 3  # at most this many automatic login tries per New York day (the token day)
# E*TRADE refused the authorize step after a good log on (login.AUTH_REFUSED_REASON). A retry soon
# does not help and each try is a full web log on, so: no fast tries, one try every 3 hours.
REFUSED_MARK = "e*trade refused the api approval step"
REFUSED_RETRY_MIN = 180
ALERT_AFTER_FAILS = 2
LOGIN_MODE = "auto"  # the CLI default: headless; one hidden try only if the first page does not load
REPEAT_ALERT_MIN = 60
CLAUDE_WINDOW_MIN = 10
LOCK_STALE_MIN = 12
LOGIN_TIMEOUT = 240
STATE_ENV = "WODEN_TOKEN_WATCH_STATE"
DEFAULT_STATE = "var/token-watch-state.json"
DEFAULT_LOG = "var/token-watch.log"
DEFAULT_ERRORS_LOG = "C:/Users/you/AppData/Local/hermes/profiles/woden/logs/errors.log"
SMS_FIX_ENV = "WODEN_ETRADE_SMS_FIX_TEXT"  # a machine with no screen sets its own alert text
SMS_FIX = os.environ.get(SMS_FIX_ENV) or r"run `powershell -File C:\Users\you\Documents\dev\code\woden-tools\scripts\run3.ps1` and type the SMS code"

_STAMP = re.compile(r"^(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}:\d{2})")
_CLAUDE_MARKS = ("ClaudeCodeLoggedOut", "HTTP 401")
# Exit 8 is every browser login failure (login.py). Only these reasons are tried again: none of them is
# an SMS code request or a refused password. Any other exit 8 reason stops the tries (fail closed).
_RETRYABLE = (
    "timeout after", "browser error", "browser could not start", "login form not found",
    "login still processing", "accept button not found", "verifier not found", "token exchange failed",
    REFUSED_MARK,
)
_PENDING = ("EXPIRING", "RETRY")  # no alert and no recovery line yet
_LOGIN_KEYS = (
    "sms_needed", "blocked_why", "login_fails",
    "last_login_at", "last_login_clock", "last_login_code", "last_login_reason",
    "tries_day", "tries_today",
)
# Alert text (owner 11/28: "E*trade is down. It isn't"). The web log on works when our login fails, so
# the line names OUR login, never "E*TRADE is down". One line per incident, one line when it ends.
ETRADE_DOWN_LINE = (
    "E*TRADE API LOGIN FAILING (our automatic login, not an E*TRADE outage): {reason}. Since {{since}}. "
    "Quotes, options and positions are blind until it works."
)
# The one case with proof of a fault at E*TRADE: after a refusal the login asked E*TRADE's own API
# key service and got HTTP 5xx (login.auth_refused_reason). The line still names the login, and it
# says what was measured. The mark is the text of login.KEY_SERVICE_DOWN_MARK.
KEY_SERVICE_DOWN_MARK = "e*trade's own api key service is failing"
ETRADE_DOWN_LINE_KEY_SERVICE = (
    "E*TRADE API LOGIN FAILING (our web log on works; E*TRADE's own API key service gives errors): "
    "{reason}. Since {{since}}. Quotes, options and positions are blind until it works."
)
ETRADE_UP_LINE = "E*TRADE API login works again (token ACTIVE). It was failing since {since}."


def _down_line(reason: str | None) -> str:
    """The alert line of a failing login. `{since}` stays for `_alert` to fill."""
    proven = KEY_SERVICE_DOWN_MARK in str(reason or "").lower()
    return (ETRADE_DOWN_LINE_KEY_SERVICE if proven else ETRADE_DOWN_LINE).format(reason=reason)


# ---- the probes (real ones; tests pass fakes) ------------------------------


def etrade_status() -> tuple[str, int | None]:
    """(state, minutes since the last renew). Keyring only, no network."""
    try:
        token = tokens.load()
        state = tokens.state_of(token)
        since = int((clock.now() - token.last_renew_at).total_seconds() // 60) if token else None
        return state, since
    except Exception:  # a keyring error message is never printed
        return tokens.NO_TOKEN, None


def etrade_renew() -> tuple[bool, str | None, bool]:
    """One renew call. Return (renewed, reason, login_needed)."""
    from .deadline import Deadline
    from .errors import ETradeError, LoginNeeded
    from .http import Client

    try:
        with Client(Deadline(30.0)) as client:
            client.renew()
        return True, None, False
    except LoginNeeded as error:
        return False, error.reason, True
    except ETradeError as error:
        return False, error.reason, False
    except Exception as error:
        return False, f"renew failed ({type(error).__name__})", False


def etrade_login() -> tuple[int, str]:
    """One unattended login (`woden-etrade login`, which tries a renew first). Return (exit code, short reason)."""
    try:
        done = subprocess.run(
            [sys.executable, "-m", "woden_etrade.cli", "login", "--mode", LOGIN_MODE, "--timeout", str(LOGIN_TIMEOUT)],
            cwd=config.ROOT, capture_output=True, text=True, timeout=LOGIN_TIMEOUT + 60,
        )
    except subprocess.TimeoutExpired:
        return 124, "login timed out"
    except OSError as error:
        return 127, f"login could not start ({type(error).__name__})"
    if done.returncode == 0:
        return 0, ""
    lines = [x for x in ((done.stderr or "") + "\n" + (done.stdout or "")).splitlines() if x.strip()]
    reason = lines[-1] if lines else ""
    try:
        reason = str(json.loads(reason).get("reason") or reason)
    except (ValueError, AttributeError):
        pass
    return done.returncode, secrets.scrub(reason)[:200]


def _claude_command() -> str | None:
    found = shutil.which("claude")
    if found:
        return found
    fallback = Path.home() / ".local" / "bin" / "claude.exe"
    return str(fallback) if fallback.exists() else None


def claude_probe(now: datetime, errors_log: str | Path = DEFAULT_ERRORS_LOG, run=subprocess.run) -> tuple[bool, str | None]:
    """(ok, reason). `claude auth status` first, then the Hermes errors.log of the last 10 minutes."""
    command = _claude_command()
    if command is None:
        return False, "the claude CLI is not on PATH"
    env = dict(os.environ)
    env.setdefault("USERNAME", Path.home().name)  # the CLI login check reads the process identity
    try:
        done = run([command, "auth", "status"], capture_output=True, text=True, timeout=30, env=env)
    except subprocess.TimeoutExpired:
        return False, "claude auth status timed out"
    except OSError as error:
        return False, f"claude auth status could not run ({type(error).__name__})"
    try:
        info = json.loads(done.stdout)
    except ValueError:
        info = None
    if not isinstance(info, dict):
        return False, f"claude auth status gave no JSON (exit {done.returncode})"
    if info.get("loggedIn") is not True:
        return False, "claude auth status says loggedIn is false"
    expires = info.get("loginExpiresAt")
    if isinstance(expires, str):
        try:
            if datetime.fromisoformat(expires.replace("Z", "+00:00")) <= now:
                return False, f"the Claude login expired at {expires}"
        except ValueError:
            pass
    return scan_errors_log(now, errors_log)


def scan_errors_log(now: datetime, path: str | Path, window_min: int = CLAUDE_WINDOW_MIN) -> tuple[bool, str | None]:
    """A ClaudeCodeLoggedOut or HTTP 401 line stamped in the last `window_min` minutes is a failure."""
    try:
        with open(path, "rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            handle.seek(max(0, size - 262144))
            tail = handle.read().decode("utf-8", "replace")
    except OSError:
        return True, None  # no log, no evidence
    local_now = now.astimezone(output.CT).replace(tzinfo=None)  # the log is written in PC (Central) time
    for line in reversed(tail.splitlines()):
        match = _STAMP.match(line)
        if not match or not any(mark in line for mark in _CLAUDE_MARKS):
            continue
        stamp = datetime.fromisoformat(f"{match.group(1)} {match.group(2)}")
        if timedelta(0) <= local_now - stamp <= timedelta(minutes=window_min):
            return False, f"Hermes logged a Claude 401 at {match.group(2)} CT"
        if local_now - stamp > timedelta(minutes=window_min):
            break
    return True, None


@dataclass
class Probes:
    etrade_status: object = etrade_status
    etrade_renew: object = etrade_renew
    etrade_login: object = etrade_login
    claude: object = claude_probe


# ---- the run ----------------------------------------------------------------


def _ct(moment: datetime) -> str:
    return moment.astimezone(output.CT).strftime("%H:%M CT")


def _minutes(since_iso: str | None, now: datetime) -> float | None:
    if not since_iso:
        return None
    try:
        return (now - datetime.fromisoformat(since_iso)).total_seconds() / 60
    except ValueError:
        return None


def _before_midnight(now: datetime) -> bool:
    """True in the dead guard before midnight New York. A login then gives a token that ends at midnight."""
    local = now.astimezone(tokens.NY)
    return local.hour == 23 and local.minute >= 60 - config.DEAD_GUARD_MINUTES


def _login_wait(now: datetime, st: dict) -> bool:
    """True when the fast tries are used up and the last try is less than 30 minutes old. After an
    authorize refusal by E*TRADE: no fast tries, and 3 hours between tries."""
    waited = _minutes(st.get("last_login_at"), now)
    if str(st.get("last_login_reason") or "").lower().startswith(REFUSED_MARK):
        return waited is not None and waited < REFUSED_RETRY_MIN
    if st.get("login_fails", 0) < LOGIN_FAST_TRIES:
        return False
    return waited is not None and waited < LOGIN_RETRY_MIN


def _ny_day(now: datetime) -> str:
    return now.astimezone(tokens.NY).date().isoformat()


def _tries_used(now: datetime, st: dict) -> int:
    """Automatic login tries in the current New York day (the token day). A new day starts at 0."""
    return int(st.get("tries_today") or 0) if st.get("tries_day") == _ny_day(now) else 0


def _sms_sends() -> list | str | None:
    """The SMS send log, to compare before and after a login. None without a code file: the log is
    then not read."""
    if sms_code.code_file_from_env() is None:
        return None
    try:
        return sms_code.read_sends(sms_code.send_log_path())
    except sms_code.SendLogError:
        return "unreadable"


def _watch_etrade(now: datetime, st: dict, probes: Probes, renew_after: int = RENEW_AFTER_MIN) -> tuple[str, str | None]:
    """Return (word, reason): word is OK, RENEWED, LOGGED_IN, EXPIRING, RETRY or DOWN."""
    state, since = probes.etrade_status()
    login_needed = state in (tokens.DEAD, tokens.NO_TOKEN)
    reason = {
        tokens.DEAD: "the token passed its midnight New York expiry",
        tokens.NO_TOKEN: "no token is stored",
    }.get(state)
    if state in (tokens.ACTIVE, tokens.IDLE_RISK):
        st.pop("sms_needed", None)
        if state == tokens.ACTIVE and since is not None and since < renew_after:
            return "OK", None
        renewed, why, login_needed = probes.etrade_renew()
        if renewed:
            return "RENEWED", None
        reason = why or "the renew failed"
    if not login_needed:
        return "DOWN", reason
    # A login is needed. Never again after an SMS demand or a refused password.
    if st.get("sms_needed"):
        return "DOWN", st.get("blocked_why") or f"login needs an SMS code; {SMS_FIX}"
    if _before_midnight(now):
        return "EXPIRING", "the token ends at midnight New York; the login runs on the first run after it"
    if _login_wait(now, st):
        return "DOWN", f"{reason}; last login try at {st.get('last_login_clock')} failed: {st.get('last_login_reason')}"
    if _tries_used(now, st) >= LOGIN_DAILY_MAX:
        return "DOWN", (
            f"{reason}; {LOGIN_DAILY_MAX} login tries used today (last at {st.get('last_login_clock')}: "
            f"{st.get('last_login_reason')}); next try after midnight New York"
        )
    st.update(tries_day=_ny_day(now), tries_today=_tries_used(now, st) + 1)
    sends_before = _sms_sends()
    code, why = probes.etrade_login()
    sms_sent = _sms_sends() != sends_before
    st.update(last_login_at=now.isoformat(), last_login_clock=_ct(now), last_login_code=code, last_login_reason=why)
    if code == 0:
        after, _ = probes.etrade_status()
        if after in (tokens.ACTIVE, tokens.IDLE_RISK):
            return "LOGGED_IN", None
        why = st["last_login_reason"] = "login said OK but the token is not active"
    # A send during a failed run is a 2FA failure, also after a timeout or a kill: no second SMS.
    if sms_sent or (code == config.EXIT_LOGIN_FAILURE and not why.lower().startswith(_RETRYABLE)):
        twofa = sms_sent or why.startswith("2FA")
        what = "login needs an SMS code" if twofa else f"login failed: {why}"
        fix = SMS_FIX if twofa else SMS_FIX.replace(" and type the SMS code", " and watch the log on")
        st.update(sms_needed=True, blocked_why=f"{what}; no retry; {fix}")
        return "DOWN", st["blocked_why"]
    fails = st["login_fails"] = st.get("login_fails", 0) + 1
    word = "DOWN" if fails >= ALERT_AFTER_FAILS else "RETRY"
    return word, f"login failed {fails} time(s) in a row: {why}"


def _alert(now: datetime, st: dict, ok: bool, down_line: str, up_line: str, repeat: bool = True) -> str | None:
    """One line when a failure starts, one line when it ends. With `repeat`, again every 60 minutes
    while it lasts (Claude login only; the E*TRADE login alert is one line per incident)."""
    if ok:
        if st.get("down_since"):
            line = up_line.format(since=st["down_since_clock"])
            st.clear()
            return line
        return None
    if not st.get("down_since"):
        st.update(down_since=now.isoformat(), down_since_clock=_ct(now), last_alert=now.isoformat())
        return down_line.format(since=_ct(now))
    if not repeat:
        return None
    waited = _minutes(st.get("last_alert"), now)
    if waited is None or waited >= REPEAT_ALERT_MIN:
        st["last_alert"] = now.isoformat()
        return down_line.format(since=st["down_since_clock"]).replace(" DOWN:", " STILL DOWN:", 1)
    return None


def run(
    now: datetime, state: dict, probes: Probes | None = None, claude: bool = True,
    errors_log: str = DEFAULT_ERRORS_LOG, renew_after: int = RENEW_AFTER_MIN,
) -> dict:
    """One watch pass. `state` is changed in place. Return {lines, etrade, claude, reasons}."""
    probes = probes or Probes()
    et = state.setdefault("etrade", {})
    cl = state.setdefault("claude", {})
    lines: list[str] = []
    word, reason = _watch_etrade(now, et, probes, renew_after)
    if word not in _PENDING:
        note = _alert(
            now, et, word != "DOWN", _down_line(reason), ETRADE_UP_LINE, repeat=False,
        )
        if note:
            lines.append(note)
        if word != "DOWN":  # a good token ends the count of failed logins
            for key in _LOGIN_KEYS:
                et.pop(key, None)
    result = {"etrade": word, "etradeReason": reason, "claude": "SKIPPED", "claudeReason": None}
    if claude:
        ok, why = probes.claude(now, errors_log)
        result.update(claude="OK" if ok else "DOWN", claudeReason=why)
        note = _alert(
            now, cl, ok,
            f"CLAUDE LOGIN DOWN: {why}. Since {{since}}. Every Woden model job fails (401) until `claude auth login` is run.",
            "Claude login is back. It was down since {since}.",
        )
        if note:
            lines.append(note)
    result["lines"] = lines
    return result


# ---- files and entry point --------------------------------------------------


def _load(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(state, indent=1), encoding="utf-8")
    os.replace(tmp, path)


class _Lock:
    """A lock file so two runs never overlap (a login can take 4 minutes)."""

    def __init__(self, path: Path, now: datetime):
        self.path, self.now, self.held = path, now, False

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        for _ in range(2):
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(fd, self.now.isoformat().encode())
                os.close(fd)
                self.held = True
                return self
            except FileExistsError:
                age = datetime.now().timestamp() - self.path.stat().st_mtime
                if age < LOCK_STALE_MIN * 60:
                    return self
                self.path.unlink(missing_ok=True)
        return self

    def __exit__(self, *exc):
        if self.held:
            self.path.unlink(missing_ok=True)


def plan(now: datetime, st: dict, probes: Probes, renew_after: int = RENEW_AFTER_MIN) -> str:
    """What a run would do now and at the next expiry. Reads the token state only; calls nothing else."""
    state, since = probes.etrade_status()
    if state in (tokens.DEAD, tokens.NO_TOKEN):
        if st.get("sms_needed"):
            action = "nothing: automatic login is stopped until a human logs in"
        elif _before_midnight(now):
            action = "wait for midnight New York"
        elif _tries_used(now, st) >= LOGIN_DAILY_MAX:
            action = f"wait: {LOGIN_DAILY_MAX} login tries used today; next try after midnight New York"
        elif _login_wait(now, st):
            gap = REFUSED_RETRY_MIN if str(st.get("last_login_reason") or "").lower().startswith(REFUSED_MARK) else LOGIN_RETRY_MIN
            action = f"wait: the next login try is {gap} minutes after the last one"
        else:
            action = f"login --mode {LOGIN_MODE}"
    elif state == tokens.IDLE_RISK or since is None or since >= renew_after:
        action = "renew"
    else:
        action = "nothing"
    day = now.astimezone(tokens.NY).date() + timedelta(days=1)
    expiry = datetime.combine(day, time(0), tokens.NY).astimezone(output.CT)
    return "\n".join([
        "token-watch dry run: no renew, no login, no state write, no log write.",
        f"now {now.astimezone(output.CT):%Y-%m-%d %H:%M} CT; E*TRADE token {state}; last renew {since} min ago",
        f"this run would: {action}",
        f"next expiry {expiry:%Y-%m-%d %H:%M} CT; the first run at or after it does: "
        f"login --mode {LOGIN_MODE} --timeout {LOGIN_TIMEOUT}",
        f"failed login: {LOGIN_FAST_TRIES} tries 5 min apart, then every {LOGIN_RETRY_MIN} min, at most "
        f"{LOGIN_DAILY_MAX} tries per New York day; one alert per incident after {ALERT_AFTER_FAILS} failed logins; "
        f"E*TRADE approval refused: every {REFUSED_RETRY_MIN} min; "
        "SMS code or refused password: alert at once, no retry",
    ])


def main(argv: list[str] | None = None, probes: Probes | None = None) -> int:
    parser = argparse.ArgumentParser(prog="token-watch", description=__doc__.split("\n")[0])
    parser.add_argument("--state", default=os.environ.get(STATE_ENV) or str(config.ROOT / DEFAULT_STATE))
    parser.add_argument("--log", default=str(config.ROOT / DEFAULT_LOG))
    parser.add_argument("--errors-log", default=DEFAULT_ERRORS_LOG, help="Hermes errors.log, scanned for a Claude 401")
    parser.add_argument("--renew-after", type=int, default=RENEW_AFTER_MIN, help="renew when the last renew is this many minutes old (default %(default)s)")
    parser.add_argument("--no-claude", action="store_true", help="skip the Claude login probe")
    parser.add_argument("--verbose", action="store_true", help="print one status line even when all is well")
    parser.add_argument("--dry-run", action="store_true", help="print the plan; no renew, no login, no state or log write")
    args = parser.parse_args(argv)

    now = clock.now()
    state_path, log_path = Path(args.state), Path(args.log)
    if args.dry_run:
        print(plan(now, _load(state_path).get("etrade", {}), probes or Probes(), args.renew_after))
        return 0
    with _Lock(state_path.with_suffix(".lock"), now) as lock:
        if not lock.held:
            if args.verbose:
                print("token-watch: another run is active; skipped")
            return 0
        try:
            state = _load(state_path)
            result = run(now, state, probes, not args.no_claude, args.errors_log, args.renew_after)
            _save(state_path, state)
        except Exception as error:  # never print the message: it may hold a path or a key name
            print(f"TOKEN-WATCH CRASHED ({type(error).__name__}): E*TRADE and Claude login are not watched this run")
            return 1
    status = (
        f"{now.astimezone(output.CT):%Y-%m-%d %H:%M} CT etrade={result['etrade']} claude={result['claude']}"
        + (f" etrade_reason={result['etradeReason']}" if result["etradeReason"] else "")
        + (f" claude_reason={result['claudeReason']}" if result["claudeReason"] else "")
    )
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with open(log_path, "a", encoding="utf-8") as handle:
            handle.write(status + "\n")
    except OSError:
        pass
    for line in result["lines"]:
        print(line)
    if args.verbose and not result["lines"]:
        print(status)
    return 0


if __name__ == "__main__":
    sys.exit(main())
