"""JSON envelope and the two output channels.

Success: one JSON object on stdout. Failure: one JSON line on stderr.
"""

import json
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

from . import clock

NY = ZoneInfo("America/New_York")
CT = ZoneInfo("America/Chicago")


def now_ny() -> datetime:
    return clock.now().astimezone(NY)


def iso_ny(moment: datetime) -> str:
    return moment.astimezone(NY).isoformat(timespec="seconds")


def iso_ct(moment: datetime) -> str:
    return moment.astimezone(CT).isoformat(timespec="seconds")


def as_of() -> str:
    """The envelope `asOf` and the data blocks that call this: Central Time, the user's clock (hD / R3FIX-D7).
    Other stamps still use `iso_ny` (source times, cache times): they stay New York."""
    return iso_ct(clock.now())


def envelope(command: str, data, warnings: list[str] | None = None, **extra) -> dict:
    body = {"ok": True, "command": command, "asOf": as_of(), "data": data}
    body.update(extra)
    body["warnings"] = list(warnings or [])
    return body


def _dump(obj) -> str:
    return json.dumps(obj, ensure_ascii=True, separators=(",", ":"))


def write_ok(obj: dict) -> None:
    sys.stdout.write(_dump(obj) + "\n")
    sys.stdout.flush()


def write_error(name: str, reason: str, **extra) -> None:
    body = {"ok": False, "error": name, "reason": reason}
    body.update(extra)
    sys.stderr.write(_dump(body) + "\n")
    sys.stderr.flush()
