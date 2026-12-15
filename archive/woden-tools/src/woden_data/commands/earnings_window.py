"""`earnings-window [--days 10] [--from D] [--optionable-only|--all] [--symbols-out PATH]`.

Companies that report in the next N trading days, one row per symbol, joined with the optionable universe.
"""

import argparse
from datetime import date, timedelta
from pathlib import Path

from .. import output
from ..core import Context, Result
from ..errors import UsageError
from ..sources import nasdaq
from ..sources._util import attempt, raise_if_all_failed
from . import universe

NAME = "earnings-window"
HELP = "Symbols that report earnings in the next N trading days, joined with the optionable universe."
DEFAULT_TIMEOUT = 300.0  # 25 calendar-day requests at 1 s, plus a universe fetch when the cache is empty

DEFAULT_DAYS = 10
MAX_DAYS = 25


def _days(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError("use a whole number") from None
    if not 1 <= value <= MAX_DAYS:
        raise argparse.ArgumentTypeError(f"use a number from 1 to {MAX_DAYS}")
    return value


def add_arguments(parser) -> None:
    parser.add_argument("--days", type=_days, default=DEFAULT_DAYS, help=f"trading days to cover (default {DEFAULT_DAYS}, max {MAX_DAYS})")
    parser.add_argument("--from", dest="start", metavar="YYYY-MM-DD", help="first day (default today, New York)")
    parser.add_argument(
        "--optionable-only", dest="optionable_only", action="store_true", default=True,
        help="keep only symbols in the optionable universe (default)",
    )
    parser.add_argument("--all", dest="optionable_only", action="store_false", help="keep every reporting symbol")
    parser.add_argument(
        "--symbols-out", metavar="PATH", help="also write the symbols, one per line, for `screen --from-list`"
    )


def trading_days(start: date, count: int) -> list[date]:
    """`count` weekdays, the first on `start` (or the next weekday when `start` is a weekend). No holidays."""
    day = start
    while day.weekday() >= 5:
        day += timedelta(days=1)
    out = []
    while len(out) < count:
        if day.weekday() < 5:
            out.append(day)
        day += timedelta(days=1)
    return out


def _by_symbol(rows: list[dict]) -> list[dict]:
    """One row per symbol. The earliest date wins; the other dates go to `otherDates`."""
    first: dict[str, dict] = {}
    others: dict[str, list[str]] = {}
    for row in sorted(rows, key=lambda r: r["date"]):
        symbol = row["symbol"]
        if symbol not in first:
            first[symbol] = row
        elif row["date"] != first[symbol]["date"] and row["date"] not in others.setdefault(symbol, []):
            others[symbol].append(row["date"])
    return [
        {
            "symbol": r["symbol"],
            "name": r["name"],
            "date": r["date"],
            "time": r["time"],
            "epsEstimate": r["epsEstimate"],
            "numEstimates": r["numEstimates"],
            "marketCap": r["marketCap"],
            "otherDates": others.get(r["symbol"], []),
            "source": r["source"],
        }
        for r in first.values()
    ]


def _sort_key(row: dict):
    cap = row["marketCap"]
    return (row["date"], cap is None, -(cap or 0), row["symbol"])


def run(args, ctx: Context) -> Result:
    today = ctx.now().astimezone(output.NY).date()
    if args.start:
        try:
            start = nasdaq.parse_day(args.start)
        except ValueError:
            raise UsageError("--from must be a date as YYYY-MM-DD") from None
    else:
        start = today
    days = trading_days(start, args.days)

    warnings: list[str] = []
    missing: list[dict] = []
    errors, infos, raw = [], [], []
    for day in days:
        got, error = attempt(nasdaq.fetch_day, ctx, day)
        if error is not None:
            errors.append(error)
            missing.append({"date": day.isoformat(), "source": nasdaq.SOURCE, "reason": error.reason})
            continue
        day_rows, info, day_warnings = got
        raw.extend(day_rows)
        infos.append(info)
        warnings.extend(day_warnings)
    raise_if_all_failed(len(infos), errors)

    listed = universe.get(ctx, stale_ok=True)  # the cache; a fetch only when no list is stored or it is old
    warnings.extend(listed.warnings)
    members = set(listed.symbols)

    unique = _by_symbol(raw)
    optionable = [r for r in unique if r["symbol"] in members]
    rows = optionable if args.optionable_only else unique
    for row in rows:
        row["optionable"] = row["symbol"] in members
    rows.sort(key=_sort_key)

    if args.symbols_out:
        try:
            Path(args.symbols_out).write_text("".join(r["symbol"] + "\n" for r in rows), encoding="utf-8")
        except OSError:
            raise UsageError("cannot write the --symbols-out file") from None

    oldest = min((i.fetched_at for i in infos), default=ctx.now())
    data = {
        "source": nasdaq.SOURCE,
        "asOf": output.iso_ny(oldest),
        "from": days[0].isoformat(),
        "to": days[-1].isoformat(),
        "tradingDays": len(days),
        "daysFetched": len(infos),
        "optionableOnly": args.optionable_only,
        "reporting": len(unique),
        "optionable": len(optionable),
        "notOptionable": len(unique) - len(optionable),
        "count": len(rows),
        "rows": rows,
        "universe": {k: v for k, v in listed.block().items() if k not in ("bytes", "seconds")},
        "cache": {
            "hit": bool(infos) and all(i.hit for i in infos),
            "daysFromCache": sum(1 for i in infos if i.hit),
            "daysFetched": sum(1 for i in infos if not i.hit),
            "oldestFetchedAt": output.iso_ny(oldest),
        },
    }
    if missing:
        warnings.append(f"{len(missing)} day(s) failed; the counts and the rows are incomplete")
    return Result(data, warnings, missing)
