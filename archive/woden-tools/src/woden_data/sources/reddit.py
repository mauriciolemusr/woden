"""Reddit RSS: count posts that mention a symbol. Hard limit: one request per 65 s (core pacing table).

The cache keeps the raw feed text (15 minutes) so a second symbol costs no request. The
output has counts and times only: no post text, no user names.
"""

import re
from datetime import datetime

from .. import output
from ..core import CacheInfo, Context
from ..errors import DataError, RateLimited
from . import rss

SOURCE = "reddit_rss"
HOST = "www.reddit.com"
URL = "https://www.reddit.com/r/{sub}/new/.rss"
SUBS = ("wallstreetbets", "stocks", "options")
TTL = 15 * 60
WAIT_TIMEOUT = 240.0  # --reddit-wait raises the command deadline to this many seconds

# Symbols that are also common words (or common market slang). For these only `$SYM` counts.
STOPLIST = frozenset(
    """A AI ALL AM AN ANY ARE AS AT BE BIG BY CAN CEO COST DAY DD EV FOR FUN GO GOOD HAS HE HOME
    HOT IPO IT KEY LOW MAN MAY ME NEW NOW OF ON ONE OPEN OR OUT PLAY PUMP REAL RUN SEE SO TOO TWO UP
    US WELL WIN YOU""".split()
)


def mention_pattern(symbol: str, dollar_only: bool) -> re.Pattern:
    """Upper-case match only. Whole word, or `$SYM`. A stoplist symbol matches `$SYM` only."""
    body = re.escape(symbol)
    edge = r"(?![A-Za-z0-9])"
    dollar = rf"(?<![A-Za-z0-9])\${body}{edge}"
    if dollar_only:
        return re.compile(dollar)
    return re.compile(rf"(?<![A-Za-z0-9$]){body}{edge}|{dollar}")


def count(posts: list[dict], pattern: re.Pattern) -> int:
    """Number of posts that mention the symbol at least once (title and content)."""
    return sum(1 for p in posts if pattern.search(f"{p['title']} {p['content']}"))


def key(sub: str) -> str:
    return f"reddit_feed:{sub}"


def cached(ctx: Context, sub: str) -> tuple[str, CacheInfo] | None:
    if ctx.no_cache:
        return None
    hit = ctx.cache.get_response(key(sub), TTL, ctx.now())
    return (hit[0], CacheInfo(True, hit[1])) if hit else None


def fetch(ctx: Context, sub: str) -> tuple[str, CacheInfo]:
    text = ctx.http.get(URL.format(sub=sub), expect="text")
    rss.parse_items(text, f"{SOURCE} {sub}")  # refuse a bad reply before it is cached
    fetched = ctx.now()
    ctx.cache.put_response(key(sub), SOURCE, text, fetched)
    return text, CacheInfo(False, fetched)


def summarize(text: str, sub: str, pattern: re.Pattern, info: CacheInfo) -> dict:
    posts = rss.parse_items(text, f"{SOURCE} {sub}")
    times = sorted(p["published"] for p in posts if p["published"] is not None)

    def iso(moment: datetime | None):
        return output.iso_ny(moment) if moment else None

    return {
        "posts": len(posts),
        "mentions": count(posts, pattern),
        "oldestPostAt": iso(times[0] if times else None),
        "newestPostAt": iso(times[-1] if times else None),
        "asOf": output.iso_ny(info.fetched_at),
        "cache": info.to_dict(),
    }


def fetch_classified(ctx: Context, sub: str) -> tuple[str, CacheInfo] | dict:
    """Fetch one feed. Return the feed or a failed feed dict (status rate_limited or error).

    The client paces every retry. A retry after a failure needs a 65 s gap, and that often does
    not fit the deadline, so the client then raises RateLimited whatever the first failure was.
    A response hook records the real HTTP status, so a 5xx stays `error` and a 429 stays
    `rate_limited`. A pacing refusal before any request is sent is `rate_limited`.
    """
    statuses: list[int] = []
    hooks = ctx.http.session.hooks["response"]
    hook = lambda response, *args, **kwargs: statuses.append(response.status_code)  # noqa: E731
    hooks.append(hook)
    sent = ctx.http.requests_made
    try:
        return fetch(ctx, sub)
    except RateLimited as error:
        if statuses and statuses[-1] >= 500:
            return _feed("error", f"{HOST} not available (HTTP {statuses[-1]})")
        if not statuses and ctx.http.requests_made > sent:
            return _feed("error", f"network error or timeout talking to {HOST}")
        return _feed("rate_limited", f"{HOST} rate limit (HTTP 429)" if statuses and statuses[-1] == 429 else error.reason)
    except DataError as error:
        return _feed("error", error.reason)
    finally:
        hooks.remove(hook)


