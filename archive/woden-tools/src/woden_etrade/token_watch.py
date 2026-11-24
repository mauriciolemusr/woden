"""token-watch: no-model watcher for the E*TRADE token and the Claude login. One run, then exit.

Run it from a scheduler every 5 minutes, 24 hours a day, 7 days a week:

    python -m woden_etrade.token_watch [--verbose]

Each run does three things:
1. E*TRADE keepalive. A token that has not renewed for 30 minutes is renewed (one GET, no browser).
   An idle token (IDLE_RISK) is renewed at once. After the midnight New York expiry (DEAD) or with no
   token, it tries one headless `login`. It retries at most every 30 minutes. Exit 8 of `login` means
   an SMS code is needed: it never retries that, it says so, and it waits for a human.
2. Claude login probe. `claude auth status` (the check Hermes itself makes), plus a scan of the
   Hermes errors.log for a ClaudeCodeLoggedOut or HTTP 401 line in the last 10 minutes.
3. One alert line per incident on stdout, within one run (5 minutes) of the failure. The line repeats
   every 60 minutes while the failure lasts, and one line says when it ends. Nothing prints on success.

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
from datetime import datetime, timedelta
from pathlib import Path

from . import clock, config, output, secrets, tokens

RENEW_AFTER_MIN = 30
LOGIN_RETRY_MIN = 30
REPEAT_ALERT_MIN = 60
CLAUDE_WINDOW_MIN = 10
LOCK_STALE_MIN = 12
LOGIN_TIMEOUT = 240
STATE_ENV = "WODEN_TOKEN_WATCH_STATE"
DEFAULT_STATE = "var/token-watch-state.json"
DEFAULT_LOG = "var/token-watch.log"
DEFAULT_ERRORS_LOG = "C:/Users/you/AppData/Local/hermes/profiles/woden/logs/errors.log"
SMS_FIX = r"run `powershell -File C:\Users\you\Documents\dev\code\woden-tools\scripts\run3.ps1` and type the SMS code"

_STAMP = re.compile(r"^(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}:\d{2})")
_CLAUDE_MARKS = ("ClaudeCodeLoggedOut", "HTTP 401")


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
    """One headless login (`woden-etrade login`, which tries a renew first). Return (exit code, short reason)."""
    try:
        done = subprocess.run(
            [sys.executable, "-m", "woden_etrade.cli", "login", "--timeout", str(LOGIN_TIMEOUT)],
            cwd=config.ROOT, capture_output=True, text=True, timeout=LOGIN_TIMEOUT + 60,
        )
    except subprocess.TimeoutExpired:
        return 124, "login timed out"
    except OSError as error:
        return 127, f"login could not start ({type(error).__name__})"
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


def _watch_etrade(now: datetime, st: dict, probes: Probes, renew_after: int = RENEW_AFTER_MIN) -> tuple[str, str | None]:
    """Return (word, reason): word is OK, RENEWED, LOGGED_IN or DOWN."""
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
    # The token is dead: one headless login, spaced out, never after an SMS demand.
    if st.get("sms_needed"):
        return "DOWN", f"login needs an SMS code; {SMS_FIX}"
    waited = _minutes(st.get("last_login_at"), now)
    if waited is not None and waited < LOGIN_RETRY_MIN:
        return "DOWN", f"{reason}; last login try at {st.get('last_login_clock')} failed: {st.get('last_login_reason')}"
    code, why = probes.etrade_login()
    st.update(last_login_at=now.isoformat(), last_login_clock=_ct(now), last_login_code=code, last_login_reason=why)
    if code == 0:
        after, _ = probes.etrade_status()
        if after in (tokens.ACTIVE, tokens.IDLE_RISK):
            return "LOGGED_IN", None
        return "DOWN", "login said OK but the token is not active"
    if code == config.EXIT_LOGIN_FAILURE:
        st["sms_needed"] = True
        return "DOWN", f"login needs an SMS code (exit 8); no retry; {SMS_FIX}"
    return "DOWN", f"login failed (exit {code}): {why}"


def _alert(now: datetime, st: dict, ok: bool, down_line: str, up_line: str) -> str | None:
    """One line when a failure starts, again every 60 minutes while it lasts, and one line when it ends."""
    if ok:
        if st.get("down_since"):
            line = up_line.format(since=st["down_since_clock"])
            st.clear()
            return line
        return None
    if not st.get("down_since"):
        st.update(down_since=now.isoformat(), down_since_clock=_ct(now), last_alert=now.isoformat())
        return down_line.format(since=_ct(now))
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
    note = _alert(
        now, et, word != "DOWN",
        f"E*TRADE DOWN: {reason}. Since {{since}}. Quotes, options and positions are blind until fixed.",
        "E*TRADE is back (ACTIVE). It was down since {since}.",
    )
    if note:
        lines.append(note)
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


def main(argv: list[str] | None = None, probes: Probes | None = None) -> int:
    parser = argparse.ArgumentParser(prog="token-watch", description=__doc__.split("\n")[0])
    parser.add_argument("--state", default=os.environ.get(STATE_ENV) or str(config.ROOT / DEFAULT_STATE))
    parser.add_argument("--log", default=str(config.ROOT / DEFAULT_LOG))
    parser.add_argument("--errors-log", default=DEFAULT_ERRORS_LOG, help="Hermes errors.log, scanned for a Claude 401")
    parser.add_argument("--renew-after", type=int, default=RENEW_AFTER_MIN, help="renew when the last renew is this many minutes old (default %(default)s)")
    parser.add_argument("--no-claude", action="store_true", help="skip the Claude login probe")
    parser.add_argument("--verbose", action="store_true", help="print one status line even when all is well")
    args = parser.parse_args(argv)

    now = clock.now()
    state_path, log_path = Path(args.state), Path(args.log)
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
