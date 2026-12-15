"""OpenInsider screener page (backup for `insiders`). HTML table, plain http, browser user agent.

The page shows SEC Form 4 lines that OpenInsider parsed. The screener URL here asks for
purchases and sales only (`xp=1&xs=1`), so other codes (grants, exercises, gifts) are absent.
"""

import re
from datetime import datetime
from zoneinfo import ZoneInfo

from ..errors import SourceError
from ._util import parse_number, strip_html

SOURCE = "openinsider"
URL = "http://openinsider.com/screener"
TTL = 900
NY = ZoneInfo("America/New_York")
COUNT = 1000
FILING_WINDOWS = (1, 7, 14, 30, 60, 90)  # values OpenInsider accepts for `fd`

_TABLE = re.compile(r'<table[^>]*class="tinytable"[^>]*>(.*?)</table>', re.S)
_ROW = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S)
_CELL = re.compile(r"<td[^>]*>(.*?)</td>", re.S)
_ACC = re.compile(r"/data/(\d+)/(\d{18})/")
_TICKER = re.compile(r'href="/([A-Za-z0-9.\-]+)"')
_TYPE = re.compile(r"^([A-Z])\s*-\s*(.+)$")


def params(days: int) -> dict:
    window = next((w for w in FILING_WINDOWS if w >= days), FILING_WINDOWS[-1])
    return {
        "s": "", "o": "", "pl": "", "ph": "", "ll": "", "lh": "", "fd": str(window), "fdr": "", "td": "0", "tdr": "",
        "fdlyl": "", "fdlyh": "", "daysago": "", "xp": "1", "xs": "1", "vl": "", "vh": "", "ocl": "", "och": "",
        "sic1": "-1", "sicl": "100", "sich": "9999", "grp": "0", "nfl": "", "nfh": "", "nil": "", "nih": "", "nol": "",
        "noh": "", "v2l": "", "v2h": "", "oc2l": "", "oc2h": "", "sortcol": "0", "cnt": str(COUNT), "page": "1",
    }


def _iso(text: str) -> str | None:
    try:
        return datetime.strptime(text.strip(), "%Y-%m-%d %H:%M:%S").replace(tzinfo=NY).isoformat(timespec="seconds")
    except ValueError:
        return None


def _num(text):
    try:
        return parse_number(strip_html(text).replace("+", ""))
    except ValueError:
        return None


def _abs(value):
    return abs(value) if value is not None else None


def parse(text: str) -> list[dict]:
    """Rows of the results table. Raise SourceError when the table is missing or its header changed."""
    table = _TABLE.search(text)
    if not table:
        raise SourceError("OpenInsider page has no results table")
    body = table.group(1)
    header = strip_html(body[: body.find("</thead>")]).replace("\xa0", " ") if "</thead>" in body else ""
    if "Filing Date" not in header or "Trade Type" not in header:
        raise SourceError("OpenInsider table has a different shape")
    out = []
    for row in _ROW.findall(body[body.find("<tbody>"):]):
        cells = _CELL.findall(row)
        if len(cells) < 13:
            continue
        link = _ACC.search(cells[1])
        acc = f"{link.group(2)[:10]}-{link.group(2)[10:12]}-{link.group(2)[12:]}" if link else None
        typ = _TYPE.match(strip_html(cells[7]))
        filed = _iso(strip_html(cells[1]))
        out.append(
            {
                "symbol": (_TICKER.search(cells[3]).group(1).upper() if _TICKER.search(cells[3]) else None),
                "issuer": strip_html(cells[4]) or None,
                "insider": strip_html(cells[5]) or None,
                "title": strip_html(cells[6]) or None,
                "roles": [],
                "accession": acc,
                "filedAt": filed,
                "line": None,
                "table": None,
                "securityTitle": None,
                "txnDate": strip_html(cells[2]) or None,
                "code": typ.group(1) if typ else None,
                "transactionText": strip_html(cells[7]) or None,
                "acquiredDisposed": None,
                "shares": _abs(_num(cells[9])),
                "price": _num(cells[8]),
                "value": _abs(_num(cells[12])),
                "ownedAfter": _num(cells[10]),
                "ownership": None,
                "url": (f"https://www.sec.gov/Archives/edgar/data/{link.group(1)}/{link.group(2)}/" if link else None),
                "source": SOURCE,
                "asOf": filed,
            }
        )
    return out
