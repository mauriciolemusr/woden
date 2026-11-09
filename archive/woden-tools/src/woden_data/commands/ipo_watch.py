"""`ipo-watch [--watch-file F] [--since D] [--force-fallback]`: S-1, S-1/A, F-1, F-1/A, 424B4 filings by company name,
plus the Nasdaq IPO calendar rows (priced, upcoming, filed) for the same names.

The watch list is a JSON file (default `workspace/state/ipo_watch.json`, created with Anthropic (CIK 2130357)
and Anduril when missing). EDGAR full-text search is the primary source. When it fails, or with
`--force-fallback`, the command uses the per-CIK submissions feed (CIK known) or the EDGAR company search
(CIK unknown) as the named backup. The Nasdaq IPO calendar has no backup: a failure goes to `missing`.

Lane scF (2026-11-09): the full-text search now uses the working path `efts.sec.gov/LATEST/search-index` (the old
`LatestSearch/rest/search-index` path answered 403 for every user agent). Two lists are new:
`currentFilings` = the newest S-1, S-1/A, F-1, 424B4 filings of ANY company (EDGAR current-filings atom feed, 4 requests;
`watch` is set when a watched name matches), and `ipoUpcoming` / `ipoPricedRecent` = every Nasdaq calendar deal that is
upcoming or priced in the last 30 days, not only the watched names. `ipoCalendar` stays the watched-name rows only, so
it is empty when no watched company has a deal on the calendar.

Filing row: `form, filed, accn, url, company, cik, match` plus `watch`, `key`, `event_id`, `source`, `asOf`.
IPO calendar row event ids: `<KEY>_LISTING_<date>` (priced), `<KEY>_PRICING_<date>` (expected pricing date), else `<KEY>_IPO<STATUS>_<deal>`.
For Anthropic (key ANT) these are `ANT_LISTING_<YYYY-MM-DD>` and `ANT_PRICING_<YYYY-MM-DD>`.
`match` is `fts_company_name`, `cik` or `company_search`.
"""

import json
from datetime import date, timedelta
from pathlib import Path

from .. import output
from ..core import Context, Result
from ..errors import DataError, UsageError
from ..sources import edgar_current, edgar_fts, nasdaq_ipo
from ..sources._cal import CT, to_ct
from ..sources._util import attempt
from . import _calendar

NAME = "ipo-watch"
HELP = "IPO watch: EDGAR S-1/F-1/424B4 filings by company name (full-text search; backup submissions), the newest S-1/F-1/424B4 of any company, + Nasdaq IPO calendar."
DEFAULT_SINCE_DAYS = 120
RECENT_PRICED_DAYS = 30


def add_arguments(parser) -> None:
    parser.add_argument("--watch-file", metavar="FILE", default=None, help="JSON watch list (default workspace/state/ipo_watch.json; created if missing)")
    parser.add_argument("--workspace", metavar="DIR", default=None, help="the Woden workspace folder (default: the live one)")
    parser.add_argument("--since", metavar="YYYY-MM-DD", default=None, help=f"first filing date (default today - {DEFAULT_SINCE_DAYS} days)")
    parser.add_argument("--force-fallback", action="store_true", help="skip the EDGAR full-text search; use the submissions / company-search backup")


def _stamp(ctx: Context) -> str:
    return to_ct(ctx.now()).isoformat(timespec="seconds")


def filing_event_id(key: str, row: dict) -> str:
    return f"{key}_{_calendar.form_key(row['form'])}_{row['accn']}"


def ipo_event_id(key: str, row: dict) -> str:
    """Event id of a Nasdaq IPO calendar row.

    `<KEY>_LISTING_<date>` when the deal is priced (listed) and `<KEY>_PRICING_<date>` when it has an expected pricing date.
    The memory register matches `ANT_LISTING*`. A filed deal, or a row with no date, keeps `<KEY>_IPO<STATUS>_<deal>`.
    """
    if row.get("date") and row["status"] == "priced":
        return f"{key}_LISTING_{row['date']}"
    if row.get("date") and row["status"] == "upcoming":
        return f"{key}_PRICING_{row['date']}"
    return f"{key}_IPO{row['status'].upper()}_{row['dealId'] or row['company']}"


