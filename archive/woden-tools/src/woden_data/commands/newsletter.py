"""`newsletter`: build the morning market newsletter data (lane v2-L4). Code supplies numbers and story picks; Woden writes block 6.

Reads the news store (`news-watch`) for stories and news on his names, Yahoo for overnight moves, `econ-calendar` and `earnings`
for blocks 3 and 4, and E*TRADE for pre-market gaps. Records the build time in the store (the validation report reads it).
"""

from __future__ import annotations

from .. import output
from ..core import Context, Result
from ..news import market_data, newsletter as nl, store as store_mod, watchsets
from ..sources.news_http import Fetcher

NAME = "newsletter"
HELP = "Build the morning newsletter: overnight moves, top stories, calendar, earnings, news on his names."
DEFAULT_TIMEOUT = 90.0


def add_arguments(parser) -> None:
    parser.add_argument("--no-calendar", action="store_true", help="skip econ-calendar and earnings (tests)")
    parser.add_argument("--no-quotes", action="store_true", help="skip E*TRADE pre-market gaps (tests)")
    parser.add_argument("--db", metavar="PATH", help="store file (default var/news_watch.sqlite)")


def run(args, ctx: Context) -> Result:
    store = store_mod.Store(args.db)
    try:
        watch = watchsets.load()
        now = ctx.now().timestamp()
        fetcher = Fetcher()
        quote_fn = None if args.no_quotes else market_data.etrade_quotes
        data = nl.build(store, watch, fetcher, now, include_calendar=not args.no_calendar, quote_fn=quote_fn)
        day = data["asOf"][:10]
        store.set_meta(f"newsletter_built:{day}", str(now))
        store.commit()
        warnings = list(data["failures"])[:10]
        data["asOf"] = output.as_of()
        return Result(data, warnings)
    finally:
        store.close()