def _feed(status: str, reason: str, **more) -> dict:
    return {"status": status, "reason": reason, **more}


def _names(subs: dict, status: str) -> str:
    return ", ".join(sub for sub, feed in subs.items() if feed["status"] == status)


def block_status(counts: dict) -> str:
    """`ok` (all ok), `partial` (some ok), else the worst kind: rate_limited, error, skipped."""
    if counts["ok"] == sum(counts.values()):
        return "ok"
    if counts["ok"]:
        return "partial"
    if counts["rateLimited"]:
        return "rate_limited"
    return "error" if counts["error"] else "skipped"


def read(ctx: Context, symbol: str, wait: bool, skip: bool = False) -> tuple[dict, list[str], list[dict]]:
    """Return (block, warnings, missing).

    Every feed in `subs` has a `status`: ok, skipped (not attempted), rate_limited or error
    (both attempted). Only rate_limited and error feeds go to `missing`: a skipped feed is what
    the caller asked for.

    Cached feeds are used first. Without `wait`, a feed that is not cached is fetched only when
    the limit allows a request now; otherwise it is skipped. With `wait`, each one waits for its
    slot (inside the deadline). With `skip`, no feed is read and no request is sent.
    """
    dollar_only = symbol in STOPLIST
    warnings: list[str] = []
    if dollar_only and not skip:
        warnings.append(f"reddit: {symbol} is a common word; only the ${symbol} form is counted")
    pattern = mention_pattern(symbol, dollar_only)
    subs: dict = {}
    for sub in SUBS:
        if skip:
            subs[sub] = _feed("skipped", "not_requested")
            continue
        got = cached(ctx, sub)
        if got is None:
            seconds = ctx.http.wait_needed(HOST)
            if seconds > 0 and not wait:
                subs[sub] = _feed("skipped", "limit_window", retryInSeconds=int(seconds) + 1)
                continue
            if seconds > 0 and seconds >= ctx.deadline.remaining():
                subs[sub] = _feed("rate_limited", "wait_exceeds_deadline")
                continue
            got = fetch_classified(ctx, sub)
            if isinstance(got, dict):
                subs[sub] = got
                continue
        subs[sub] = {"status": "ok", **summarize(got[0], sub, pattern, got[1])}

    counts = {"ok": 0, "skipped": 0, "rateLimited": 0, "error": 0}
    for feed in subs.values():
        counts[{"rate_limited": "rateLimited"}.get(feed["status"], feed["status"])] += 1
    missing = [
        {"source": SOURCE, "sub": sub, "status": feed["status"], "reason": feed["reason"]}
        for sub, feed in subs.items()
        if feed["status"] in ("rate_limited", "error")
    ]
    if counts["skipped"]:
        reasons = sorted({f["reason"] for f in subs.values() if f["status"] == "skipped"})
        warnings.append(
            f"reddit SKIPPED for {_names(subs, 'skipped')}: not attempted ({', '.join(reasons)}); "
            "use --reddit-wait to read them"
        )
    if counts["rateLimited"]:
        warnings.append(f"reddit RATE_LIMITED for {_names(subs, 'rate_limited')}: attempted and refused by the source")

    present = [v for v in subs.values() if v["status"] == "ok"]
    block = {
        "source": SOURCE,
        "status": block_status(counts),
        "counts": counts,
        "asOf": min((v["asOf"] for v in present), default=None),
        "symbol": symbol,
        "dollarOnly": dollar_only,
        "cache": {
            "hit": bool(present) and all(v["cache"]["hit"] for v in present),
            "fetchedAt": min((v["cache"]["fetchedAt"] for v in present), default=None),
        },
        "subs": subs,
    }
    return block, warnings, missing
