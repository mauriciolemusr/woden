"""Read daily bars for the chart engine straight from the SQLite store (no network, no fetch).

`bars` rows come from `bardata`/`yahoo_chart` fetches. A row of a session that was not finished when
it was fetched is partial: the last bar of a symbol is dropped when its `bars_meta.fetched_at` is
before the close of that session (the same rule as `bardata`).
"""

import sqlite3
from datetime import date, datetime, timedelta, timezone

from .. import market

CLOSE_WINDOW_DAYS = 140  # calendar days of closes loaded for the 63-session return (about 95 sessions)
STALE_DAYS = 7  # a symbol whose last bar is older than the newest bar by this much is left out


def _utc(text: str) -> datetime:
    return datetime.fromisoformat(text).astimezone(timezone.utc)


def fetched_at(conn: sqlite3.Connection) -> dict[str, datetime]:
    out = {}
    for symbol, text in conn.execute("SELECT symbol, fetched_at FROM bars_meta"):
        try:
            out[symbol] = _utc(text)
        except ValueError:
            continue
    return out


def all_symbols(conn: sqlite3.Connection) -> list[str]:
    return sorted(r[0] for r in conn.execute("SELECT DISTINCT symbol FROM bars"))


def is_partial(last_date: str, fetched: datetime | None) -> bool:
    return fetched is not None and fetched < market.session_end(date.fromisoformat(last_date))


def load_rows(conn: sqlite3.Connection, symbol: str, asof: str | None, fetched: datetime | None) -> list[dict]:
    """Finished daily bars of one symbol up to `asof` (None = all), oldest first. Rows with a null price are skipped."""
    sql = "SELECT date, open, high, low, close, volume FROM bars WHERE symbol = ?"
    params: list = [symbol]
    if asof:
        sql += " AND date <= ?"
        params.append(asof)
    rows = [
        {"date": d, "open": o, "high": h, "low": lo, "close": c, "volume": v}
        for d, o, h, lo, c, v in sorted(conn.execute(sql, params))  # oldest first: the date is the first field
        if None not in (o, h, lo, c)
    ]
    if rows and asof is None and is_partial(rows[-1]["date"], fetched):
        rows = rows[:-1]
    return rows


def universe_closes(conn: sqlite3.Connection, asof: str | None, metas: dict[str, datetime]) -> dict[str, list[tuple[str, float]]]:
    """(date, close) lists of every symbol for the recent window, finished bars only. One query."""
    newest = asof or conn.execute("SELECT MAX(date) FROM bars").fetchone()[0]
    if newest is None:
        return {}
    start = (date.fromisoformat(newest) - timedelta(days=CLOSE_WINDOW_DAYS)).isoformat()
    out: dict[str, list[tuple[str, float]]] = {}
    for symbol, day, close in sorted(conn.execute(
        "SELECT symbol, date, close FROM bars WHERE date >= ? AND date <= ? AND close IS NOT NULL",
        (start, newest),
    )):
        out.setdefault(symbol, []).append((day, close))
    if asof is None:
        for symbol, series in out.items():
            if is_partial(series[-1][0], metas.get(symbol)):
                series.pop()
    return {symbol: series for symbol, series in out.items() if series}
