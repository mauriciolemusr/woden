"""Finviz screener with the short columns: short interest as a share of the float, and the short ratio (days to cover).

Same page as `finviz_screener` (`screener.ashx`, 20 rows a page). Added columns: `25` float, `30` short float,
`31` short ratio. `f=sh_short_o15` keeps names with a short float above 15 %; `o=-shortinterestshare` sorts high to low;
`t=A,B,C` lists named tickers. Free pages can be delayed. Finviz does not say which FINRA cycle its short float comes from.
"""

import re

from ..errors import SourceError
from ._util import parse_number
from . import finviz_screener as fs

SOURCE = "finviz_short_float"
URL = fs.URL
TTL = 900
PAGE_SIZE = fs.PAGE_SIZE
COLUMNS = fs.COLUMNS + ",25,30,31"
FILTER_BUCKETS = (5, 10, 15, 20, 25, 30)  # sh_short_o<N> values; o15 verified live 2026-11-09, the rest follow the Finviz filter list
MAX_TICKERS_PER_PAGE = PAGE_SIZE


def screen_filter(min_si_pct: float | None) -> str | None:
    """The Finviz filter for the largest bucket at or below `min_si_pct`. None when the minimum is below the smallest bucket."""
    if min_si_pct is None:
        return None
    fit = [b for b in FILTER_BUCKETS if b <= min_si_pct]
    return f"sh_short_o{fit[-1]}" if fit else None


def _pct(text: str):
    t = text.strip().rstrip("%")
    try:
        return parse_number(t)
    except ValueError:
        return None


def _scaled(text: str):
    t = text.strip()
    if t in ("", "-"):
        return None
    mult = fs._SUFFIX.get(t[-1].upper())
    try:
        value = parse_number(t[:-1] if mult else t)
    except ValueError:
        return None
    return round(value * (mult or 1)) if value is not None else None


def parse(text: str) -> tuple[list[dict], int | None]:
    """Return (rows, total matches). Row: symbol, company, sector, industry, price, change, volume, si_pct_float, short_ratio, float_shares."""
    base, total = fs.parse(text)
    by_symbol = {r["symbol"]: r for r in base}
    seen_columns = set()
    for symbol, body in fs._ROW.findall(text):
        cells = {k: fs._clean(v) for k, v in fs._CELL.findall(body)}
        seen_columns.update(cells)
        row = by_symbol.get(symbol.upper())
        if row is None:
            continue
        row["si_pct_float"] = _pct(cells.get("shortInterestShare", "-"))
        row["short_ratio"] = parse_number(cells["shortInterestRatio"]) if cells.get("shortInterestRatio", "-") not in ("-", "") else None
        row["float_shares"] = _scaled(cells.get("sharesFloat", "-"))
    if base and not {"shortInterestShare", "shortInterestRatio"} <= seen_columns:
        raise SourceError("Finviz screener page lacks the short interest columns (the shape changed)")
    return base, total
