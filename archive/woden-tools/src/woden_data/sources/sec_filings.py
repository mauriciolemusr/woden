"""SEC filings per CIK: `data.sec.gov/submissions` (primary), the EDGAR company atom feed (named backup).

Used by `company-news`, `sec-filings`, `earnings-results` and `news-scan`.
Both sources are SEC pages and need no key. SEC host pace is set in `http.HOSTS` (5 requests a second at most).
Existing functions of `sources/sec.py` are not changed; this module only adds.
"""

import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from ..core import CacheInfo, Context
from ..errors import ConfigError, DataError, DeadlineExceeded, SourceError, UsageError
from ._util import fetch_checked, xml_root

SOURCE = "sec_submissions"
SOURCE_ATOM = "sec_edgar_atom"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
ATOM_URL = "https://www.sec.gov/cgi-bin/browse-edgar"
ARCHIVE_INDEX = "https://www.sec.gov/Archives/edgar/data/{cik}/{nodash}/{accn}-index.htm"
TTL = 600
KEEP_ROWS = 400  # newest filings kept per company in the cache
ATOM_COUNT = 100

# 8-K items the Woden bot cares about. Source: blueprint §3b.
WATCH_8K_ITEMS = ("1.01", "2.02", "5.02", "7.01", "8.01")
ITEM_TEXT = {
    "1.01": "material agreement", "1.02": "agreement ended", "2.01": "acquisition or disposal", "2.02": "results of operations",
    "2.03": "new debt", "3.01": "listing notice", "3.02": "unregistered sale of shares", "4.02": "financials not reliable",
    "5.01": "change in control", "5.02": "officer or director change", "5.03": "bylaw change", "5.07": "shareholder vote",
    "7.01": "Regulation FD", "8.01": "other events", "9.01": "financial statements and exhibits",
}
EIGHT_K = ("8-K", "8-K/A")
FOREIGN_CURRENT = ("6-K", "6-K/A")
FORM_4 = ("4", "4/A")
BENEFICIAL = ("SC 13D", "SC 13D/A", "SC 13G", "SC 13G/A", "SCHEDULE 13D", "SCHEDULE 13D/A", "SCHEDULE 13G", "SCHEDULE 13G/A")
OFFERING = ("S-1", "S-1/A", "S-1MEF", "F-1", "F-1/A", "F-1MEF", "S-3", "S-3/A", "424B1", "424B2", "424B3", "424B4", "424B5", "424B7", "424B8")
PERIODIC = ("10-Q", "10-K", "20-F", "40-F", "10-Q/A", "10-K/A")
_ITEM_NUMBER = re.compile(r"(?<![\d.])\d\.\d{2}(?!\d)")  # the atom text runs words in: "items 2.02, 7.01and9.01"

TABLE_SQL = """
CREATE TABLE IF NOT EXISTS filings (
    accn TEXT PRIMARY KEY,
    symbol TEXT,
    cik INTEGER,
    company TEXT,
    form TEXT NOT NULL,
    filed TEXT,
    accepted_at TEXT,
    items TEXT,
    codes TEXT,
    url TEXT,
    source TEXT,
    first_seen TEXT NOT NULL
)
"""


# ---- parsing -----------------------------------------------------------------------------------


def archive_url(cik: int, accn: str, doc: str | None = None) -> str:
    nodash = accn.replace("-", "")
    if doc:
        return f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{nodash}/{doc.split('/')[-1]}"
    return ARCHIVE_INDEX.format(cik=int(cik), nodash=nodash, accn=accn)


def _utc(text: str | None) -> datetime | None:
    text = (text or "").strip()
    if not text:
        return None
    try:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment.astimezone(timezone.utc) if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def item_numbers(text: str | None) -> list[str]:
    return list(dict.fromkeys(_ITEM_NUMBER.findall(text or "")))


