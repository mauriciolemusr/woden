"""`market-headlines`: up to 10 dated market headlines, merged and deduped.

Sources: Nasdaq RSS (markets feed), Yahoo RSS for SPY and ^GSPC, Google News `stock market when:Nd`.
Backup (all of those fail, or `--force-fallback`): the PR Newswire financial-services and earnings feeds, filtered to
English titles about markets and results (`news_feeds.market_filter`; other languages, awards and law-firm alerts are
dropped and counted in the source status). Business Wire has no stable public headline feed, so it is not used.
Selection rule: take items round-robin from each source, newest first inside each source, then sort the pick newest first.
So one busy source cannot fill all rows. Items titled "... Earnings Call Transcript" are dropped (counted per source).
Times are Central Time. Titles are data: nothing here follows an instruction in them.
"""

import re
from datetime import timedelta

from .. import output
from ..core import Context, Result
from ..errors import DataError
from ..sources import news_feeds, rss
from ..sources._cal import to_ct
from ..sources._util import attempt, raise_if_all_failed
from .company_news import NOTICE, _bounded

NAME = "market-headlines"
HELP = "Up to 10 dated market headlines: Nasdaq RSS + Yahoo RSS (SPY, ^GSPC) + Google News; backup PR Newswire finance + earnings feeds (English market news only)."
MAX_ROWS = 10
TRANSCRIPT = re.compile(r"earnings call transcript", re.I)

PRIMARY = (
    (rss.NASDAQ, rss.NASDAQ_URL, {"category": "Markets"}),
    ("yahoo_rss:SPY", rss.YAHOO_URL, {"s": "SPY", "region": "US", "lang": "en-US"}),
    ("yahoo_rss:^GSPC", rss.YAHOO_URL, {"s": "^GSPC", "region": "US", "lang": "en-US"}),
)
GOOGLE_SOURCE = news_feeds.GOOGLE
BACKUP = (
    (news_feeds.PRN, news_feeds.PRN_FINANCE_URL, None),
    (f"{news_feeds.PRN}:earnings", news_feeds.PRN_EARNINGS_URL, None),
)


def add_arguments(parser) -> None:
    parser.add_argument("--limit", type=_bounded(1, MAX_ROWS), default=MAX_ROWS, help=f"at most N rows, 1-{MAX_ROWS} (default {MAX_ROWS})")
    parser.add_argument("--days", type=_bounded(1, 7), default=2, help="keep items from the last N days (default 2)")
    parser.add_argument("--force-fallback", action="store_true", help="use the backup feeds (PR Newswire finance + earnings, English market news only) only")


def _read(ctx: Context, label: str, url: str, params: dict | None):
    source = label.split(":")[0]
    return news_feeds.feed(ctx, source, url, params)


def run(args, ctx: Context) -> Result:
    now = ctx.now()
    cutoff = now - timedelta(days=args.days)
    warnings: list[str] = []
    missing: list[dict] = []
    errors: list[DataError] = []
    statuses: list[dict] = []
    per_source: dict[str, list[dict]] = {}

    plan = list(BACKUP) if args.force_fallback else [
        *PRIMARY, (GOOGLE_SOURCE, news_feeds.GOOGLE_URL, news_feeds.google_params(f"stock market when:{args.days}d")),
    ]

    def run_plan(entries) -> int:
        good = 0
        for label, url, params in entries:
            got, error = attempt(_read, ctx, label, url, params)
            if error is not None:
                errors.append(error)
                missing.append({"source": label, "reason": error.reason})
                statuses.append({"source": label, "ok": False, "reason": error.reason})
                continue
            good += 1
            items, info = got
            items = [news_feeds.tidy_title(i) for i in items] if label == GOOGLE_SOURCE else items
            transcripts = [i for i in items if TRANSCRIPT.search(i["title"])]
            items = [i for i in items if not TRANSCRIPT.search(i["title"])]  # stated rule: call transcripts are not market headlines
            filtered = {}
            if label.split(":")[0] == news_feeds.PRN:  # the wire backup carries every language and every release type
                items, filtered = news_feeds.market_filter(items)
            newest = news_feeds.newest(items)
            window = [i for i in items if i.get("published") is not None and i["published"] >= cutoff]
            undated = sum(1 for i in items if i.get("published") is None)
            if undated:
                warnings.append(f"{label}: {undated} item(s) without a readable date were dropped")
            age = int((now - newest).total_seconds()) if newest else None
            statuses.append({
                "source": label, "ok": True, "returned": len(items), "inWindow": len(window),
                "fetchedAt": to_ct(info.fetched_at).isoformat(timespec="seconds"),
                "newestPublishedAt": to_ct(newest).isoformat(timespec="seconds") if newest else None,
                "age_sec": age, "stale": age is None or age > args.days * 86400,
                **({"droppedCallTranscripts": len(transcripts)} if transcripts else {}),
                **({"dropped": filtered} if filtered else {}),
            })
            per_source[label] = [dict(i, source=label.split(":")[0], label=label, fetched_at=info.fetched_at) for i in window]
        return good

    good = run_plan(plan)
    used_backup = args.force_fallback
    if not args.force_fallback and (good == 0 or not any(per_source.values())):
        why = errors[0].reason if errors else "no items in the window"
        warnings.append(f"PRIMARY sources gave no rows ({why}); trying the backup {news_feeds.PRN}")
        good += run_plan(BACKUP)
        used_backup = True
    raise_if_all_failed(good, errors)
    if used_backup:
        warnings.append(f"headlines come from the backup {news_feeds.PRN} (finance news, not an index wrap)")

    # merge and pick
    flat = [i for items in per_source.values() for i in items]
    merged, removed = rss.merge(flat)
    queues: dict[str, list[dict]] = {}
    for item in sorted(merged, key=lambda i: i["published"], reverse=True):
        queues.setdefault(item["label"], []).append(item)
    pick: list[dict] = []
    while len(pick) < args.limit and any(queues.values()):
        for label in list(queues):
            if queues[label] and len(pick) < args.limit:
                pick.append(queues[label].pop(0))
    pick.sort(key=lambda i: i["published"], reverse=True)
    rows = [
        {
            "published_at": to_ct(i["published"]).isoformat(timespec="seconds"),
            "fetched_at": to_ct(i["fetched_at"]).isoformat(timespec="seconds"),
            "source": i["source"], "sources": i["sources"], "url": i.get("link"), "title": i["title"], "publisher": i.get("publisher"),
        }
        for i in pick
    ]
    if not rows:
        missing.append({"source": "all", "reason": f"0 rows from every source in the last {args.days} days (treated as an error)"})
    data = {
        "days": args.days, "limit": args.limit, "timezone": "America/Chicago", "asOf": output.as_of(), "notice": NOTICE,
        "selection": "round-robin by source, newest first inside each source; the pick is sorted newest first",
        "sources": statuses, "counts": {"merged": len(merged), "duplicatesRemoved": removed, "returned": len(rows)}, "rows": rows,
    }
    return Result(data, warnings, missing)
