"""Reddit RSS: count posts that mention a symbol. Hard limit: one request per 65 s (core pacing table).

The cache keeps the raw feed text (15 minutes) so a second symbol costs no request. The
output has counts and times only: no post text, no user names.
"""

import re
from datetime import datetime

from .. import output
from ..core import CacheInfo, Context
from ..errors import DataError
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


def read(ctx: Context, symbol: str, wait: bool) -> tuple[dict, list[str], list[dict]]:
    """Return (block, warnings, missing).

    Cached feeds are used first. Without `wait`, a feed that is not cached is fetched only when
    the limit allows a request now. With `wait`, each one waits for its slot (inside the deadline).
    """
    dollar_only = symbol in STOPLIST
    warnings: list[str] = []
    if dollar_only:
        warnings.append(f"reddit: {symbol} is a common word; only the ${symbol} form is counted")
    pattern = mention_pattern(symbol, dollar_only)
    subs: dict = {}
    missing: list[dict] = []
    feeds = {sub: cached(ctx, sub) for sub in SUBS}
    for sub in SUBS:
        got = feeds[sub]
        if got is None:
            seconds = ctx.http.wait_needed(HOST)
            if seconds > 0 and (not wait or seconds >= ctx.deadline.remaining()):
                reason = f"reddit allows one request per 65 s; the next one is possible in {int(seconds) + 1} s"
                missing.append({"source": SOURCE, "sub": sub, "reason": reason, "retryInSeconds": int(seconds) + 1})
                subs[sub] = None
                continue
            try:
                got = fetch(ctx, sub)
            except DataError as error:
                missing.append({"source": SOURCE, "sub": sub, "reason": error.reason})
                subs[sub] = None
                continue
        subs[sub] = summarize(got[0], sub, pattern, got[1])
    present = [v for v in subs.values() if v is not None]
    block = {
        "source": SOURCE,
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
