"""SEC Form 4 (insider transactions): daily index, current Atom feed, and the filing XML.

Primary source of `insiders`. Everything parsed here is raw: one row per transaction line, with
the SEC transaction code kept as filed. No filter drops a row in this module.

Flow: list accessions (daily index for finished days, Atom feed for days the index lacks),
then fetch each filing's `.txt` and parse its ownership XML. A parsed filing is cached by
accession (it never changes), so a rerun fetches only new filings.
"""

import json
import re
from datetime import date, datetime
from zoneinfo import ZoneInfo

from ..core import CacheInfo, Context
from ..errors import SourceError
from ._util import parse_number, xml_root

SOURCE = "sec_form4"
NY = ZoneInfo("America/New_York")
INDEX_URL = "https://www.sec.gov/Archives/edgar/daily-index/{year}/QTR{quarter}/form.{day}.idx"
FEED_URL = "https://www.sec.gov/cgi-bin/browse-edgar"
FILING_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{accession}.txt"
INDEX_TTL = 6 * 3600
FEED_TTL = 300
FILING_TTL = 60 * 86400
FEED_PAGE = 100
FEED_MAX_START = 1900  # the SEC feed ends near 2,000 entries

_INDEX_LINE = re.compile(r"^4\s+.*?\s(\d{1,10})\s+(\d{8})\s+(edgar/data/\d+/(\d{10}-\d{2}-\d{6})\.txt)\s*$")
_ENTRY = re.compile(r"<entry>(.*?)</entry>", re.S)
_ENTRY_HREF = re.compile(r'href="https://www\.sec\.gov/Archives/edgar/data/(\d+)/\d+/(\d{10}-\d{2}-\d{6})-index\.htm"')
_ENTRY_UPDATED = re.compile(r"<updated>([^<]+)</updated>")
_ENTRY_ROLE = re.compile(r"<title>4 - .*?\((Issuer|Reporting)\)</title>", re.S)
_ACCEPTED = re.compile(r"<ACCEPTANCE-DATETIME>(\d{14})")
_XML_BLOCK = re.compile(r"<XML>\s*(.*?)\s*</XML>", re.S)


# ---- accession lists --------------------------------------------------------------------------


def parse_index(text: str) -> list[dict]:
    """Form 4 lines of a daily index: [{accession, cik, path}]. One filing has an Issuer line and a Reporting line."""
    out = []
    for line in text.splitlines():
        m = _INDEX_LINE.match(line.rstrip())
        if m:
            out.append({"accession": m.group(4), "cik": int(m.group(1)), "path": m.group(3)})
    return out


