"""`news-watch`: one run of the news watcher (lane v2-L4). Cron starts it every minute; it ends by itself.

Modes:
  (default)            poll the sources that are due, ingest, check shocks, print alerts as JSON
  --replay NAME|FILE   feed recorded items (built-in: nvidia) to a fresh engine and count the alerts
  --validate           live validation report for design 6.2 (events vs alerts), --from/--to dates in Central Time
  --status             store counts, source table and health, no network

Alerts reach him through the script `news_watch.py` (stdout to the chat by cron); this command only prints JSON and,
with --wake, writes one wake file per alert. It never trades.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from .. import output
from ..core import Context, Result
from ..errors import UsageError
from ..news import poll, replay, store as store_mod, validate, wake_out, watchsets
from ..news.engine import MAX_AGE, Engine
from ..news import market_data
from ..sources import news_watch_feeds as feeds
from ..sources.news_http import Fetcher

NAME = "news-watch"
HELP = "Run the news watcher once: poll due sources, tag, dedupe, alert (any hour). --replay, --validate, --status."
DEFAULT_TIMEOUT = 50.0


def add_arguments(parser) -> None:
    parser.add_argument("--replay", metavar="NAME|FILE", help="replay recorded items (built-in: nvidia); no network, no store")
    parser.add_argument("--validate", action="store_true", help="live validation report (design 6.2)")
    parser.add_argument("--status", action="store_true", help="store counts and source health; no network")
    parser.add_argument("--from", dest="start", metavar="YYYY-MM-DD", help="validate: first day, Central Time (default 2 market days back)")
    parser.add_argument("--to", dest="end", metavar="YYYY-MM-DD", help="validate: last day (default today)")
    parser.add_argument("--newsletter-by", default="07:00", metavar="HH:MM", help="validate: newsletter must be built by this CT time")
    parser.add_argument("--wake", action="store_true", help="write one wake file per alert")
    parser.add_argument("--only", metavar="ID,ID", help="poll only these source ids (ignores the poll gaps)")
    parser.add_argument("--no-shock", action="store_true", help="skip the futures, crude and yield shock check")
    parser.add_argument("--no-price", action="store_true", help="do not read a live price for an alert (tests)")
    parser.add_argument("--max-age", type=float, metavar="SECONDS", help="debug: treat items up to this old as fresh (default 1800); a live proof of old events")
    parser.add_argument("--db", metavar="PATH", help="store file (default var/news_watch.sqlite)")


def _day(text: str | None, flag: str) -> date | None:
    if text is None:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise UsageError(f"{flag} needs a date like 2026-11-24") from None


def _alert_row(a: dict) -> dict:
    keep = ("kind", "name", "symbol", "event", "sub", "confirmed", "why", "text", "alert_at", "first_public", "delay_s",
            "sources", "dedupe_key", "cluster_id", "summary")
    return {k: a.get(k) for k in keep}


def _ct_now() -> date:
    return datetime.now(timezone.utc).astimezone(output.CT).date()


def run(args, ctx: Context) -> Result:
    if args.replay:
        res = replay.run(args.replay)
        return Result(res, [] if res["pass"] else ["replay: at least one case failed"])
    store = store_mod.Store(args.db)
    try:
        watch = watchsets.load()
        if args.status:
            now = ctx.now().timestamp()
            return Result({"store": str(store.path), "counts": store.counts(), "health": poll.health(store, watch, now),
                           "watched": {"held": sorted(watch.held), "watch": len(watch.watch)},
                           "sources": [d.id for d in feeds.source_table(watch.symbols)]})
        fetcher = Fetcher()
        if args.validate:
            return _validate(args, store, watch, fetcher, ctx)
        if not store.try_lock():
            return Result({"asOf": output.as_of(), "skipped": "another news-watch run holds the lock", "alerts": [], "health": [],
                           "failures": [], "polled": 0, "newItems": 0})
        now = ctx.now().timestamp()
        only = set(args.only.split(",")) if args.only else None
        engine = Engine(store, watch, price_fn=None if args.no_price else (lambda s: market_data.price_for_alert(s, fetcher)),
                        move_fn=lambda s: market_data.move_5min(s, fetcher),
                        max_age=args.max_age or MAX_AGE)
        out = poll.run_once(store, watch, fetcher, now, engine, only, do_shock=not args.no_shock)
        wakes = []
        for a in out["alerts"]:
            if args.wake:
                path = wake_out.emit(a)
                if path:
                    wakes.append(path.name)
        data = {
            "asOf": output.as_of(), "requests": fetcher.requests_made, "polled": len(out["polled"]),
            "sources": out["polled"], "newItems": out["new_items"], "stats": out["stats"],
            "alerts": [_alert_row(a) for a in out["alerts"]], "quiet": engine.quiet, "shocks": out["shocks"], "wakeFiles": wakes,
            "health": out["health"], "failures": out["failures"], "store": store.counts(),
        }
        warnings = list(out["failures"])[:10]
        missing = []
        if out["polled"] and all(p["error"] for p in out["polled"]):
            missing = [{"source": p["source"], "reason": p["error"]} for p in out["polled"][:5]]
        return Result(data, warnings, missing)
    finally:
        store.close()


def _validate(args, store, watch, fetcher, ctx) -> Result:
    end = _day(args.end, "--to") or _ct_now()
    start = _day(args.start, "--from")
    if start is None:
        days = validate.weekdays(end - timedelta(days=7), end)
        start = days[-2] if len(days) >= 2 else end
    from ..news import poll as poll_mod
    poll_mod.refresh_cik_map(store, fetcher, watch, ctx.now().timestamp())
    a, z = validate.day_bounds(start, end)
    events, failures = validate.sec_events(fetcher, watch, a, z)
    events += validate.halt_events(store, watch, a, z)
    alerts = [dict(r) for r in store.alerts_between(a, z) if r["kind"] == "alert"]
    built = {}
    for d in validate.weekdays(start, end):
        v = store.meta(f"newsletter_built:{d.isoformat()}")
        built[d.isoformat()] = float(v) if v else None
    report = validate.evaluate(events, alerts, start, end, built, args.newsletter_by)
    report["failures"] = failures
    return Result(report, failures[:10])