def parse_submissions(data) -> dict:
    """Return {cik, company, rows}. A row: form, filed, accepted_at (ISO UTC), accn, items[], doc, url.

    Raise SourceError when the reply has another shape.
    """
    recent = data.get("filings", {}).get("recent") if isinstance(data, dict) and isinstance(data.get("filings"), dict) else None
    need = ("form", "filingDate", "accessionNumber")
    if not isinstance(recent, dict) or not all(isinstance(recent.get(k), list) for k in need):
        raise SourceError("SEC submissions reply has no recent filings lists (the shape changed)")
    try:
        cik = int(data.get("cik"))
    except (TypeError, ValueError):
        raise SourceError("SEC submissions reply has no CIK (the shape changed)") from None

    def col(name, i):
        values = recent.get(name)
        return values[i] if isinstance(values, list) and i < len(values) else None

    rows = []
    for i, (form, filed, accn) in enumerate(zip(recent["form"], recent["filingDate"], recent["accessionNumber"])):
        if i >= KEEP_ROWS:
            break
        accepted = _utc(col("acceptanceDateTime", i))
        doc = col("primaryDocument", i)
        rows.append(
            {
                "form": str(form), "filed": str(filed), "accn": str(accn),
                "accepted_at": accepted.isoformat() if accepted else None,
                "items": item_numbers(col("items", i)),
                "doc": doc, "url": archive_url(cik, str(accn), doc if doc and not doc.startswith("xsl") else None),
            }
        )
    return {"cik": cik, "company": str(data.get("name") or ""), "rows": rows}


def parse_atom(text: str, cik: int) -> dict:
    """Same shape as `parse_submissions`, from the EDGAR company atom feed."""
    root = xml_root(text, "EDGAR company atom feed")
    if not root.tag.endswith("feed"):
        raise SourceError("EDGAR company atom feed is not an atom feed (the shape changed)")

    def local(el):
        return el.tag.rsplit("}", 1)[-1]

    company = ""
    for el in root.iter():
        if local(el) == "conformed-name":
            company = (el.text or "").strip()
            break
    rows = []
    for entry in (e for e in root if local(e) == "entry"):
        fields = {local(el): (el.text or "").strip() for el in entry.iter() if len(el) == 0}
        accn, form = fields.get("accession-number"), fields.get("filing-type")
        if not accn or not form:
            continue
        updated = _utc(fields.get("updated"))
        rows.append(
            {
                "form": form, "filed": fields.get("filing-date", ""), "accn": accn,
                "accepted_at": updated.isoformat() if updated else None,
                "items": item_numbers(fields.get("items-desc")),
                "doc": None, "url": fields.get("filing-href") or archive_url(cik, accn),
            }
        )
    if not rows and "<entry" in text:
        raise SourceError("EDGAR company atom feed entries have no accession number (the shape changed)")
    return {"cik": int(cik), "company": company, "rows": rows}


# ---- loading -----------------------------------------------------------------------------------


def _cached(ctx: Context, key: str):
    if ctx.no_cache:
        return None
    hit = ctx.cache.get_response(key, TTL, ctx.now())
    if hit is None:
        return None
    return json.loads(hit[0]), CacheInfo(True, hit[1])


def load_submissions(ctx: Context, cik: int) -> tuple[dict, CacheInfo]:
    """The slim submissions of one CIK. The cache keeps the parsed rows, not the multi-MB reply."""
    key = f"{SOURCE}:slim1:{int(cik):010d}"
    hit = _cached(ctx, key)
    if hit is not None:
        return hit
    parsed = parse_submissions(ctx.http.get(SUBMISSIONS_URL.format(cik=int(cik))))
    fetched = ctx.now()
    ctx.cache.put_response(key, SOURCE, json.dumps(parsed), fetched)
    return parsed, CacheInfo(False, fetched)


def load_atom(ctx: Context, cik: int) -> tuple[dict, CacheInfo]:
    params = {"action": "getcompany", "CIK": f"{int(cik):010d}", "type": "", "dateb": "", "owner": "include",
              "count": str(ATOM_COUNT), "output": "atom"}
    return fetch_checked(
        ctx, ATOM_URL, params, source=SOURCE_ATOM, ttl=TTL, expect="text", parse=lambda text: parse_atom(text, cik)
    )


