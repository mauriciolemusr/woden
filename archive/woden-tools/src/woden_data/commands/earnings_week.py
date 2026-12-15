"""`earnings-week [--week YYYYMMDD]`: the Earnings Whispers "most anticipated" week list with report dates and BMO/AMC.

Source: the EW calweek page (plain GET, no browser). A ranked name with no calendar cell gets its date and time from the
Nasdaq calendar. The list is also written to the `earnings_week` table of var/earnings.sqlite (`--no-store` skips that).
`rank` is the EW "most anticipated" rank (1 to 10); other names of the week have `rank` null and `sessionRank` = place in their session.
Times are the session words BMO (before open) and AMC (after close), dates are New York report dates.
"""

import argparse
from datetime import date, datetime

from .. import output
from ..core import Context, Result
from ..earnloop import store, weeklist
from ..errors import UsageError
from ..sources import earningswhispers as ew

NAME = "earnings-week"
HELP = "Earnings Whispers week list: most anticipated names, report dates, BMO/AMC. Writes earnings.sqlite earnings_week."
DEFAULT_TIMEOUT = 90.0


def _week(text: str) -> date:
    try:
        return datetime.strptime(text, "%Y%m%d").date()
    except ValueError:
        raise argparse.ArgumentTypeError("use YYYYMMDD, for example 20261130") from None


def add_arguments(parser) -> None:
    parser.add_argument("--week", type=_week, metavar="YYYYMMDD", help="the Monday of the week (default: this week's Monday, New York)")
    parser.add_argument("--db", metavar="PATH", help="earnings.sqlite path (default: env WODEN_EARNINGS_DB, else next to the bar store)")
    parser.add_argument("--no-store", action="store_true", help="do not write the earnings_week table")


def run(args, ctx: Context) -> Result:
    monday = ew.monday_of(args.week) if args.week else ew.monday_of(ctx.now().astimezone(output.NY).date())
    if args.week and monday != args.week:
        raise UsageError("--week must be a Monday")
    rows, info, notes = weeklist.build(ctx, monday)
    stored = None
    if not args.no_store:
        con = store.connect(args.db)
        try:
            store.replace_week(con, monday.strftime("%Y%m%d"), rows, output.iso_ny(ctx.now()))
            stored = str(store.default_path() if not args.db else args.db)
        finally:
            con.close()
    data = {"week": monday.strftime("%Y%m%d"), **info, "count": len(rows), "ranked": sum(1 for r in rows if r["rank"]),
            "storedIn": stored, "rows": rows}
    return Result(data, warnings=notes)
