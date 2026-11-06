"""CBOE VIX history CSV: last close and its date.

`cdn.cboe.com` answers these files with a redirect to `cdn-api.cboe.com`. The client follows a
redirect only to a host in its table, so that host must be in `http.HOSTS`.
"""

import csv
import io
from datetime import date, datetime

from ..core import Context
from ..errors import SourceError
from ._util import fetch_checked

SOURCE = "cboe_vix_history"
VIX_URL = "https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv"
VIX9D_URL = "https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX9D_History.csv"
VIX3M_URL = "https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX3M_History.csv"
TTL = 3600


def last_close(text: str, what: str) -> tuple[date, float]:
    """The row with the latest date: (date, close). The file is oldest first, but the code does not rely on that."""
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    fields = {(f or "").strip().upper(): f for f in reader.fieldnames or []}
    if "DATE" not in fields or "CLOSE" not in fields:
        raise SourceError(f"{what} CSV has no DATE and CLOSE columns (the shape changed)")
    best = None
    for row in reader:
        try:
            day = datetime.strptime((row[fields["DATE"]] or "").strip(), "%m/%d/%Y").date()
            close = float(row[fields["CLOSE"]])
        except (ValueError, TypeError):
            continue  # a bad row is skipped; a file with no good row fails below
        if best is None or day > best[0]:
            best = (day, close)
    if best is None:
        raise SourceError(f"{what} CSV has no readable row (the shape changed)")
    return best


def read(ctx: Context, url: str, label: str) -> dict:
    (day, close), info = fetch_checked(
        ctx, url, None, source=SOURCE, ttl=TTL, expect="text", parse=lambda text: last_close(text, label)
    )
    return {
        "source": SOURCE,
        "asOf": day.isoformat(),
        "date": day.isoformat(),
        "close": round(close, 4),
        "basis": "prior_close",
        "_close": close,  # full precision for the ratio; the command removes this key
        "cache": info.to_dict(),
    }


def regime(vix: dict, vix3m: dict, warnings: list[str]) -> dict:
    """Ratio VIX / VIX3M (only when both dates are equal) and the regime."""
    block = {
        "source": SOURCE,
        "asOf": None,
        "ratio": None,
        "regime": None,
        "vixDate": vix["date"],
        "vix3mDate": vix3m["date"],
    }
    if vix["date"] != vix3m["date"]:
        warnings.append(f"vix ratio is null: VIX is dated {vix['date']} but VIX3M is dated {vix3m['date']}")
        return block
    ratio = vix["_close"] / vix3m["_close"]
    block.update(
        asOf=vix["date"],
        ratio=round(ratio, 2),
        regime="backwardation" if ratio > 1 else "contango",
    )
    return block
