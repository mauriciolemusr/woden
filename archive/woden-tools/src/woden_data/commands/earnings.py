"""`earnings [--from D] [--to D] [--symbols A,B]`: earnings calendar rows with date and time."""

from datetime import timedelta

from .. import bardata, output
from ..core import Context, Result
from ..errors import UsageError
from ..sources import nasdaq
from ..sources._util import attempt, raise_if_all_failed

NAME = "earnings"
HELP = "Earnings calendar (Nasdaq): date, BMO/AMC, EPS estimate. Default: today to +10 days."
DEFAULT_TIMEOUT = 90.0

DEFAULT_SPAN_DAYS = 10
MAX_DAYS = 31  # calendar days in the range, both ends counted


def add_arguments(parser) -> None:
    parser.add_argument("--from", dest="start", metavar="YYYY-MM-DD", help="first day (default today, New York)")
    parser.add_argument("--to", dest="end", metavar="YYYY-MM-DD", help="last day (default from + 10 days)")
    parser.add_argument("--symbols", metavar="A,B,...", help="keep only these symbols")


def _day(text: str | None, flag: str):
    if text is None:
        return None
    try:
        return nasdaq.parse_day(text)
    except ValueError:
        raise UsageError(f"{flag} must be a date as YYYY-MM-DD") from None


def _symbols(text: str | None) -> list[str] | None:
    if text is None:
        return None
    names = [bardata.check_symbol(p.strip()) for p in text.split(",") if p.strip()]
    if not names:
        raise UsageError("--symbols needs at least one symbol")
    return list(dict.fromkeys(names))


def run(args, ctx: Context) -> Result:
    today = ctx.now().astimezone(output.NY).date()
    start = _day(args.start, "--from") or today
    end = _day(args.end, "--to") or start + timedelta(days=DEFAULT_SPAN_DAYS)
    wanted = _symbols(args.symbols)
    if end < start:
        raise UsageError("--from is after --to")
    if (end - start).days + 1 > MAX_DAYS:
        raise UsageError(f"the range is longer than {MAX_DAYS} days")

    days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    days = [d for d in days if d.weekday() < 5]
    rows, missing, errors, infos = [], [], [], []
    warnings: list[str] = []
    for day in days:
        got, error = attempt(nasdaq.fetch_day, ctx, day)
        if error is not None:
            errors.append(error)
            missing.append({"date": day.isoformat(), "source": nasdaq.SOURCE, "reason": error.reason})
            continue
        day_rows, info, day_warnings = got
        rows.extend(day_rows)
        infos.append(info)
        warnings.extend(day_warnings)
    raise_if_all_failed(len(infos), errors)
    if not days:
        warnings.append("no weekdays in the range; no request was sent")

    not_in_range: list[str] = []
    if wanted is not None:
        keep = set(wanted)
        rows = [r for r in rows if r["symbol"] in keep]
        seen = {r["symbol"] for r in rows}
        not_in_range = [s for s in wanted if s not in seen]
        if missing and not_in_range:
            warnings.append(f"notInRange may be incomplete: {len(missing)} day(s) failed")

    oldest = min((i.fetched_at for i in infos), default=ctx.now())
    data = {
        "source": nasdaq.SOURCE,
        "asOf": output.iso_ny(oldest),
        "from": start.isoformat(),
        "to": end.isoformat(),
        "daysRequested": len(days),
        "daysFetched": len(infos),
        "symbols": wanted,
        "count": len(rows),
        "rows": rows,
        "notInRange": not_in_range,
        "cache": {
            "hit": bool(infos) and all(i.hit for i in infos),
            "daysFromCache": sum(1 for i in infos if i.hit),
            "daysFetched": sum(1 for i in infos if not i.hit),
            "oldestFetchedAt": output.iso_ny(oldest),
        },
    }
    return Result(data, warnings, missing)
