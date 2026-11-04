"""Finviz screener (`screener.ashx`): paged table of rows, one `fv-table_row` per symbol.

Used by `unusual-volume` with the filter `s=ta_unusualvolume`. Free pages hold 20 rows and
show quotes that may be delayed. The table is virtual: only the columns asked with `c=` are rendered.
"""

import html
import re

from ..errors import SourceError
from ._util import parse_number

SOURCE = "finviz_screener"
URL = "https://finviz.com/screener.ashx"
TTL = 300
PAGE_SIZE = 20
MAX_ROWS = 2000  # safety stop: the command never pages past this
# Column numbers: 1 no, 2 ticker, 3 company, 4 sector, 5 industry, 6 country, 59..70 RSI .. IPO date (see the doc page).
COLUMNS = "1,2,3,4,5,6,59,60,61,62,63,64,65,66,67,68,69,70"

_ROW = re.compile(r'<div class="fv-table_row"[^>]*data-row-key="([^"]+)"(.*?)(?=<div class="fv-table_row"|<div class="screener-pages|$)', re.S)
_CELL = re.compile(r'data-column-id="([^"]+)"[^>]*>(.*?)</div>', re.S)
_TAG = re.compile(r"<[^>]+>")
_TOTAL = re.compile(r"(\d[\d,]*)\s*(?:&nbsp;|\s)*Total", re.I)
_SUFFIX = {"K": 1e3, "M": 1e6, "B": 1e9, "T": 1e12}

# Which columns hold numbers, and how to read them.
PERCENT = {"change", "gap", "changeopen"}
PLAIN = {"rsi", "recom", "relativeVolume", "price", "targetPrice"}
SCALED = {"marketCap", "averageVolume"}  # 1.79M, 204.91K
COUNT = {"volume"}  # 101,710,381


def _clean(text: str) -> str:
    return html.unescape(_TAG.sub("", text)).strip()


def number(column: str, text: str):
    """Read one cell as a number. None for `-` and for text that is not a number."""
    t = text.strip()
    if t in ("", "-"):
        return None
    try:
        if column in PERCENT:
            return parse_number(t.rstrip("%"))
        if column in SCALED:
            mult = _SUFFIX.get(t[-1].upper())
            return round(parse_number(t[:-1] if mult else t) * (mult or 1), 2)
        if column in PLAIN or column in COUNT:
            return parse_number(t)
    except (ValueError, TypeError):
        return None
    return None


def total(text: str) -> int | None:
    m = _TOTAL.search(text)
    return int(m.group(1).replace(",", "")) if m else None


def parse(text: str) -> tuple[list[dict], int | None]:
    """Return (rows, total matches). Each row: {symbol, raw: {column: text}, ...numbers}."""
    if "fv-table_row" not in text and "Total" not in text:
        raise SourceError("Finviz screener page has a different shape")
    rows = []
    for symbol, body in _ROW.findall(text):
        cells = {k: _clean(v) for k, v in _CELL.findall(body)}
        if "ticker" not in cells:
            continue
        row = {"symbol": symbol.upper(), "company": cells.get("company"), "sector": cells.get("sector"),
               "industry": cells.get("industry"), "country": cells.get("country")}
        for column, value in cells.items():
            if column in PERCENT | PLAIN | SCALED | COUNT:
                row[column] = number(column, value)
        row["earningsDate"] = cells.get("earningsDate") if cells.get("earningsDate") not in (None, "-") else None
        row["ipoDate"] = cells.get("ipoDate") if cells.get("ipoDate") not in (None, "-") else None
        rows.append(row)
    n = total(text)
    if not rows and n:
        raise SourceError("Finviz screener page lists a total but no rows")
    return rows, n
