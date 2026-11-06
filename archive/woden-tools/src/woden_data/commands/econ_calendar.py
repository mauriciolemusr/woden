"""`econ-calendar [--from D] [--to D] [--force-fallback]`: US economic releases in Central Time.

Official sources: BLS `bls.ics` (CPI, PPI, jobs, JOLTS), BEA schedule (GDP, PCE), Fed FOMC page (decisions,
minutes). ForexFactory week JSON is the named backup and the consensus/prior feed. It is unofficial and covers
the current week only, so it is never the only source of a row that an official source can give.

- An official source that fails goes to `missing` (exit 10). Its kinds are filled from ForexFactory (marked
  `unofficial: true`, `source: forexfactory`) when ForexFactory has them.
- `--force-fallback` skips the official sources and uses ForexFactory only. Use it to test the backup path.
- Row: `date, time_ct, event, source, asOf` plus `event_id`, `kind` and extras (`consensus`, `estimated`).
"""

from datetime import date, timedelta

from .. import output
from ..core import Context, Result
from ..errors import UsageError
from ..sources import bea, bls, fed, forexfactory
from ..sources._cal import CT, to_ct
from ..sources._util import attempt, raise_if_all_failed

NAME = "econ-calendar"
HELP = "US economic calendar in Central Time: BLS (CPI, PPI, jobs, JOLTS), BEA (GDP, PCE), Fed (FOMC, minutes); ForexFactory backup + consensus."
DEFAULT_SPAN_DAYS = 30

OFFICIAL = (
    (bls, ("CPI", "PPI", "JOBS", "JOLTS")),
    (fed, ("FOMC", "FOMC_MIN")),
    (bea, ("GDP", "PCE")),
)


def add_arguments(parser) -> None:
    parser.add_argument("--from", dest="start", metavar="YYYY-MM-DD", default=None, help="first day, Central Time (default today)")
    parser.add_argument("--to", dest="end", metavar="YYYY-MM-DD", default=None, help=f"last day (default from + {DEFAULT_SPAN_DAYS} days)")
    parser.add_argument(
        "--force-fallback", action="store_true",
        help="skip BLS, Fed and BEA; use the ForexFactory backup only (unofficial; current week only)",
    )


def _day(text: str | None, flag: str) -> date | None:
    if text is None:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise UsageError(f"{flag} must be a date as YYYY-MM-DD") from None


def today_ct(ctx: Context) -> date:
    return ctx.now().astimezone(CT).date()


def _stamp(info) -> str:
    return to_ct(info.fetched_at).isoformat(timespec="seconds")


def collect(ctx: Context, start: date, end: date, force_fallback: bool = False) -> dict:
    """Read the sources. Return {rows, sources, warnings, missing, errors, failed}.

    `rows` are inside [start, end], sorted, each with `asOf`. `failed` is the set of source names that failed.
    """
    warnings: list[str] = []
    missing: list[dict] = []
    errors: list = []
    sources: list[dict] = []
    failed: set[str] = set()
    official_rows: list[dict] = []
    ok_count = 0

    if not force_fallback:
        for module, _kinds in OFFICIAL:
            got, error = attempt(module.fetch, ctx)
            if error is not None:
                errors.append(error)
                failed.add(module.SOURCE)
                missing.append({"source": module.SOURCE, "item": "calendar", "reason": error.reason})
                sources.append({"source": module.SOURCE, "status": "failed", "reason": error.reason})
                continue
            rows, info = got
            stamp = _stamp(info)
            for row in rows:
                row["asOf"] = stamp
            official_rows.extend(rows)
            ok_count += 1
            sources.append({"source": module.SOURCE, "status": "ok", "asOf": stamp, "cacheHit": info.hit})
    else:
        warnings.append("FORCED FALLBACK: BLS, Fed and BEA were skipped; rows come from ForexFactory (unofficial, current week only)")

    ff_details: list[dict] = []
    ff_stamp = None
    got, error = attempt(forexfactory.fetch, ctx)
    if error is not None:
        errors.append(error)
        failed.add(forexfactory.SOURCE)
        sources.append({"source": forexfactory.SOURCE, "status": "failed", "reason": error.reason})
        if force_fallback or failed - {forexfactory.SOURCE}:
            missing.append({"source": forexfactory.SOURCE, "item": "backup", "reason": error.reason})
        else:
            warnings.append(f"consensus not available: ForexFactory failed ({error.reason})")
    else:
        ff_details, info = got
        ff_stamp = _stamp(info)
        ok_count += 1
        sources.append({"source": forexfactory.SOURCE, "status": "ok", "asOf": ff_stamp, "cacheHit": info.hit, "unofficial": True})

    if force_fallback and error is not None:
        raise_if_all_failed(0, errors)

    groups = forexfactory.consensus(ff_details)
    for row in official_rows:
        found = groups.get((row["kind"], row["date"]))
        if found:
            row["consensus"] = found
            row["consensusSource"] = "forexfactory (unofficial)"

    backup_rows: list[dict] = []
    if ff_details:
        wanted_kinds: set[str] = set(forexfactory.LABELS) if force_fallback else set()
        for module, kinds in OFFICIAL:
            if module.SOURCE in failed:
                wanted_kinds.update(kinds)
                warnings.append(f"PRIMARY FAILED ({module.SOURCE}); {', '.join(kinds)} rows come from ForexFactory (unofficial)")
        for row in forexfactory.as_rows(ff_details):
            if row["kind"] in wanted_kinds:
                row["asOf"] = ff_stamp
                backup_rows.append(row)
    raise_if_all_failed(ok_count, errors)

    rows = [r for r in official_rows + backup_rows if start.isoformat() <= r["date"] <= end.isoformat()]
    rows.sort(key=lambda r: (r["date"], r["time_ct"], r["kind"]))
    return {"rows": rows, "sources": sources, "warnings": warnings, "missing": missing, "failed": failed}


def run(args, ctx: Context) -> Result:
    today = today_ct(ctx)
    start = _day(args.start, "--from") or today
    end = _day(args.end, "--to") or start + timedelta(days=DEFAULT_SPAN_DAYS)
    if end < start:
        raise UsageError("--from is after --to")
    got = collect(ctx, start, end, args.force_fallback)
    rows = got["rows"]
    data = {
        "asOf": output.iso_ny(ctx.now()),
        "timezone": "America/Chicago",
        "from": start.isoformat(),
        "to": end.isoformat(),
        "forcedFallback": bool(args.force_fallback),
        "count": len(rows),
        "rows": rows,
        "sources": got["sources"],
    }
    if not rows:
        got["warnings"].append("no calendar rows in the range")
    return Result(data, got["warnings"], got["missing"])
