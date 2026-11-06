"""EDGAR filings by company name: full-text search (primary) and per-CIK submissions (named backup).

Primary: `efts.sec.gov/LatestSearch/rest/search-index` with the company name as a phrase and the forms
S-1, S-1/A, F-1, F-1/A, 424B4. A full-text hit can be a filing of ANOTHER company that only mentions the
name, so a hit counts only when a display name of the filer holds the watched name (`match: "fts_company_name"`).
The other hits are counted in `mentionOnly` and never become rows.

Backup (also used by `--force-fallback`): `data.sec.gov/submissions/CIK##########.json` when the CIK is
known (`match: "cik"`), else the EDGAR company search atom feed to find CIKs by name, then submissions
for each CIK whose registered name holds the watched name (`match: "company_search"`).

Every host here is on the SEC policy (placeholder contact user agent, paced). Rows:
`form, filed, accn, url, company, cik, match`.
"""

import re

from ..core import Context
from ..errors import NotFound, SourceError
from ._util import fetch_checked, xml_root

SOURCE = "sec_edgar_fts"
SOURCE_BACKUP = "sec_edgar_submissions"
FTS_URL = "https://efts.sec.gov/LatestSearch/rest/search-index"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
COMPANY_SEARCH_URL = "https://www.sec.gov/cgi-bin/browse-edgar"
ARCHIVE_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{nodash}/{doc}"
FORMS = ("S-1", "S-1/A", "F-1", "F-1/A", "424B4")
TTL = 1800
MAX_COMPANY_CIKS = 3


def filing_url(cik: int, accn: str, doc: str | None) -> str:
    nodash = accn.replace("-", "")
    if doc:
        return ARCHIVE_URL.format(cik=int(cik), nodash=nodash, doc=doc)
    return f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{nodash}/"


def _holds(display: str, name: str) -> bool:
    return name.lower() in display.lower()


def parse_fts(data, name: str) -> tuple[list[dict], int]:
    """Return (rows whose filer name holds `name`, count of hits that only mention it). Raise SourceError on a bad shape."""
    hits = data.get("hits") if isinstance(data, dict) else None
    hits = hits.get("hits") if isinstance(hits, dict) else None
    if not isinstance(hits, list):
        raise SourceError("EDGAR full-text reply has no hits list (the shape changed)")
    rows: list[dict] = []
    mention_only = 0
    for hit in hits:
        src = hit.get("_source") if isinstance(hit, dict) else None
        if not isinstance(src, dict):
            raise SourceError("EDGAR full-text hit has no _source (the shape changed)")
        form, filed, accn = src.get("form"), src.get("file_date"), src.get("adsh")
        if not (isinstance(form, str) and isinstance(filed, str) and isinstance(accn, str)):
            raise SourceError("EDGAR full-text hit lacks form, file_date or adsh (the shape changed)")
        if form not in FORMS:
            continue
        names = [n for n in (src.get("display_names") or []) if isinstance(n, str)]
        ciks = [c for c in (src.get("ciks") or []) if isinstance(c, str) and c.isdigit()]
        matched = [i for i, n in enumerate(names) if _holds(n, name)]
        if not matched:
            mention_only += 1
            continue
        i = matched[0]
        company = re.sub(r"\s*\(CIK[^)]*\)\s*$", "", names[i]).strip()
        cik = int(ciks[i]) if i < len(ciks) else (int(ciks[0]) if ciks else None)
        doc = hit.get("_id", "").split(":", 1)[1] if ":" in str(hit.get("_id", "")) else None
        rows.append({
            "form": form, "filed": filed, "accn": accn,
            "url": filing_url(cik, accn, doc) if cik is not None else None,
            "company": company, "cik": cik, "match": "fts_company_name",
        })
    return rows, mention_only


def search(ctx: Context, name: str, start: str, end: str) -> tuple[list[dict], int]:
    """Full-text search for `name` between two dates (YYYY-MM-DD). Return (rows, mention-only count)."""
    params = {
        "q": f'"{name}"', "forms": ",".join(FORMS), "dateRange": "custom", "startdt": start, "enddt": end,
    }
    (rows, mentions), _info = fetch_checked(
        ctx, FTS_URL, params, source=SOURCE, ttl=TTL, parse=lambda body: parse_fts(body, name)
    )
    return rows, mentions


# ---- backup: submissions --------------------------------------------------------------


def parse_submissions(data, since: str, name: str | None = None, match: str = "cik") -> list[dict]:
    """Rows for the wanted forms filed on or after `since`. With `name`, the registered name must hold it."""
    if not isinstance(data, dict) or not isinstance(data.get("filings"), dict):
        raise SourceError("SEC submissions reply has no filings block (the shape changed)")
    recent = data["filings"].get("recent")
    need = ("form", "filingDate", "accessionNumber")
    if not isinstance(recent, dict) or not all(isinstance(recent.get(k), list) for k in need):
        raise SourceError("SEC submissions reply has no recent filings lists (the shape changed)")
    company = str(data.get("name") or "")
    if name is not None and not _holds(company, name):
        return []
    try:
        cik = int(data.get("cik"))
    except (TypeError, ValueError):
        raise SourceError("SEC submissions reply has no CIK (the shape changed)") from None
    docs = recent.get("primaryDocument") if isinstance(recent.get("primaryDocument"), list) else []
    rows = []
    for i, (form, filed, accn) in enumerate(zip(recent["form"], recent["filingDate"], recent["accessionNumber"])):
        if form in FORMS and filed >= since:
            rows.append({
                "form": form, "filed": filed, "accn": accn,
                "url": filing_url(cik, accn, docs[i] if i < len(docs) else None),
                "company": company, "cik": cik, "match": match,
            })
    return rows


def submissions(ctx: Context, cik: int, since: str, name: str | None = None, match: str = "cik") -> list[dict]:
    rows, _info = fetch_checked(
        ctx, SUBMISSIONS_URL.format(cik=int(cik)), None, source=SOURCE_BACKUP, ttl=TTL,
        parse=lambda body: parse_submissions(body, since, name, match),
    )
    return rows


def parse_company_search(text: str) -> list[int]:
    """CIKs in the EDGAR company-search atom feed. An empty feed is a valid answer (no such registrant)."""
    root = xml_root(text, "EDGAR company search")
    if not root.tag.endswith("feed"):
        raise SourceError("EDGAR company search is not an atom feed (the shape changed)")
    found: list[int] = []
    for el in root.iter():
        if el.tag.rsplit("}", 1)[-1] == "cik" and (el.text or "").strip().isdigit():
            found.append(int(el.text.strip()))
    return list(dict.fromkeys(found))


def find_ciks(ctx: Context, name: str) -> list[int]:
    params = {"company": name, "owner": "include", "count": "10", "action": "getcompany", "output": "atom"}
    ciks, _info = fetch_checked(
        ctx, COMPANY_SEARCH_URL, params, source=SOURCE_BACKUP, ttl=TTL, parse=parse_company_search, expect="text"
    )
    return ciks[:MAX_COMPANY_CIKS]


def backup(ctx: Context, name: str, cik: int | None, since: str) -> list[dict]:
    """The backup path for one watched company."""
    if cik is not None:
        return submissions(ctx, cik, since)
    rows: list[dict] = []
    for found in find_ciks(ctx, name):
        try:
            rows.extend(submissions(ctx, found, since, name=name, match="company_search"))
        except NotFound:
            continue
    return rows
