"""Finviz insider page (last-resort backup for `insiders`). HTML table, browser user agent, redirects followed.

`tc=1` lists buys, `tc=2` sales. Finviz shows no SEC transaction code: the text Buy, Sale and
Option Exercise maps to P, S and M. Other codes are absent.
"""

import html
import re
from datetime import datetime
from zoneinfo import ZoneInfo

from ..errors import SourceError
from ._util import parse_number, strip_html

SOURCE = "finviz"
URL = "https://finviz.com/insidertrading.ashx"
TTL = 900
NY = ZoneInfo("America/New_York")
CODES = {"buy": "P", "sale": "S", "option exercise": "M"}
VIEWS = ("1", "2")  # tc=1 buys, tc=2 sales

_ROW = re.compile(r'<tr class="fv-insider-row[^"]*"[^>]*>(.*?)</tr>', re.S)
_CELL = re.compile(r"<td[^>]*>(.*?)</td>", re.S)
_TICKER = re.compile(r'data-boxover-ticker="([^"]+)"')
_COMPANY = re.compile(r'data-boxover-company="([^"]*)"')
_ACC = re.compile(r"/data/(\d+)/(\d{18})/")


def _num(text):
    try:
        return parse_number(strip_html(text))
    except ValueError:
        return None


def _parse_date(text: str) -> datetime | None:
    text = text.strip().replace("'", "")
    for fmt in ("%b %d %y", "%b %d %I:%M %p %Y"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def parse(text: str) -> list[dict]:
    if "insider-table" not in text:
        raise SourceError("Finviz page has no insider table")
    out = []
    for row in _ROW.findall(text):
        cells = _CELL.findall(row)
        if len(cells) < 10:
            continue
        txn = _parse_date(strip_html(cells[3]))
        filed = None
        if txn:
            guess = _parse_date(f"{strip_html(cells[9])} {txn.year}")
            if guess is not None:
                if guess.date() < txn.date():
                    guess = guess.replace(year=guess.year + 1)
                filed = guess.replace(tzinfo=NY).isoformat(timespec="seconds")
        link = _ACC.search(cells[9])
        acc = f"{link.group(2)[:10]}-{link.group(2)[10:12]}-{link.group(2)[12:]}" if link else None
        kind = strip_html(cells[4])
        out.append(
            {
                "symbol": (_TICKER.search(row).group(1).upper() if _TICKER.search(row) else None),
                "issuer": (html.unescape(_COMPANY.search(row).group(1)) if _COMPANY.search(row) else None),
                "insider": strip_html(cells[1]) or None,
                "title": strip_html(cells[2]) or None,
                "roles": [],
                "accession": acc,
                "filedAt": filed,
                "line": None,
                "table": None,
                "securityTitle": None,
                "txnDate": txn.date().isoformat() if txn else None,
                "code": CODES.get(kind.lower()),
                "transactionText": kind or None,
                "acquiredDisposed": None,
                "shares": _num(cells[6]),
                "price": _num(cells[5]),
                "value": _num(cells[7]),
                "ownedAfter": _num(cells[8]),
                "ownership": None,
                "url": (f"https://www.sec.gov/Archives/edgar/data/{link.group(1)}/{link.group(2)}/" if link else None),
                "source": SOURCE,
                "asOf": filed,
            }
        )
    return out
