"""`weekly-review`: the Friday review tables from the ledger (design part 5). Code computes the tables; Woden writes the lessons.

Reads `var/ledger.sqlite` (fill it with `ledger sync` first) and daily bars (cache first, then the bars source).
First it stores the 5/10/20-session follow of each exit (skip with --no-follow). Then it prints: score (account vs SPY, week,
month, since the first mark), record (wins vs losses, real trades first), calls (taken and paper), by setup / bucket / side,
the cut review (saved or missed, in dollars) and the lessons of the week. `data.text` is a short plain-text version.
A section that cannot be built says MISSING with the reason. Nothing here places a trade.
"""

from .. import output
from ..core import Context, Result
from ..ledger import db, exits as exits_mod, review
from ..ledger.prices import Closes, ctx_loader

NAME = "weekly-review"
HELP = "Weekly review tables: account vs SPY, wins vs losses, calls, cut review (saved or missed). Reads the ledger."
DEFAULT_TIMEOUT = 150.0


def add_arguments(parser) -> None:
    parser.add_argument("--end", metavar="YYYY-MM-DD", help="review up to this date (default today, CT)")
    parser.add_argument("--no-follow", action="store_true", help="do not store new 5/10/20-session follows first")
    parser.add_argument("--offline", action="store_true", help="use stored bars only, no network")
    parser.add_argument("--include-history", action="store_true", help="also score the pre-rebuild untaken calls (paper)")


def run(args, ctx: Context) -> Result:
    conn = db.connect()
    try:
        end = args.end or output.iso_ct(ctx.now())[:10]
        prices = Closes(ctx_loader(ctx, args.offline), now=ctx.now(), source="daily bars")
        prices.bars("SPY")
        for sym in review.symbols_needed(conn):
            if ctx.deadline.remaining() < 20:
                break
            prices.bars(sym)
        follow = None
        if not args.no_follow:
            follow = exits_mod.run_follow(conn, prices)
            conn.commit()
        data = review.build(conn, prices, end, args.include_history)
        data["follow"] = follow
        data["text"] = review.render_text(data)
        warnings = list(data["score"].get("warnings", [])) if data["score"].get("status") == "ok" else []
        warnings += [f"{k}: {v}" for k, v in prices.failed.items()]
        return Result(data, warnings)
    finally:
        conn.close()
