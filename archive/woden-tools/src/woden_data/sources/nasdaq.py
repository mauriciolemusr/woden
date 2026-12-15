"""Nasdaq earnings calendar: one request per calendar day."""

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from .. import output
from ..core import CacheInfo, Context
from ..errors import SourceError
from ._util import fetch_checked, parse_number

SOURCE = "nasdaq_earnings"
URL = "https://api.nasdaq.com/api/calendar/earnings"
TTL = 6 * 3600  # a recent or a future day
SETTLED_TTL = 30 * 86400  # a day more than SETTLED_AFTER_DAYS in the past changes rarely
SETTLED_AFTER_DAYS = 7

TIME_MAP = {"time-pre-market": "BMO", "time-after-hours": "AMC"}


class ShapeError(SourceError):
    """The reply came with HTTP 200, but its shape is not the one this tool knows."""


@dataclass
class Day:
    rows: list[dict]
    info: CacheInfo
    warnings: list[str] = field(default_factory=list)
    skipped: int = 0  # rows left out: no symbol or a wrong type


def time_code(text: str | None) -> str:
    return TIME_MAP.get((text or "").strip().lower(), "unknown")


def ttl_for(day: date, today: date, now: datetime | None = None) -> float:
    """Cache lifetime in seconds for the reply of `day`.

    A day is settled 7 days after it. A reply stored on or after that moment may live 30 days.
    A reply stored before it (the day was still recent or ahead) lives 6 hours.
    """
    if (today - day).days <= SETTLED_AFTER_DAYS:
        return TTL
    if now is None:
        return SETTLED_TTL
    settled_at = datetime.combine(day, datetime.min.time(), tzinfo=output.NY) + timedelta(days=SETTLED_AFTER_DAYS)
    return min(SETTLED_TTL, max(TTL, (now - settled_at).total_seconds()))


def _number(row: dict, key: str, warnings: list[str], symbol: str):
    try:
        return parse_number(row.get(key))
    except ValueError:
        warnings.append(f"{symbol}: unreadable {key} value in the source reply; set to null")
        return None


def _row(raw: dict, day: str, warnings: list[str]) -> dict:
    """Build one row. Raise ValueError for a row that has to be skipped."""
    symbol_raw = raw.get("symbol")
    if not isinstance(symbol_raw, str) or not symbol_raw.strip():
        raise ValueError("no symbol")
    symbol = symbol_raw.strip().upper()
    estimates = _number(raw, "noOfEsts", warnings, symbol)
    try:
        num = int(estimates) if estimates is not None else None
    except (OverflowError, ValueError):
        warnings.append(f"{symbol}: unreadable noOfEsts value in the source reply; set to null")
        num = None
    return {
        "symbol": symbol,
        "name": raw.get("name"),
        "date": day,
        "time": time_code(raw.get("time") if isinstance(raw.get("time"), str) else None),
        "epsEstimate": _number(raw, "epsForecast", warnings, symbol),
        "numEstimates": num,
        "lastYearEps": _number(raw, "lastYearEPS", warnings, symbol),
        "fiscalQuarter": raw.get("fiscalQuarterEnding") or None,
        "marketCap": _number(raw, "marketCap", warnings, symbol),
        "source": SOURCE,
    }


def _parse(data, text: str) -> tuple[list[dict], list[str], int]:
    body = data.get("data") if isinstance(data, dict) else None
    if not isinstance(body, dict):
        raise ShapeError("earnings reply has no data block (the shape changed)")
    rows = body.get("rows")
    if rows is None:
        return [], [], 0  # a day with no reports
    if not isinstance(rows, list):
        raise ShapeError("earnings rows have a different type (the shape changed)")
    warnings: list[str] = []
    out: list[dict] = []
    skipped = 0
    for raw in rows:
        try:
            if not isinstance(raw, dict):
                raise ValueError("not an object")
            out.append(_row(raw, text, warnings))
        except (ValueError, TypeError, OverflowError):
            skipped += 1
    if skipped:
        warnings.append(f"{text}: skipped {skipped} row(s) with no symbol or a wrong type in the source reply")
    return out, warnings, skipped


def fetch_day_detail(ctx: Context, day: date) -> Day:
    """Read one calendar day. A reply with a changed shape raises `ShapeError` (and is never cached)."""
    text = day.isoformat()
    today = ctx.now().astimezone(output.NY).date()
    try:
        (rows, warnings, skipped), info = fetch_checked(
            ctx, URL, {"date": text}, source=SOURCE, ttl=ttl_for(day, today, ctx.now()),
            parse=lambda data: _parse(data, text),
        )
    except SourceError as error:
        if type(error) is SourceError and error.reason.endswith("is not JSON"):
            raise ShapeError("earnings reply is not JSON (the shape changed)") from None
        raise
    return Day(rows, info, warnings, skipped)


def fetch_day(ctx: Context, day: date) -> tuple[list[dict], CacheInfo, list[str]]:
    """Return (rows, cache info, warnings) for one calendar day."""
    got = fetch_day_detail(ctx, day)
    return got.rows, got.info, got.warnings


def parse_day(text: str) -> date:
    if len(text) != 10 or text[4] != "-" or text[7] != "-":
        raise ValueError(text)
    return datetime.strptime(text, "%Y-%m-%d").date()
