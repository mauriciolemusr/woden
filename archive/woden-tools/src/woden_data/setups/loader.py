"""Read stored daily bars in bulk (one read-only SQLite query) and refresh the stale ones through `bardata`.

The scan reads `bars` straight from the store: 500+ symbols in one query. Names whose last bar is older than the
last finished session (or was fetched before that session closed) go through `bardata.load`, which fetches Yahoo
daily bars and writes them to the same store. Raw prices are used for live levels; split- and dividend-adjusted
prices (adj_close / close) are used for the 2-year history.
"""

import sqlite3
from datetime import date, datetime, timedelta, timezone

from .. import bardata, market, output
from ..config import db_path
from ..errors import DataError, DeadlineExceeded, RateLimited
from .series import MIN_BARS, Series

CHUNK = 400


def connect_ro(path=None) -> sqlite3.Connection:
    p = path or db_path()
    return sqlite3.connect(f"file:{p.as_posix()}?mode=ro", uri=True, timeout=30)


def target_session(now: datetime) -> str:
    """Date (New York) of the last finished session."""
    return market.last_close_before(now).astimezone(output.NY).date().isoformat()


def stored_state(conn, symbols: list[str]) -> dict[str, tuple[str | None, str | None, dict]]:
    """symbol -> (last bar date, fetched_at of the bars, meta). Missing symbol = not in the store."""
    import json

    out: dict[str, tuple[str | None, str | None, dict]] = {}
    for k in range(0, len(symbols), CHUNK):
        part = symbols[k : k + CHUNK]
        q = ",".join("?" * len(part))
        last = dict(conn.execute(f"SELECT symbol, MAX(date) FROM bars WHERE symbol IN ({q}) GROUP BY symbol", part))
        for sym, fetched, meta in conn.execute(f"SELECT symbol, fetched_at, meta FROM bars_meta WHERE symbol IN ({q})", part):
            try:
                m = json.loads(meta)
            except ValueError:
                m = {}
            out[sym] = (last.get(sym), fetched, m)
    return out


def needs_refresh(last_date: str | None, fetched_at: str | None, target: str) -> bool:
    if last_date is None or fetched_at is None:
        return True
    if last_date < target:
        return True
    fetched = datetime.fromisoformat(fetched_at).astimezone(timezone.utc)
    return fetched < market.session_end(date.fromisoformat(last_date))  # the last bar was partial when fetched


def refresh(ctx, symbols: list[str], target: str, reserve: float = 15.0) -> dict:
    """Fetch fresh bars for the symbols that need it. Stop when `reserve` seconds are left. Returns counts."""
    conn = connect_ro()
    try:
        state = stored_state(conn, symbols)
    finally:
        conn.close()
    todo = [s for s in symbols if needs_refresh(*(state.get(s, (None, None, {}))[:2]), target)]
    done, failed, stopped = 0, [], None
    for sym in todo:
        if ctx.deadline.remaining() < reserve:
            stopped = "deadline"
            break
        try:
            bardata.load(ctx, sym)
            done += 1
        except (DeadlineExceeded, RateLimited) as error:
            stopped = error.reason
            break
        except DataError as error:
            failed.append({"symbol": sym, "reason": error.reason})
    return {
        "checked": len(symbols), "stale": len(todo), "refreshed": done, "failed": failed,
        "notRun": len(todo) - done - len(failed) if stopped else 0, "stopped": stopped,
    }


def load_series(conn, symbols: list[str], adjusted: bool = False, first_date: str | None = None) -> dict[str, Series]:
    """symbol -> Series for every symbol with at least MIN_BARS bars."""
    rows: dict[str, list[dict]] = {}
    for k in range(0, len(symbols), CHUNK):
        part = symbols[k : k + CHUNK]
        q = ",".join("?" * len(part))
        sql = f"SELECT symbol, date, open, high, low, close, adj_close, volume FROM bars WHERE symbol IN ({q})"
        params = list(part)
        if first_date:
            sql += " AND date >= ?"
            params.append(first_date)
        for sym, d, o, h, lo, c, adj, v in sorted(conn.execute(sql, params), key=lambda r: (r[0], r[1])):
            f = 1.0
            if adjusted and adj and c:
                f = adj / c
            rows.setdefault(sym, []).append(
                {
                    "date": d, "open": None if o is None else o * f, "high": None if h is None else h * f,
                    "low": None if lo is None else lo * f, "close": None if c is None else c * f, "volume": v,
                }
            )
    return {s: Series(s, r) for s, r in rows.items() if len(r) >= MIN_BARS}
