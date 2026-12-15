"""`watch-sweep`: the 15-minute watch sweep of lane L3b (design 2.3, 2.4, 2.7). Reads E*TRADE quotes; never trades.

Tasks (`--task`):
  sweep        (default) pull quotes, store `watch_ticks`, find triggers T1 to T7, update the board. Slot = nearest sweep time (or `--slot HH:MM`).
  build-base   once a day before the first sweep: store SMA, ATR, 20-day volume, highs, lows and gap edges (same numbers as `technicals`).
  board-check  rank the board for Woden's check at 09:05, 11:30 or 14:20 CT.
  news-hit     T8: `news-watch` tagged `--symbol`; pull one quote at once (`--tier top|std`, `--news-id`, `--news-time` ISO UTC).
  close-check  14:45 CT: record whether each trigger's move held (the sweep does this itself at 14:45).
  grade        grade triggers at the close, 1 and 5 sessions later (the sweep does this itself at the close print).
  day-report   did all sweeps of the day run? (`--day YYYY-MM-DD`)
"""

from .. import bardata
from ..core import Context, Result
from ..errors import Unavailable, UsageError
from ..watch import sweep

NAME = "watch-sweep"
HELP = "15-minute E*TRADE sweep of the watchlist: watch_ticks, pace, triggers T1-T8, board, grades. Read only; no trade, no message."
DEFAULT_TIMEOUT = 60.0
TASKS = ("sweep", "build-base", "board-check", "news-hit", "close-check", "grade", "day-report")


def add_arguments(parser) -> None:
    parser.add_argument("--task", choices=TASKS, default="sweep")
    parser.add_argument("--slot", metavar="HH:MM", help="sweep or board-check slot in CT (default: the nearest slot to now)")
    parser.add_argument("--symbol", metavar="SYM", help="news-hit: the name")
    parser.add_argument("--tier", choices=("top", "std"), default="std", help="news-hit: tag tier")
    parser.add_argument("--news-id", metavar="ID", help="news-hit: id of the news item (one T8 per item)")
    parser.add_argument("--news-time", metavar="ISO", help="news-hit: UTC time of the news, for the move since the news")
    parser.add_argument("--day", metavar="YYYY-MM-DD", help="day-report: the day (default today CT)")
    parser.add_argument("--symbols", metavar="A,B,C", help="build-base: only these names")


def run(args, ctx: Context) -> Result:
    task = args.task
    if task == "sweep":
        data = sweep.run_sweep(slot=args.slot)
    elif task == "build-base":
        names = [s.strip().upper() for s in args.symbols.split(",") if s.strip()] if args.symbols else None
        data = sweep.run_build_base(lambda s: bardata.load(ctx, s), symbols=names, remaining=ctx.deadline.remaining)
    elif task == "board-check":
        data = sweep.run_board_check(slot=args.slot)
    elif task == "news-hit":
        if not args.symbol:
            raise UsageError("news-hit needs --symbol")
        bardata.check_symbol(args.symbol)
        data = sweep.run_news_hit(args.symbol, args.tier, args.news_id, args.news_time)
    elif task == "close-check":
        data = sweep.run_close_check()
    elif task == "grade":
        data = sweep.run_grade()
    else:
        data = sweep.run_day_report(args.day)
    warnings = list(data.get("warnings") or [])
    missing: list = []
    if task == "sweep" and data.get("status") == "error":
        raise Unavailable("; ".join(warnings) or "the sweep got no quote")
    if task == "sweep" and data.get("missingSymbols") and len(data["missingSymbols"]) * 10 >= max(1, data.get("symbols", 1)):
        missing = [{"symbol": s, "source": data["source"], "reason": "no quote in the reply"} for s in data["missingSymbols"]]
    if task == "build-base" and data["failed"]:
        warnings.append(f"base not built for {len(data['failed'])} name(s); see failed")
    return Result(data, warnings=warnings, missing=missing)
