"""Daily bars for the ledger: one loader per run, cached per symbol. Tests pass a plain dict of rows.

`Closes(loader)`: `loader(symbol) -> list of bar dicts` (date, open, high, low, close) or raises. A symbol that cannot be
loaded is remembered in `failed` and reads as no bars (callers print MISSING). A bar of today counts only after the
close (16:00 New York), so a half-finished session is never used as a close.
"""

from datetime import datetime, timedelta

from .. import output


class Closes:
    def __init__(self, loader, now: datetime | None = None, source: str = "daily bars"):
        self._loader = loader
        self._cache: dict[str, list[dict]] = {}
        self.failed: dict[str, str] = {}
        self.source = source
        self._now = now

    def _last_final(self) -> str:
        """The date of the last session that is over: today after 16:00 New York, else the day before."""
        now = (self._now or output.now_ny()).astimezone(output.NY)
        day = now.date()
        return day.isoformat() if (now.hour, now.minute) >= (16, 0) else (day - timedelta(days=1)).isoformat()

    def bars(self, symbol: str) -> list[dict]:
        symbol = symbol.upper()
        if symbol not in self._cache:
            try:
                rows = list(self._loader(symbol))
            except Exception as error:  # a source error must not stop a review
                self.failed[symbol] = f"bars for {symbol} unavailable ({type(error).__name__})"
                rows = []
            last_final = self._last_final()
            rows = [r for r in rows if r["date"] <= last_final]
            self._cache[symbol] = sorted(rows, key=lambda r: r["date"])
        return self._cache[symbol]

    def close_on(self, symbol: str, day: str) -> tuple[float, str] | None:
        """(close, date) of the last bar on or before `day`, or None."""
        found = None
        for r in self.bars(symbol):
            if r["date"] <= day:
                found = r
            else:
                break
        return (found["close"], found["date"]) if found and found.get("close") is not None else None

    def last(self, symbol: str) -> dict | None:
        rows = self.bars(symbol)
        return rows[-1] if rows else None

    def after(self, symbol: str, day: str) -> list[dict]:
        """Final bars strictly after `day`, oldest first."""
        return [r for r in self.bars(symbol) if r["date"] > day]


def ctx_loader(ctx, offline: bool = False):
    """A loader that reads bars through the woden-data cache (network only when the cache is not good)."""
    from .. import bardata
    from ..commands.bars import load_cached

    def load(symbol: str) -> list[dict]:
        loaded = load_cached(ctx, symbol)[0] if offline else bardata.load(ctx, symbol)
        return [r for r in loaded.rows if r.get("close") is not None]

    return load
