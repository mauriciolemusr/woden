"""ApeWisdom mentions for the scanner: all pages once per run, and the daily baseline store.

`read_all` fetches every ApeWisdom page one time, so a run needs one call per page and not one call per symbol.
The baseline store keeps ONE mention count per symbol per New York date (the largest of that day).
Baseline = mean of the stored counts of the 30 calendar days before today, only when at least 20 days are stored.
"""

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from .core import Context
from .errors import DataError
from .sources import apewisdom
from .sources._util import fetch_checked

SOURCE = apewisdom.SOURCE
TTL = apewisdom.TTL  # 15 minutes
MAX_PAGES = 30
BASELINE_WINDOW_DAYS = 30
BASELINE_MIN_DAYS = 20


@dataclass
class Board:
    """The ApeWisdom list as read in this run."""

    rows: dict[str, dict] = field(default_factory=dict)  # TICKER -> apewisdom row (rank, mentions, ...)
    pages_read: int = 0
    total_pages: int | None = None
    complete: bool = False  # every page was read: a symbol that is not in `rows` is truly not on the list
    as_of: datetime | None = None  # oldest fetch time of the pages
    cache_hits: int = 0
    failure: str | None = None  # why a later page failed


def read_all(ctx: Context) -> Board:
    """Read all pages. Raise when page 1 fails. A later page that fails ends the read and sets `failure`."""
    board = Board()
    fetched: list[datetime] = []
    page = 1
    while page <= MAX_PAGES:
        try:
            data, info = fetch_checked(
                ctx, apewisdom.URL.format(page=page), None, source=SOURCE, ttl=TTL, parse=apewisdom.check_page
            )
        except DataError as error:
            if page == 1:
                raise
            board.failure = f"page {page}: {error.reason}"
            break
        results = data["results"]
        board.pages_read += 1
        board.cache_hits += info.hit
        fetched.append(info.fetched_at)
        pages = apewisdom.to_int(data.get("pages"))
        if pages is not None:
            board.total_pages = pages
        for raw in results:
            ticker = str(raw["ticker"]).upper()
            if ticker not in board.rows:  # the first copy has the better rank
                board.rows[ticker] = apewisdom.parse_row(raw)
        if (board.total_pages is not None and page >= board.total_pages) or not results:
            board.complete = True
            break
        page += 1
    board.as_of = min(fetched)
    return board


def baselines(ctx: Context, today: date) -> dict[str, tuple[int, float]]:
    """Per symbol: (days stored, mean count) over the 30 calendar days before `today`."""
    first = today - timedelta(days=BASELINE_WINDOW_DAYS)
    return ctx.cache.mention_stats(first.isoformat(), (today - timedelta(days=1)).isoformat())


def baseline_for(stats: dict[str, tuple[int, float]], symbol: str) -> tuple[float | None, int, str | None]:
    """Return (baseline or None, days stored, warning or None)."""
    days, mean = stats.get(symbol, (0, 0.0))
    if days >= BASELINE_MIN_DAYS:
        return mean, days, None
    return None, days, f"mention baseline: {days} of {BASELINE_MIN_DAYS} days stored; not scored"


def record(ctx: Context, board: Board, today: date) -> int:
    """Store today's count for every ticker of the board. Return how many were written."""
    counts = {t: r["mentions"] for t, r in board.rows.items() if r.get("mentions") is not None}
    if counts:
        ctx.cache.record_mentions(today.isoformat(), counts)
    return len(counts)
