"""Daily bars from the Yahoo chart endpoint (unofficial, no key).

`https://query1.finance.yahoo.com/v8/finance/chart/{SYM}?range=2y&interval=1d`
"""

from dataclasses import dataclass, field
from datetime import datetime
from urllib.parse import quote
from zoneinfo import ZoneInfo

from ..errors import NotFound, SourceError, UsageError
from ..output import NY

KIND = "bars"
NAME = "yahoo"
SOURCE = "yahoo_chart"

URL = "https://query1.finance.yahoo.com/v8/finance/chart/"


@dataclass
class BarSet:
    """What a bars source returns."""

    source: str
    rows: list[dict]  # oldest first: date, open, high, low, close, adjClose, volume
    meta: dict
    dropped: int = 0  # rows left out because a price field was null
    notes: list[str] = field(default_factory=list)


def fetch(ctx, symbol: str, range_: str = "2y") -> BarSet:
    try:
        payload = ctx.http.get(
            URL + quote(symbol, safe=""), {"range": range_, "interval": "1d"}, expect="json"
        )
    except NotFound:
        raise UsageError(f"unknown symbol {symbol}") from None
    return parse(payload, symbol)


def _list(value, name: str) -> list:
    if not isinstance(value, list):
        raise SourceError(f"Yahoo reply changed shape: {name} is missing")
    return value


def parse(payload, symbol: str) -> BarSet:
    chart = payload.get("chart") if isinstance(payload, dict) else None
    if not isinstance(chart, dict):
        raise SourceError("Yahoo reply changed shape: no chart object")
    error = chart.get("error")
    result = chart.get("result")
    if error or not result:
        code = error.get("code") if isinstance(error, dict) else None
        reason = f"unknown symbol {symbol}" + (f" (source says: {str(code)[:40]})" if code else "")
        raise UsageError(reason)
    block = result[0]
    if not isinstance(block, dict) or "timestamp" not in block:
        raise UsageError(f"no price history for {symbol}")
    meta = block.get("meta") or {}
    tz_name = meta.get("exchangeTimezoneName") or "America/New_York"
    try:
        tz = ZoneInfo(tz_name)
    except Exception:
        tz = NY
    stamps = _list(block.get("timestamp"), "timestamp")
    try:
        quote_block = block["indicators"]["quote"][0]
    except (KeyError, IndexError, TypeError):
        raise SourceError("Yahoo reply changed shape: no quote arrays") from None
    series = {k: _list(quote_block.get(k), k) for k in ("open", "high", "low", "close", "volume")}
    adj_list = None
    try:
        adj_list = block["indicators"]["adjclose"][0]["adjclose"]
    except (KeyError, IndexError, TypeError):
        pass
    if any(len(v) != len(stamps) for v in series.values()):
        raise SourceError("Yahoo reply changed shape: arrays differ in length")
    if not isinstance(adj_list, list) or len(adj_list) != len(stamps):
        adj_list = [None] * len(stamps)

    by_date: dict[str, dict] = {}
    dropped = 0
    for i, stamp in enumerate(stamps):
        o, h, l, c = (series[k][i] for k in ("open", "high", "low", "close"))
        if stamp is None or None in (o, h, l, c):
            dropped += 1
            continue
        day = datetime.fromtimestamp(stamp, tz).date().isoformat()
        by_date[day] = {  # a later row for the same date replaces the earlier one
            "date": day,
            "open": float(o),
            "high": float(h),
            "low": float(l),
            "close": float(c),
            "adjClose": None if adj_list[i] is None else float(adj_list[i]),
            "volume": None if series["volume"][i] is None else float(series["volume"][i]),
        }
    if not by_date:
        raise UsageError(f"no price history for {symbol}")
    rows = [by_date[d] for d in sorted(by_date)]

    market_time = meta.get("regularMarketTime")
    return BarSet(
        SOURCE,
        rows,
        {
            "currency": meta.get("currency"),
            "exchangeName": meta.get("exchangeName"),
            "instrumentType": meta.get("instrumentType"),
            "regularMarketPrice": meta.get("regularMarketPrice"),
            "regularMarketTime": (
                datetime.fromtimestamp(market_time, tz).isoformat(timespec="seconds")
                if isinstance(market_time, (int, float))
                else None
            ),
            "exchangeTimezoneName": tz_name,
        },
        dropped,
    )
