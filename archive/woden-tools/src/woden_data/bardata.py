"""Load daily bars for one symbol: cache first, then the selected bars source.

Shared by `bars`, `technicals` and `scan`. Always fetches the 2 year history; the
commands cut it to the range they need.

Cache rule: stored bars are good when they are younger than 15 minutes, or when the
market is closed now and the bars were fetched after the last session close. Bars fetched
before the close, when the close has passed since, are never good.
"""

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from . import market, output, sources
from .cache import StoredBars
from .core import CacheInfo, Context
from .errors import UsageError

SYMBOL = re.compile(r"^[A-Za-z0-9.^=-]{1,12}$")
FRESH_SECONDS = 15 * 60
STALE_DAYS = 4


def check_symbol(text: str) -> str:
    if not SYMBOL.fullmatch(text or ""):
        raise UsageError("symbol must be 1 to 12 characters of letters, digits and . ^ = -")
    return text.upper()


@dataclass
class Loaded:
    symbol: str
    source: str
    rows: list[dict]
    meta: dict
    dropped: int
    cache: CacheInfo
    partial: bool  # the last bar is of a session that was not finished when the bars were fetched
    warnings: list[str] = field(default_factory=list)

    @property
    def last_date(self) -> str:
        return self.rows[-1]["date"]


def _partial_at(fetched_at: datetime, last_date: str) -> bool:
    return fetched_at < market.session_end(date.fromisoformat(last_date))


def _usable(stored: StoredBars, source_label: str, now: datetime) -> bool:
    if stored.source != source_label or not stored.rows:
        return False
    partial = _partial_at(stored.fetched_at, stored.rows[-1]["date"])
    if partial and now >= market.session_end(date.fromisoformat(stored.rows[-1]["date"])):
        return False  # the session ended after the fetch: the last bar is not final
    if now - stored.fetched_at < timedelta(seconds=FRESH_SECONDS):
        return True
    return not market.is_open(now) and stored.fetched_at >= market.last_close_before(now)


def load(ctx: Context, symbol: str) -> Loaded:
    source = sources.get("bars")
    now = ctx.now()
    stored = None if ctx.no_cache else ctx.cache.load_bars(symbol)
    if stored is not None and _usable(stored, source.SOURCE, now):
        loaded = Loaded(
            symbol,
            stored.source,
            stored.rows,
            stored.meta,
            stored.dropped,
            CacheInfo(True, stored.fetched_at),
            _partial_at(stored.fetched_at, stored.rows[-1]["date"]),
        )
    else:
        bar_set = source.fetch(ctx, symbol)
        fetched = ctx.now()
        ctx.cache.save_bars(symbol, bar_set.source, bar_set.rows, bar_set.meta, bar_set.dropped, fetched)
        loaded = Loaded(
            symbol,
            bar_set.source,
            bar_set.rows,
            bar_set.meta,
            bar_set.dropped,
            CacheInfo(False, fetched),
            _partial_at(fetched, bar_set.rows[-1]["date"]),
        )
    if loaded.dropped:
        loaded.warnings.append(f"{loaded.dropped} row(s) with a null price field were dropped")
    last = date.fromisoformat(loaded.last_date)
    age = output.now_ny().date() - last
    if age > timedelta(days=STALE_DAYS):
        loaded.warnings.append(f"stale data: the last bar is {loaded.last_date} ({age.days} days old)")
    if loaded.partial:
        loaded.warnings.append(f"the last bar ({loaded.last_date}) is partial: its session was not finished")
    return loaded
