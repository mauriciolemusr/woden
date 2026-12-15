"""The place gate: `place` works only for a preview that `gate_order.py` authorised.

Why (lane fB, 2026-11-09): order #229 was placed with `woden-etrade preview` then
`woden-etrade place`, with no gate_order record. The low-level place command was open.

Rule: `gate_order.py` writes one record to its gate log after every gate passed and the
preview exists: result `PLACE_AUTHORIZED`, with the preview id, a random one-use `place_token`
and the order fields. `place` needs `--gate-token`. It reads the log and refuses unless:

* a `PLACE_AUTHORIZED` record has this preview id and this token;
* the record is fresh (the preview life plus a margin);
* the order in the record is the order stored under the preview (symbol, action, qty,
  limit, type). A token from one order cannot place another.

A token cannot place twice: the preview row moves `unused -> placing` once (see previews.py).

Limit (said plainly): this stops the accidental and the "by design" bypass. A process that
can append to the gate log file can still forge a record. The audit then finds a PLACED order
with no PLACED gate record, and reports a VIOLATION.
"""

import hmac
import json
import os
from decimal import Decimal, InvalidOperation
from pathlib import Path

from . import clock, config
from .errors import UsageError

GATE_LOG_ENV = "WODEN_GATE_LOG"  # a path only; tests use it
AUTHORIZED = "PLACE_AUTHORIZED"
HOW = "use scripts/gate_order.py (it checks the gates, then places)"
MAX_AGE_SECONDS = config.PREVIEW_TTL_SECONDS + 60


def log_path() -> Path:
    override = os.environ.get(GATE_LOG_ENV)
    return Path(override) if override else Path(config.GATE_LOG)


def _records(path: Path):
    try:
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict):
                    yield row
    except OSError:
        return


def _same_number(a, b) -> bool:
    try:
        return Decimal(str(a)) == Decimal(str(b))
    except (InvalidOperation, ValueError):
        return False


def _stored_order(request: dict) -> dict:
    (order,) = request["Order"]
    (leg,) = order["Instrument"]
    return {
        "symbol": leg["Product"]["symbol"],
        "type": request["orderType"],
        "action": leg["orderAction"],
        "qty": leg["quantity"],
        "limit": order["limitPrice"],
    }


def _matches(authorized: dict, stored: dict) -> bool:
    return (
        str(authorized.get("symbol", "")).upper() == stored["symbol"]
        and authorized.get("type") == stored["type"]
        and authorized.get("action") == stored["action"]
        and _same_number(authorized.get("qty"), stored["qty"])
        and _same_number(authorized.get("limit"), stored["limit"])
    )


def verify_place(preview_id: str, request: dict, token: str | None) -> dict:
    """Return the gate record that authorises this place. Raise UsageError if none does."""
    if not token:
        raise UsageError(f"place refused: no gate token. {HOW}")
    try:
        stored = _stored_order(request)
    except (KeyError, TypeError, ValueError):
        raise UsageError("place refused: stored preview has an odd shape; re-preview") from None
    now = clock.now().timestamp()
    for row in reversed(list(_records(log_path()))):
        if row.get("gate") != "order" or row.get("result") != AUTHORIZED:
            continue
        if str(row.get("previewId")) != str(preview_id):
            continue
        if not hmac.compare_digest(str(row.get("place_token", "")), str(token)):
            continue
        try:
            age = now - float(row.get("epoch"))
        except (TypeError, ValueError):
            continue
        if age > MAX_AGE_SECONDS or age < -30:
            raise UsageError(f"place refused: the gate record is {age:.0f} s old; run gate_order again")
        if not _matches(row.get("order") or {}, stored):
            raise UsageError("place refused: the gate record is for a different order than the stored preview")
        return row
    raise UsageError(f"place refused: no gate_order record for this preview and token. {HOW}")
