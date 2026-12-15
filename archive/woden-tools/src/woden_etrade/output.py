"""JSON envelope, masking and the two output channels.

Success: one JSON object on stdout. Failure: one JSON line on stderr.
Masking: `accountId` shows as `****1234`; `accountIdKey` is removed. Both rules
apply at every depth. Strings are also scrubbed of account keys that appear in
URLs and of known secret values.
"""

import json
import re
import sys
from zoneinfo import ZoneInfo

from . import secrets, tokens

_CT = ZoneInfo("America/Chicago")
CT = _CT  # public name for other modules

_account_ids: set[str] = set()
_account_keys: set[str] = set()

_URL_KEY = re.compile(r"(/accounts/)(?!list(?:\b|$))[^/?\s\"']+")


def register_accounts(accounts: list[dict]) -> None:
    for account in accounts:
        if account.get("accountId") is not None:
            _account_ids.add(str(account["accountId"]))
        if account.get("accountIdKey"):
            _account_keys.add(str(account["accountIdKey"]))


def reset() -> None:
    _account_ids.clear()
    _account_keys.clear()


def mask_id(value) -> str:
    return "****" + str(value)[-4:]


def _scrub_str(text: str) -> str:
    text = _URL_KEY.sub(r"\1***", text)
    for key in _account_keys:
        text = text.replace(key, "***")
    for account_id in _account_ids:
        if len(account_id) >= 6:
            text = text.replace(account_id, mask_id(account_id))
    return secrets.scrub(text)


def mask(obj):
    if isinstance(obj, dict):
        out = {}
        for key, value in obj.items():
            if key == "accountIdKey":
                continue
            out[key] = mask_id(value) if key == "accountId" and value is not None else mask(value)
        return out
    if isinstance(obj, list):
        return [mask(item) for item in obj]
    if isinstance(obj, str):
        return _scrub_str(obj)
    return obj


def as_of() -> str:
    """Central Time, the user's clock (hD / R3FIX-D7). Token expiry in tokens.py stays New York."""
    return tokens.now_ny().astimezone(_CT).isoformat(timespec="seconds")


def envelope(command: str, data, warnings: list[str] | None = None, **extra) -> dict:
    body = {"ok": True, "command": command, "asOf": as_of(), "data": data}
    body.update(extra)
    body["warnings"] = list(warnings or [])
    return body


def _dump(obj) -> str:
    return json.dumps(mask(obj), ensure_ascii=True, separators=(",", ":"))


def write_ok(obj: dict) -> None:
    sys.stdout.write(_dump(obj) + "\n")
    sys.stdout.flush()


def write_error(name: str, reason: str, **extra) -> None:
    body = {"ok": False, "error": name, "reason": reason}
    body.update(extra)
    sys.stderr.write(_dump(body) + "\n")
    sys.stderr.flush()