def load(ctx: Context, cik: int, force_fallback: bool = False) -> dict:
    """Return {cik, company, rows, source, asOf, fallback}. The atom feed runs when the submissions fail or when forced."""
    fallback = None
    if not force_fallback:
        try:
            data, info = load_submissions(ctx, cik)
            return {**data, "source": SOURCE, "fetched_at": info.fetched_at, "fallback": None}
        except (ConfigError, UsageError, DeadlineExceeded):
            raise
        except DataError as primary:
            fallback = {"from": SOURCE, "reason": primary.reason, "to": SOURCE_ATOM}
    else:
        fallback = {"from": SOURCE, "reason": "forced by --force-fallback", "to": SOURCE_ATOM}
    data, info = load_atom(ctx, cik)
    return {**data, "source": SOURCE_ATOM, "fetched_at": info.fetched_at, "fallback": fallback}


def find_cik(ctx: Context, symbol: str) -> int | None:
    from . import sec

    cik, _info = sec.load_cik(ctx, symbol)
    return cik


# ---- classification ----------------------------------------------------------------------------


def category(form: str) -> str:
    if form in EIGHT_K:
        return "8-K"
    if form in FOREIGN_CURRENT:
        return "6-K"
    if form in FORM_4:
        return "form4"
    if form in BENEFICIAL:
        return "13D/G"
    if form in OFFERING:
        return "offering"
    if form in PERIODIC:
        return "periodic"
    return "other"


def wanted_by_form(row: dict) -> bool:
    """The form filter of `sec-filings`: an 8-K needs one of WATCH_8K_ITEMS. Form 4 passes here; its code is checked later."""
    cat = category(row["form"])
    if cat == "8-K":
        return any(i in WATCH_8K_ITEMS for i in row["items"])
    return cat in ("6-K", "form4", "13D/G", "offering", "periodic")


def describe(row: dict) -> str:
    items = row.get("items") or []
    if category(row["form"]) == "8-K" and items:
        return f"{row['form']} items " + ", ".join(f"{i} ({ITEM_TEXT[i]})" if i in ITEM_TEXT else i for i in items)
    return row["form"]


def exhibit_99_link(index_html: str, cik: int, accn: str) -> str | None:
    """The first EX-99.1 document in a filing index page, as a full URL. None when the page lists none."""
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", index_html, re.S | re.I):
        if re.search(r">\s*EX-99\.1\s*<", row, re.I):
            match = re.search(r'href="(/Archives/edgar/data/[^"]+)"', row, re.I)
            if match:
                path = re.sub(r"^/ix\?doc=", "", match.group(1))
                return "https://www.sec.gov" + path
    return None


# ---- the filings table -------------------------------------------------------------------------


def store(path: str | Path, rows: list[dict], now: datetime) -> dict:
    """Insert rows (key accn) into table `filings` of the SQLite file at `path`; the table is created when missing.

    Existing rows are never changed. Return {path, inserted, existing, newAccn: [accn...]}.
    """
    try:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(str(path), timeout=10)
    except (sqlite3.Error, OSError):
        raise ConfigError("cannot open the filings database file") from None
    try:
        con.execute(TABLE_SQL)
        new = []
        for r in rows:
            cur = con.execute(
                "INSERT OR IGNORE INTO filings (accn, symbol, cik, company, form, filed, accepted_at, items, codes, url, source, first_seen) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (r["accn"], r.get("symbol"), r.get("cik"), r.get("company"), r["form"], r.get("filed"), r.get("accepted_at"),
                 ",".join(r.get("items") or []) or None, r.get("codes") or None, r.get("url"), r.get("source"),
                 now.astimezone(timezone.utc).isoformat(timespec="seconds")),
            )
            if cur.rowcount:
                new.append(r["accn"])
        con.commit()
    except sqlite3.Error:
        raise ConfigError("cannot write the filings table") from None
    finally:
        con.close()
    return {"path": str(path), "inserted": len(new), "existing": len(rows) - len(new), "newAccn": new}


def known(path: str | Path, accns: list[str]) -> set[str]:
    """Accession numbers already in table `filings`. An absent file or table gives an empty set."""
    try:
        con = sqlite3.connect(f"file:{Path(path).as_posix()}?mode=ro", uri=True, timeout=10)
    except sqlite3.Error:
        return set()
    try:
        found: set[str] = set()
        for i in range(0, len(accns), 500):
            chunk = accns[i : i + 500]
            marks = ",".join("?" * len(chunk))
            found.update(r[0] for r in con.execute(f"SELECT accn FROM filings WHERE accn IN ({marks})", chunk))
        return found
    except sqlite3.Error:
        return set()
    finally:
        con.close()
