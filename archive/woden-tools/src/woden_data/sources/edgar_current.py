"""EDGAR current filings (atom feed): the newest S-1, S-1/A, F-1, F-1/A and 424B4 filings, whatever the company.

`www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&type=<FORM>&output=atom`. It works when the full-text
search is down and needs no company name. One request per form type. The SEC host policy (placeholder UA, 0.2 s gap) applies.
The feed holds the latest filings only (about 40 to 100 entries per request), so it is a "what was filed lately" list,
not a history. The `type` filter is a prefix match: `S-1` also returns `S-1/A`.
"""

import re

from ..core import Context
from ..errors import ConfigError, DataError, SourceError, UsageError
from ._util import fetch_checked, strip_html, xml_root

SOURCE = "sec_edgar_current"
URL = "https://www.sec.gov/cgi-bin/browse-edgar"
FORM_TYPES = ("S-1", "S-1/A", "F-1", "424B4")
KEEP = {"S-1", "S-1/A", "F-1", "F-1/A", "424B4"}
COUNT = 100
TTL = 600

_TITLE = re.compile(r"^(?P<form>\S+)\s+-\s+(?P<company>.+?)\s+\((?P<cik>\d{4,10})\)\s+\((?P<role>[^)]*)\)\s*$")
_FILED = re.compile(r"Filed:\s*(\d{4}-\d{2}-\d{2})")
_ACCN = re.compile(r"AccNo:\s*(\d{10}-\d{2}-\d{6})")


def parse(text: str) -> list[dict]:
    """Rows of one atom feed. An empty feed is a valid answer. Raise SourceError when it is not an atom feed."""
    root = xml_root(text, "EDGAR current filings")
    if not root.tag.endswith("feed"):
        raise SourceError("EDGAR current filings is not an atom feed (the shape changed)")
    rows: list[dict] = []
    for entry in root:
        if not entry.tag.endswith("entry"):
            continue
        fields = {child.tag.rsplit("}", 1)[-1]: child for child in entry}
        title = strip_html(fields["title"].text) if "title" in fields else ""
        m = _TITLE.match(title)
        if not m:
            continue
        summary = strip_html(fields["summary"].text) if "summary" in fields else ""
        filed, accn = _FILED.search(summary), _ACCN.search(summary)
        link = fields.get("link")
        updated = (fields["updated"].text or "").strip() if "updated" in fields else None
        if not (filed and accn):
            raise SourceError("EDGAR current filings entry lacks a filing date or accession (the shape changed)")
        rows.append({
            "form": m["form"], "company": m["company"].strip(), "cik": int(m["cik"]), "role": m["role"],
            "filed": filed.group(1), "accn": accn.group(1),
            "url": link.get("href") if link is not None else None, "updated": updated,
        })
    return rows


def fetch_form(ctx: Context, form: str) -> list[dict]:
    params = {"action": "getcurrent", "type": form, "owner": "include", "count": str(COUNT), "output": "atom"}
    rows, _info = fetch_checked(ctx, URL, params, source=SOURCE, ttl=TTL, expect="text", parse=parse)
    return rows


def collect(ctx: Context) -> tuple[list[dict], list[dict]]:
    """Return (rows de-duplicated by accession and sorted newest first, failures [{form, reason}]). Raise when every form failed."""
    seen: dict[str, dict] = {}
    failures: list[dict] = []
    first: DataError | None = None
    for form in FORM_TYPES:
        try:
            got = fetch_form(ctx, form)
        except (ConfigError, UsageError):
            raise
        except DataError as error:
            failures.append({"form": form, "reason": error.reason})
            first = first or error
            continue
        for row in got:
            if row["form"] in KEEP:
                seen.setdefault(row["accn"], row)
    if first is not None and len(failures) == len(FORM_TYPES):
        raise first
    rows = sorted(seen.values(), key=lambda r: (r["filed"], r["updated"] or "", r["accn"]), reverse=True)
    return rows, failures
