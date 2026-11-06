"""`earnings [--from D] [--to D] [--symbols A,B]`: earnings calendar rows with date and time.

Any range works in one call (up to 800 weekdays). The source takes one day per request, so the
command loops over the weekdays and stitches the rows. A day that fails goes to `missing`; the
other days still come back.

`--force-fallback` skips Nasdaq and asks E*TRADE (read only, ACTIVE token) for the next earnings date of each symbol
in --symbols. The backup gives a date only: no BMO/AMC, no estimate. It needs --symbols; without them it fails
with "no backup source". Rows outside the range go to `notInRange`.
"""

import argparse
from datetime import date, timedelta

from .. import bardata, clock, etrade_bridge, output
from ..core import Context, Result
from ..errors import DeadlineExceeded, Unavailable, UsageError
from ..sources import nasdaq
from ..sources._util import attempt, raise_if_all_failed

NAME = "earnings"
HELP = "Earnings calendar (Nasdaq): date, BMO/AMC, EPS estimate. Any range, one call. Default: today to +10 days."
DEFAULT_TIMEOUT = 90.0

DEFAULT_SPAN_DAYS = 10
MAX_WEEKDAYS = 800  # about 3 years
SECONDS_PER_DAY = 2.5  # one request per weekday: 1 s host pacing + reply time (live: 2.05 s per day)
BASE_SECONDS = 30.0
DEADLINE_MARGIN = 3.0  # stop starting new days when less than this is left


def weekday_count(start: date, end: date) -> int:
    """Weekdays from `start` to `end`, both ends counted. 0 when `end` is before `start`."""
    if end < start:
        return 0
    total = (end - start).days + 1
    weeks, extra = divmod(total, 7)
    count = weeks * 5
    day = start + timedelta(days=weeks * 7)
    for i in range(extra):
        if (day + timedelta(days=i)).weekday() < 5:
            count += 1
    return count


def sized_timeout(weekdays: int) -> float:
    return weekdays * SECONDS_PER_DAY + BASE_SECONDS


class _Day(argparse.Action):
    """`--from` and `--to` size the deadline: a long range needs more time than the default.

    The deadline never shrinks here. A `--timeout` that comes later on the command line replaces it.
    """

    def __call__(self, parser, namespace, values, option_string=None):
        setattr(namespace, self.dest, values)
        try:
            start = nasdaq.parse_day(namespace.start) if namespace.start else clock.now().astimezone(output.NY).date()
            end = nasdaq.parse_day(namespace.end) if namespace.end else start + timedelta(days=DEFAULT_SPAN_DAYS)
        except ValueError:
            return  # run() reports the bad date
        namespace.timeout = max(namespace.timeout, sized_timeout(weekday_count(start, end)))


def add_arguments(parser) -> None:
    parser.add_argument(
        "--from", dest="start", metavar="YYYY-MM-DD", action=_Day, default=None,
        help="first day (default today, New York)",
    )
    parser.add_argument(
        "--to", dest="end", metavar="YYYY-MM-DD", action=_Day, default=None,
        help=f"last day (default from + {DEFAULT_SPAN_DAYS} days). "
        f"The deadline grows with the range ({SECONDS_PER_DAY:g} s per weekday + {BASE_SECONDS:g} s)",
    )
    parser.add_argument("--symbols", metavar="A,B,...", help="keep only these symbols (their history over the range)")
    parser.add_argument("--force-fallback", action="store_true", help="skip Nasdaq; ask E*TRADE for the next earnings date of each --symbols (needs --symbols)")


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


def _missing(day: date, status: str, reason: str) -> dict:
    return {"date": day.isoformat(), "source": nasdaq.SOURCE, "status": status, "reason": reason}


ETRADE_SOURCE = "etrade_quotes"