def fetch_index(ctx: Context, day: date) -> tuple[list[dict], CacheInfo]:
    """Daily index for `day`. NotFound or HTTP 403 means the SEC has not posted it (or it is a non-trading day)."""
    url = INDEX_URL.format(year=day.year, quarter=(day.month - 1) // 3 + 1, day=day.strftime("%Y%m%d"))
    key = f"{SOURCE}:index:{day.isoformat()}"
    if not ctx.no_cache:
        hit = ctx.cache.get_response(key, INDEX_TTL, ctx.now())
        if hit is not None:
            return json.loads(hit[0]), CacheInfo(True, hit[1])
    text = ctx.http.get(url, expect="text")
    if "Form Type" not in text:
        raise SourceError("SEC daily index has a different shape")
    items = parse_index(text)
    fetched = ctx.now()
    ctx.cache.put_response(key, SOURCE, json.dumps(items), fetched)
    return items, CacheInfo(False, fetched)


def parse_feed(text: str) -> list[dict]:
    """Atom entries: [{accession, cik, role, updated}]. `role` is Issuer or Reporting."""
    root = xml_root(text, "SEC Form 4 feed")
    if not root.tag.endswith("feed"):
        raise SourceError("SEC Form 4 feed has a different shape")
    out = []
    for entry in _ENTRY.findall(text):
        href = _ENTRY_HREF.search(entry)
        if not href:
            continue
        updated = _ENTRY_UPDATED.search(entry)
        role = _ENTRY_ROLE.search(entry)
        out.append(
            {
                "accession": href.group(2),
                "cik": int(href.group(1)),
                "role": role.group(1) if role else None,
                "updated": updated.group(1) if updated else None,
            }
        )
    return out


def fetch_feed(ctx: Context, stop_before: date) -> tuple[list[dict], CacheInfo | None]:
    """Newest Form 4 entries until an entry is older than `stop_before`. Paged, 100 per request."""
    collected, info, start = [], None, 0
    while start <= FEED_MAX_START:
        params = {
            "action": "getcurrent", "type": "4", "company": "", "dateb": "", "owner": "include",
            "start": str(start), "count": str(FEED_PAGE), "output": "atom",
        }
        text, info = ctx.fetch(FEED_URL, params, source=SOURCE, ttl=FEED_TTL, expect="text")
        entries = parse_feed(text)
        if not entries:
            break
        older = False
        for e in entries:
            day = (e["updated"] or "")[:10]
            if day and day < stop_before.isoformat():
                older = True
                continue
            collected.append({"accession": e["accession"], "cik": e["cik"], "path": None})
        if older or len(entries) < FEED_PAGE:
            break
        start += FEED_PAGE
    return collected, info


# ---- one filing -------------------------------------------------------------------------------


def _text(el, path):
    x = el.find(path)
    return x.text.strip() if x is not None and x.text and x.text.strip() else None


def _num(el, path):
    t = _text(el, path)
    if t is None:
        return None
    try:
        return parse_number(t)
    except ValueError:
        return None


def _flag(el, path) -> bool:
    return (_text(el, path) or "").lower() in ("1", "true")


def accepted_at(text: str) -> str | None:
    """SEC acceptance time (New York) as ISO 8601, from the SGML header."""
    m = _ACCEPTED.search(text)
    if not m:
        return None
    s = m.group(1)
    moment = datetime(int(s[:4]), int(s[4:6]), int(s[6:8]), int(s[8:10]), int(s[10:12]), int(s[12:14]), tzinfo=NY)
    return moment.isoformat(timespec="seconds")


def parse_filing(text: str, accession: str, cik: int) -> tuple[str | None, list[dict]]:
    """Return (acceptance time, rows). Rows keep the filed transaction code. Derivative lines start at line 1000."""
    filed = accepted_at(text)
    block = _XML_BLOCK.search(text)
    if not block:
        return filed, []
    root = xml_root(block.group(1), "Form 4 ownership XML")
    if root.tag != "ownershipDocument":
        raise SourceError("Form 4 XML has a different shape")
    symbol = (_text(root, "issuer/issuerTradingSymbol") or "").upper() or None
    issuer = _text(root, "issuer/issuerName")
    issuer_cik = _text(root, "issuer/issuerCik")
    owners = root.findall("reportingOwner")
    names = "; ".join(filter(None, (_text(o, "reportingOwnerId/rptOwnerName") for o in owners)))
    titles, roles = [], []
    for o in owners:
        rel = o.find("reportingOwnerRelationship")
        if rel is None:
            continue
        t = _text(rel, "officerTitle")
        if t:
            titles.append(t)
        for flag, label in (("isOfficer", "Officer"), ("isDirector", "Director"), ("isTenPercentOwner", "10% owner"), ("isOther", "Other")):
            if _flag(rel, flag):
                roles.append(label)
    base = {
        "symbol": symbol,
        "issuer": issuer,
        "issuerCik": issuer_cik,
        "insider": names or None,
        "title": ", ".join(dict.fromkeys(titles)) or None,
        "roles": list(dict.fromkeys(roles)),
        "accession": accession,
        "filedAt": filed,
    }
    rows = []
    for table, tag, offset in (("nonDerivative", "nonDerivativeTable/nonDerivativeTransaction", 0), ("derivative", "derivativeTable/derivativeTransaction", 1000)):
        for i, t in enumerate(root.findall(tag)):
            shares = _num(t, "transactionAmounts/transactionShares/value")
            price = _num(t, "transactionAmounts/transactionPricePerShare/value")
            rows.append(
                {
                    **base,
                    "line": offset + i,
                    "table": table,
                    "securityTitle": _text(t, "securityTitle/value"),
                    "txnDate": _text(t, "transactionDate/value"),
                    "code": _text(t, "transactionCoding/transactionCode"),
                    "acquiredDisposed": _text(t, "transactionAmounts/transactionAcquiredDisposedCode/value"),
                    "shares": shares,
                    "price": price,
                    "value": round(shares * price, 2) if shares is not None and price is not None else None,
                    "ownedAfter": _num(t, "postTransactionAmounts/sharesOwnedFollowingTransaction/value"),
                    "ownership": _text(t, "ownershipNature/directOrIndirectOwnership/value"),
                    "url": f"https://www.sec.gov/Archives/edgar/data/{cik}/{accession.replace('-', '')}/{accession}-index.htm",
                    "source": SOURCE,
                    "asOf": filed,
                }
            )
    return filed, rows


def load_filing(ctx: Context, accession: str, cik: int, path: str | None) -> tuple[list[dict], bool]:
    """Return (rows, from_cache). The parsed rows are cached by accession."""
    key = f"{SOURCE}:filing:{accession}"
    if not ctx.no_cache:
        hit = ctx.cache.get_response(key, FILING_TTL, ctx.now())
        if hit is not None:
            return json.loads(hit[0]), True
    url = f"https://www.sec.gov/Archives/{path}" if path else FILING_URL.format(cik=cik, accession=accession)
    text = ctx.http.get(url, expect="text")
    _, rows = parse_filing(text, accession, cik)
    ctx.cache.put_response(key, SOURCE, json.dumps(rows), ctx.now())
    return rows, False


__all__ = ["SOURCE", "parse_index", "parse_feed", "parse_filing", "fetch_index", "fetch_feed", "load_filing"]