def collect(
    ctx: Context, watch: list[dict], since: date, today: date, *,
    force_fallback: bool = False, planted: list[dict] | None = None, nasdaq: bool = True,
) -> dict:
    """Return {filings, ipoRows, ipoUpcoming, ipoPricedRecent, currentFilings, warnings, missing, sources, errors}.

    `planted` is a list of full-text hit objects (test mode): they go through the same parser and no request is sent.
    """
    warnings: list[str] = []
    missing: list[dict] = []
    errors: list[DataError] = []
    filings: list[dict] = []
    ipo_rows: list[dict] = []
    ipo_upcoming: list[dict] = []
    ipo_priced_recent: list[dict] = []
    current_filings: list[dict] = []
    sources: list[dict] = []
    stamp = _stamp(ctx)
    start, end = since.isoformat(), today.isoformat()

    for entry in watch:
        name, key, cik = entry["name"], entry["key"], entry["cik"]
        rows: list[dict] | None = None
        method = None
        if planted is not None:
            rows, _mentions = edgar_fts.parse_fts({"hits": {"hits": planted}}, name)
            method = "planted"
        else:
            if not force_fallback:
                got, error = attempt(edgar_fts.search, ctx, name, start, end)
                if error is None:
                    rows, mentions = got
                    method = edgar_fts.SOURCE
                    if mentions:
                        warnings.append(f"{name}: {mentions} full-text hit(s) only mention the name in another company's filing; left out")
                else:
                    warnings.append(f"PRIMARY FAILED ({error.reason}); {name}: using backup source {edgar_fts.SOURCE_BACKUP}")
            else:
                warnings.append(f"FORCED FALLBACK: {name} read from backup source {edgar_fts.SOURCE_BACKUP}")
            if rows is None:
                got, error = attempt(edgar_fts.backup, ctx, name, cik, start)
                if error is not None:
                    errors.append(error)
                    missing.append({"source": edgar_fts.SOURCE_BACKUP, "item": name, "reason": error.reason})
                    sources.append({"watch": name, "source": edgar_fts.SOURCE_BACKUP, "status": "failed", "reason": error.reason})
                    continue
                rows, method = got, edgar_fts.SOURCE_BACKUP
        sources.append({"watch": name, "source": method, "status": "ok", "asOf": stamp})
        for row in sorted(rows, key=lambda r: (r["filed"], r["accn"]), reverse=True):
            row.update({"watch": name, "key": key, "source": method, "asOf": stamp, "event_id": filing_event_id(key, row)})
            filings.append(row)

    if nasdaq and planted is None:
        names = [(e["name"], e["key"]) for e in watch]
        month_rows: list[dict] = []
        ok = False
        for month in nasdaq_ipo.months(today, 1):
            got, error = attempt(nasdaq_ipo.fetch_month, ctx, month)
            if error is not None:
                errors.append(error)
                missing.append({"source": nasdaq_ipo.SOURCE, "item": month, "reason": error.reason})
                continue
            ok = True
            month_rows.extend(got[0])
        sources.append({"source": nasdaq_ipo.SOURCE, "status": "ok" if ok else "failed", "asOf": stamp})
        seen: set[str] = set()
        for row in month_rows:
            for name, key in names:
                if name.lower() in row["company"].lower() and row["status"] in ("priced", "upcoming", "filed"):
                    event_id = ipo_event_id(key, row)
                    if event_id in seen:
                        continue
                    seen.add(event_id)
                    ipo_rows.append({**row, "watch": name, "key": key, "event_id": event_id, "asOf": stamp})
        recent_from = (today - timedelta(days=RECENT_PRICED_DAYS)).isoformat()
        listed: set[tuple] = set()
        for row in month_rows:
            ident = (row["status"], row.get("dealId") or row["company"], row.get("date"))
            if ident in listed:
                continue
            listed.add(ident)
            if row["status"] == "upcoming":
                ipo_upcoming.append({**row, "asOf": stamp})
            elif row["status"] == "priced" and row.get("date") and row["date"] >= recent_from:
                ipo_priced_recent.append({**row, "asOf": stamp})
        ipo_upcoming.sort(key=lambda r: r.get("date") or "")
        ipo_priced_recent.sort(key=lambda r: r.get("date") or "", reverse=True)
        # EDGAR current-filings feed: S-1 / F-1 / 424B4 of any company; works when the full-text search is down.
        got, error = attempt(edgar_current.collect, ctx)
        if error is not None:
            errors.append(error)
            missing.append({"source": edgar_current.SOURCE, "item": "current filings", "reason": error.reason})
            sources.append({"source": edgar_current.SOURCE, "status": "failed", "reason": error.reason})
        else:
            current_filings, failures = got
            for f in failures:
                warnings.append(f"{edgar_current.SOURCE}: form {f['form']} failed ({f['reason']})")
            for row in current_filings:
                row.update({"source": edgar_current.SOURCE, "asOf": stamp, "watch": None})
                for name, key in names:
                    if name.lower() in row["company"].lower():
                        row["watch"], row["key"] = name, key
            sources.append({"source": edgar_current.SOURCE, "status": "ok", "asOf": stamp, "rows": len(current_filings)})
    return {
        "filings": filings, "ipoRows": ipo_rows, "ipoUpcoming": ipo_upcoming, "ipoPricedRecent": ipo_priced_recent,
        "currentFilings": current_filings, "warnings": warnings, "missing": missing, "sources": sources, "errors": errors,
    }