def _etrade_backup(ctx: Context, wanted: list[str] | None, start: date, end: date) -> Result:
    if not wanted:
        raise UsageError("no backup source without --symbols: the backup is E*TRADE, one next-earnings-date lookup per symbol")
    state = etrade_bridge.token_state()
    if state != etrade_bridge.ACTIVE:
        raise Unavailable(f"no backup source: the E*TRADE token is {state}; this tool never logs in")
    rows, not_in_range, missing, requests = [], [], [], 0
    for symbol in wanted:
        left = ctx.deadline.remaining()
        if left < DEADLINE_MARGIN:
            missing.append({"symbol": symbol, "source": ETRADE_SOURCE, "status": "deadline", "reason": "not requested: the command deadline was near"})
            continue
        reply = etrade_bridge.next_earning_date(symbol, left - 1)
        requests += reply.requests
        if reply.status != "ok" or reply.date is None:
            missing.append({"symbol": symbol, "source": ETRADE_SOURCE, "status": "error", "reason": reply.reason or "E*TRADE has no next earnings date"})
        elif not start <= reply.date <= end:
            not_in_range.append(symbol)
        else:
            rows.append({
                "symbol": symbol, "name": None, "date": reply.date.isoformat(), "time": None, "epsEstimate": None,
                "numEstimates": None, "lastYearEps": None, "fiscalQuarter": None, "marketCap": None, "source": ETRADE_SOURCE,
            })
    if not rows and not not_in_range:
        raise Unavailable("no backup source gave a date: " + "; ".join(f"{m['symbol']}: {m['reason']}" for m in missing))
    rows.sort(key=lambda r: r["date"])
    stamp = output.iso_ny(ctx.now())
    warnings = [
        f"PRIMARY {nasdaq.SOURCE} skipped (--force-fallback); dates come from backup source {ETRADE_SOURCE} "
        "(next earnings date only: time, estimates and fiscal quarter are null)"
    ]
    data = {
        "source": ETRADE_SOURCE, "fallback": {"from": nasdaq.SOURCE, "reason": "forced by --force-fallback", "to": ETRADE_SOURCE},
        "asOf": stamp, "from": start.isoformat(), "to": end.isoformat(), "symbols": wanted, "count": len(rows), "rows": rows,
        "notInRange": not_in_range, "requests": requests,
    }
    return Result(data, warnings, missing)


def run(args, ctx: Context) -> Result:
    began = ctx.clock.monotonic()
    requests_before = getattr(ctx.http, "requests_made", 0)
    today = ctx.now().astimezone(output.NY).date()
    start = _day(args.start, "--from") or today
    end = _day(args.end, "--to") or start + timedelta(days=DEFAULT_SPAN_DAYS)
    wanted = _symbols(args.symbols)
    if end < start:
        raise UsageError("--from is after --to")
    if getattr(args, "force_fallback", False):
        return _etrade_backup(ctx, wanted, start, end)
    count = weekday_count(start, end)
    if count > MAX_WEEKDAYS:
        raise UsageError(f"the range has {count} weekdays; the limit is {MAX_WEEKDAYS}")

    days = [d for d in (start + timedelta(days=i) for i in range((end - start).days + 1)) if d.weekday() < 5]
    rows, missing, errors, infos = [], [], [], []
    warnings: list[str] = []
    skipped: dict[str, int] = {}
    stopped_at = None  # index of the first day left undone because the deadline is near
    for index, day in enumerate(days):
        if ctx.deadline.remaining() < DEADLINE_MARGIN:
            stopped_at = index
            if not infos and not errors:
                errors.append(DeadlineExceeded("command deadline too short to request a day"))
            break
        got, error = attempt(nasdaq.fetch_day_detail, ctx, day)
        if error is not None:
            errors.append(error)
            if isinstance(error, DeadlineExceeded):
                stopped_at = index
                break
            status = "shape" if isinstance(error, nasdaq.ShapeError) else "error"
            missing.append(_missing(day, status, error.reason))
            continue
        rows.extend(got.rows)
        infos.append(got.info)
        warnings.extend(got.warnings)
        if got.skipped:
            skipped[day.isoformat()] = got.skipped
    if stopped_at is not None:
        left = days[stopped_at:]
        missing.extend(_missing(d, "deadline", "not requested: the command deadline was near") for d in left)
        warnings.append(
            f"deadline near: {len(left)} day(s) from {left[0].isoformat()} were not requested; "
            "run again (the days done are cached) or raise --timeout"
        )
    # A changed shape is a partial result. Network, rate limit and 5xx errors with no success stay an error.
    raise_if_all_failed(len(infos), [e for e in errors if not isinstance(e, nasdaq.ShapeError)])
    if not days:
        warnings.append("no weekdays in the range; no request was sent")
    shape_days = sum(1 for m in missing if m["status"] == "shape")
    if shape_days:
        warnings.append(f"{shape_days} day(s) came back with a changed shape; see missing")

    rows.sort(key=lambda r: r["date"])  # stable: rows of one day keep the source sequence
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
        "skippedRows": skipped,
        "requests": getattr(ctx.http, "requests_made", 0) - requests_before,
        "seconds": round(ctx.clock.monotonic() - began, 1),
        "cache": {
            "hit": bool(infos) and all(i.hit for i in infos),
            "daysFromCache": sum(1 for i in infos if i.hit),
            "daysFetched": sum(1 for i in infos if not i.hit),
            "oldestFetchedAt": output.iso_ny(oldest),
        },
    }
    return Result(data, warnings, missing)
