"""Read the broker through the `woden-etrade` command (subprocess, read only, with a timeout).

Only two reads: `transactions` and `portfolio`. No other broker command is ever called. The account is the last 4 digits.
A failure gives `BrokerError` with a short safe reason (no output of the child is repeated, it may hold a path).
"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ENV_EXE = "WODEN_ETRADE_EXE"
EXIT_SMS = 8  # woden-etrade: login needs an SMS code; stop, do not retry


class BrokerError(Exception):
    def __init__(self, reason: str, exit_code: int | None = None):
        super().__init__(reason)
        self.reason = reason
        self.exit_code = exit_code


def etrade_exe() -> str:
    override = os.environ.get(ENV_EXE)
    if override:
        return override
    here = Path(sys.executable).parent
    for name in ("woden-etrade.exe", "woden-etrade"):
        if (here / name).is_file():
            return str(here / name)
    found = shutil.which("woden-etrade")
    if found:
        return found
    raise BrokerError("the woden-etrade command was not found")


def _call(args: list[str], seconds: float) -> dict:
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME")}
    try:
        done = subprocess.run([etrade_exe(), *args], capture_output=True, text=True, timeout=max(5.0, seconds), env=env, check=False)
    except subprocess.TimeoutExpired:
        raise BrokerError("woden-etrade timed out") from None
    except OSError:
        raise BrokerError("woden-etrade could not start") from None
    if done.returncode != 0:
        reason = "woden-etrade needs an SMS login (exit 8): stop, no retry" if done.returncode == EXIT_SMS else f"woden-etrade failed (exit {done.returncode})"
        raise BrokerError(reason, done.returncode)
    try:
        body = json.loads(done.stdout)
    except ValueError:
        raise BrokerError("woden-etrade gave no JSON") from None
    if not isinstance(body, dict) or not body.get("ok") or not isinstance(body.get("data"), dict):
        raise BrokerError("woden-etrade gave an unexpected reply")
    return body


def transactions(account: str, start: str, seconds: float = 60.0) -> tuple[list[dict], str]:
    body = _call(["transactions", "--account", account, "--start", start, "--timeout", str(int(max(10, seconds)))], seconds + 5)
    return body["data"].get("transactions") or [], str(body.get("asOf"))


def portfolio(account: str, seconds: float = 60.0) -> tuple[dict, str]:
    body = _call(["portfolio", "--account", account, "--timeout", str(int(max(10, seconds)))], seconds + 5)
    return body["data"], str(body.get("asOf"))
