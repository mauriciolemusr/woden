"""`news SYM [--days 7] [--limit 50]`: merged, deduped headlines from the Yahoo and Nasdaq feeds."""

import argparse
from datetime import timedelta

from .. import bardata, output
from ..core import Context, Result
from ..sources import rss
from ..sources._util import attempt, fetch_checked, raise_if_all_failed

NAME = "news"
HELP = "Recent headlines for one symbol from the Yahoo and Nasdaq RSS feeds, deduped."

MAX_DAYS = 90
MAX_LIMIT = 200


def _bounded(maximum: int):
    def parse(text: str) -> int:
        try:
            value = int(text)
        except ValueError:
            raise argparse.ArgumentTypeError("use a whole number") from None
        if not 1 <= value <= maximum:
            raise argparse.ArgumentTypeError(f"use a number from 1 to {maximum}")
        return value

    return parse


def add_arguments(parser) -> None:
    parser.add_argument("symbol", metavar="SYM")
    parser.add_argument("--days", type=_bounded(MAX_DAYS), default=7, help="keep items from the last N days (default 7)")
    parser.add_argument("--limit", type=_bounded(MAX_LIMIT), default=50, help="at most N items (default 50)")


FEEDS = (
    (rss.YAHOO, rss.YAHOO_URL, lambda s: {"s": s, "region": "US", "lang": "en-US"}),
    (rss.NASDAQ, rss.NASDAQ_URL, lambda s: {"symbol": s}),
)


def _load(ctx: Context, source: str, url: str, params: dict):
    return fetch_checked(
        ctx, url, params, source=source, ttl=rss.TTL, expect="text", parse=lambda text: rss.parse_items(text, source)
    )


def run(args, ctx: Context) -> Result:
    symbol = bardata.check_symbol(args.symbol)
    now = ctx.now()
    cutoff = now - timedelta(days=args.days)
    collected, missing, errors = [], [], []
    as_of, counts, caches = {}, {}, {}
    warnings: list[str] = []
    for source, url, make_params in FEEDS:
        got, error = attempt(_load, ctx, source, url, make_params(symbol))
        if error is not None:
            errors.append(error)
            missing.append({"source": source, "reason": error.reason})
            as_of[source] = counts[source] = caches[source] = None
            continue
        items, info = got
        undated = sum(1 for i in items if i["published"] is None)
        if undated:
            warnings.append(f"{source}: {undated} item(s) without a readable date were dropped")
        fresh = [i for i in items if i["published"] is not None and i["published"] >= cutoff]
        for item in fresh:
            item["source"] = source
        collected.extend(fresh)
        as_of[source] = output.iso_ny(info.fetched_at)
        counts[source] = len(fresh)
        caches[source] = info.to_dict()
    raise_if_all_failed(len(FEEDS) - len(errors), errors)

    merged, removed = rss.merge(collected)
    merged.sort(key=lambda i: i["published"], reverse=True)
    rows = [
        {
            "title": i["title"],
            "link": i["link"],
            "published": output.iso_ny(i["published"]),
            "source": i["source"],
            "sources": i["sources"],
            "publisher": i.get("publisher"),
        }
        for i in merged[: args.limit]
    ]
    if not merged and not missing:
        warnings.append(f"no news items for {symbol} in the last {args.days} days")
    data = {
        "symbol": symbol,
        "days": args.days,
        "asOf": as_of,
        "counts": {**counts, "duplicatesRemoved": removed, "returned": len(rows)},
        "cache": caches,
        "items": rows,
    }
    return Result(data, warnings, missing)
