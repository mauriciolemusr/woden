"""ApeWisdom: retail mention rank, read page by page until the symbol is found."""

from .. import output
from ..core import Context
from ..errors import DataError, SourceError
from ._util import fetch_checked, parse_number

SOURCE = "apewisdom"
URL = "https://apewisdom.io/api/v1.0/filter/all-stocks/page/{page}"
TTL = 15 * 60
MAX_PAGES = 3


def _int(value) -> int | None:
    try:
        number = parse_number(value)
    except ValueError:
        return None
    return int(number) if number is not None else None


def _row(raw: dict) -> dict:
    mentions, before = _int(raw.get("mentions")), _int(raw.get("mentions_24h_ago"))
    change = None
    if mentions is not None and before:
        change = round((mentions - before) / before * 100, 2)
    return {
        "rank": _int(raw.get("rank")),
        "name": raw.get("name"),
        "mentions": mentions,
        "mentions24hAgo": before,
        "mentionsChangePct": change,
        "upvotes": _int(raw.get("upvotes")),
        "rank24hAgo": _int(raw.get("rank_24h_ago")),
    }


def _check(data):
    results = data.get("results") if isinstance(data, dict) else None
    if not isinstance(results, list):
        raise SourceError("ApeWisdom reply has no results list (the shape changed)")
    for raw in results:
        if not isinstance(raw, dict) or "ticker" not in raw:
            raise SourceError("ApeWisdom row has no ticker (the shape changed)")
    return data


def read(ctx: Context, symbol: str) -> tuple[dict, list[str], list[dict]]:
    """Return (block, warnings, missing). Raise when page 1 fails. A later page that fails goes to missing."""
    warnings: list[str] = []
    missing: list[dict] = []
    pages_read, total_pages, found, fetched, hits = 0, None, None, [], []
    for page in range(1, MAX_PAGES + 1):
        try:
            data, info = fetch_checked(ctx, URL.format(page=page), None, source=SOURCE, ttl=TTL, parse=_check)
            results = data["results"]
        except DataError as error:  # a failed page ends the read; the pages read stay valid
            if page == 1:
                raise  # nothing was read: the whole sub-source failed
            missing.append({"source": SOURCE, "reason": f"page {page}: {error.reason}"})
            break
        pages_read += 1
        fetched.append(info.fetched_at)
        hits.append(info.hit)
        pages = _int(data.get("pages"))
        total_pages = pages if pages is not None else total_pages
        found = next((r for r in results if str(r["ticker"]).upper() == symbol), None)
        if found is not None or (total_pages is not None and page >= total_pages):
            break
    block = {
        "source": SOURCE,
        "asOf": output.iso_ny(min(fetched)),
        "found": found is not None,
        "pagesRead": pages_read,
        "totalPages": total_pages,
        **(_row(found) if found is not None else {k: None for k in _row({})}),
        "cache": {"hit": all(hits), "fetchedAt": output.iso_ny(min(fetched))},
    }
    if found is None:
        warnings.append(f"apewisdom: {symbol} is not in the {pages_read} page(s) read; rank and mentions are null")
    elif block["mentionsChangePct"] is None:
        warnings.append("apewisdom: no mentions 24 hours ago; mentionsChangePct is null")
    return block, warnings, missing


# Used by `mentions.read_all` (the scanner). The same code as `read` uses.
to_int = _int
parse_row = _row
check_page = _check