def run(args, ctx: Context) -> Result:
    today = ctx.now().astimezone(CT).date()
    try:
        since = date.fromisoformat(args.since) if args.since else today - timedelta(days=DEFAULT_SINCE_DAYS)
    except ValueError:
        raise UsageError("--since must be a date as YYYY-MM-DD") from None
    state = _calendar.paths(args.workspace)["state"]
    warnings: list[str] = []
    if args.watch_file:
        path = Path(args.watch_file)
        try:
            raw = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            raise UsageError("--watch-file is not readable JSON") from None
        items = raw.get("watch") if isinstance(raw, dict) else raw
        if not isinstance(items, list) or not items:
            raise UsageError("--watch-file needs a non-empty list of companies")
        watch = [_calendar.watch_entry(e) for e in items]
    else:
        watch, created = _calendar.load_watch(state)
        if created:
            warnings.append(f"watch file {_calendar.WATCH_FILE} was missing; created with {', '.join(e['name'] for e in watch)}")
    got = collect(ctx, watch, since, today, force_fallback=args.force_fallback)
    warnings.extend(got["warnings"])
    if not got["filings"] and not got["ipoRows"] and not got["currentFilings"] and not got["missing"]:
        warnings.append("no filing and no IPO calendar row matched the watch list")
    if got["errors"] and not any(s["status"] == "ok" for s in got["sources"]):
        raise got["errors"][0]
    data = {
        "asOf": output.iso_ny(ctx.now()),
        "timezone": "America/Chicago",
        "since": since.isoformat(),
        "watch": [{"name": e["name"], "key": e["key"], "cik": e["cik"]} for e in watch],
        "forcedFallback": bool(args.force_fallback),
        "filingCount": len(got["filings"]),
        "filings": got["filings"],
        "ipoCalendar": got["ipoRows"],
        "ipoUpcoming": got["ipoUpcoming"],
        "ipoPricedRecent": got["ipoPricedRecent"],
        "currentFilingCount": len(got["currentFilings"]),
        "currentFilings": got["currentFilings"],
        "sources": got["sources"],
    }
    return Result(data, warnings, got["missing"])

