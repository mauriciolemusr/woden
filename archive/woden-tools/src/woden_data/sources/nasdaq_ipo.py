"""Nasdaq IPO calendar: priced, upcoming, filed and withdrawn deals for one month.

One request per month: `api.nasdaq.com/api/ipo/calendar?date=YYYY-MM`. Rows carry `status`
(`priced`, `upcoming`, `filed`, `withdrawn`), the company, symbol, date and deal id.
"""

import re
from datetime import date, datetime

from ..core import CacheInfo, Context
from ..errors import SourceError
from ._util import fetch_checked

SOURCE = "nasdaq_ipo"
URL = "https://api.nasdaq.com/api/ipo/calendar"
TTL = 3600

# status -> (path to the rows, the date column)
SECTIONS = {
    "priced": (("priced",), "pricedDate"),
    "upcoming": (("upcoming", "upcomingTable"), "expectedPriceDate"),
    "filed": (("filed",), "filedDate"),
    "withdrawn": (("withdrawn",), "withdrawDate"),
}


def _iso(text) -> str | None:
    if not isinstance(text, str):
        return None
    try:
        return datetime.strptime(text.strip(), "%m/%d/%Y").date().isoformat()
    except ValueError:
        return None


def parse_calendar(data) -> list[dict]:
    """Return the rows of every section. Raise SourceError when there is no `data` block."""
    body = data.get("data") if isinstance(data, dict) else None
    if not isinstance(body, dict):
        raise SourceError("Nasdaq IPO reply has no data block (the shape changed)")
    rows: list[dict] = []
    for status, (path, date_key) in SECTIONS.items():
        node = body
        for key in path:
            node = node.get(key) if isinstance(node, dict) else None
        raw_rows = node.get("rows") if isinstance(node, dict) else None
        if raw_rows is None:
            continue
        if not isinstance(raw_rows, list):
            raise SourceError("Nasdaq IPO rows have a different type (the shape changed)")
        for raw in raw_rows:
            if not isinstance(raw, dict) or not raw.get("companyName"):
                continue
            rows.append({
                "status": status,
                "company": str(raw["companyName"]).strip(),
                "symbol": (raw.get("proposedTickerSymbol") or None),
                "date": _iso(raw.get(date_key)),
                "price": raw.get("proposedSharePrice") or None,
                "shares": raw.get("sharesOffered") or None,
                "amount": raw.get("dollarValueOfSharesOffered") or None,
                "exchange": raw.get("proposedExchange") or None,
                "dealId": raw.get("dealID") or None,
                "source": SOURCE,
            })
    return rows


def months(today: date, ahead: int = 1) -> list[str]:
    """`YYYY-MM` for this month and `ahead` more months."""
    out = []
    y, m = today.year, today.month
    for _ in range(ahead + 1):
        out.append(f"{y:04d}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def months_back(today: date, count: int) -> list[str]:
    """`YYYY-MM` for the `count` months that end with this month, oldest first."""
    out = []
    y, m = today.year, today.month
    for _ in range(count):
        out.append(f"{y:04d}-{m:02d}")
        y, m = (y - 1, 12) if m == 1 else (y, m - 1)
    return out[::-1]


def fetch_month(ctx: Context, month: str, ttl: float = TTL) -> tuple[list[dict], CacheInfo]:
    """One month of the calendar. A month in the past does not change: the caller may pass a long `ttl`."""
    if not re.fullmatch(r"\d{4}-\d{2}", month):
        raise SourceError("month must look like YYYY-MM")
    return fetch_checked(ctx, URL, {"date": month}, source=SOURCE, ttl=ttl, parse=parse_calendar)
