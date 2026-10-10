"""Nasdaq earnings calendar: one request per calendar day."""

from datetime import date, datetime

from ..core import CacheInfo, Context
from ..errors import SourceError
from ._util import fetch_checked, parse_number

SOURCE = "nasdaq_earnings"
URL = "https://api.nasdaq.com/api/calendar/earnings"
TTL = 6 * 3600

TIME_MAP = {"time-pre-market": "BMO", "time-after-hours": "AMC"}


def time_code(text: str | None) -> str:
    return TIME_MAP.get((text or "").strip().lower(), "unknown")


def _number(row: dict, key: str, warnings: list[str], symbol: str):
    try:
        return parse_number(row.get(key))
    except ValueError:
        warnings.append(f"{symbol}: unreadable {key} value in the source reply; set to null")
        return None


def _row(raw: dict, day: str, warnings: list[str]) -> dict:
    symbol = str(raw.get("symbol") or "").strip().upper()
    if not symbol:
        raise SourceError("earnings row has no symbol (the shape changed)")
    estimates = _number(raw, "noOfEsts", warnings, symbol)
    return {
        "symbol": symbol,
        "name": raw.get("name"),
        "date": day,
        "time": time_code(raw.get("time")),
        "epsEstimate": _number(raw, "epsForecast", warnings, symbol),
        "numEstimates": int(estimates) if estimates is not None else None,
        "lastYearEps": _number(raw, "lastYearEPS", warnings, symbol),
        "fiscalQuarter": raw.get("fiscalQuarterEnding") or None,
        "marketCap": _number(raw, "marketCap", warnings, symbol),
        "source": SOURCE,
    }


def _parse(data, text: str) -> tuple[list[dict], list[str]]:
    body = data.get("data") if isinstance(data, dict) else None
    if not isinstance(body, dict):
        raise SourceError("earnings reply has no data block (the shape changed)")
    rows = body.get("rows")
    if rows is None:
        return [], []  # a day with no reports
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise SourceError("earnings rows have a different type (the shape changed)")
    warnings: list[str] = []
    return [_row(r, text, warnings) for r in rows], warnings


def fetch_day(ctx: Context, day: date) -> tuple[list[dict], CacheInfo, list[str]]:
    """Return (rows, cache info, warnings) for one calendar day."""
    text = day.isoformat()
    (rows, warnings), info = fetch_checked(
        ctx, URL, {"date": text}, source=SOURCE, ttl=TTL, parse=lambda data: _parse(data, text)
    )
    return rows, info, warnings


def parse_day(text: str) -> date:
    if len(text) != 10 or text[4] != "-" or text[7] != "-":
        raise ValueError(text)
    return datetime.strptime(text, "%Y-%m-%d").date()
