"""US Treasury daily par yield curve CSV (2 year and 10 year)."""

import csv
import io
from datetime import date, datetime

from ..core import Context
from ..errors import SourceError
from ._util import fetch_checked

SOURCE = "us_treasury_par_yield"
URL = "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/{year}/all"
TTL = 6 * 3600


def _params(year: int) -> dict:
    return {"type": "daily_treasury_yield_curve", "field_tdr_date_value": year, "page": "", "_format": "csv"}


def _cell(row: dict, name: str):
    text = (row.get(name) or "").strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def parse(text: str) -> tuple[date, float | None, float | None] | None:
    """Return (date, 2 year, 10 year) of the latest row, or None when the file has no rows."""
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    names = {(f or "").strip(): f for f in reader.fieldnames or []}
    for needed in ("Date", "2 Yr", "10 Yr"):
        if needed not in names:
            raise SourceError("Treasury CSV has no Date, 2 Yr and 10 Yr columns (the shape changed)")
    best = None
    for row in reader:
        try:
            day = datetime.strptime((row[names["Date"]] or "").strip(), "%m/%d/%Y").date()
        except (ValueError, TypeError):
            continue
        if best is None or day > best[0]:
            best = (day, _cell(row, names["2 Yr"]), _cell(row, names["10 Yr"]))
    return best


def read(ctx: Context, today: date, warnings: list[str]) -> dict:
    """The latest curve date. In early January the new year file can be empty: use the last year."""
    for year in (today.year, today.year - 1):
        latest, info = fetch_checked(
            ctx, URL.format(year=year), _params(year), source=SOURCE, ttl=TTL, expect="text", parse=parse
        )
        if latest is not None:
            break
    else:
        raise SourceError("Treasury CSV has no rows for this year or the last year")
    day, y2, y10 = latest
    if y2 is None or y10 is None:
        warnings.append(f"treasury: {'2 year' if y2 is None else '10 year'} yield is empty for {day.isoformat()}")
    return {
        "source": SOURCE,
        "asOf": day.isoformat(),
        "date": day.isoformat(),
        "y2": y2,
        "y10": y10,
        "spread10y2y": round(y10 - y2, 2) if y2 is not None and y10 is not None else None,
        "unit": "percent",
        "cache": info.to_dict(),
    }
