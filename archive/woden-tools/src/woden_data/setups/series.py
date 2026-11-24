"""Daily bar arrays for one symbol, with the values every setup rule reads. Pure; no network.

Each array is as long as the bars. A position without enough history holds None.
Formulas follow the design (2.5): ATR = 14-day Wilder ATR, stretch = (close - SMA20) / ATR,
volume ratio = volume / mean volume of the 20 sessions before it.
"""

import math

from .. import indicators as ind

MIN_BARS = 60


class Series:
    __slots__ = (
        "symbol", "dates", "o", "h", "l", "c", "v", "n", "sma20", "sma50", "sma200", "atr", "rsi", "vavg20",
        "vavg50", "stretch", "rv20", "ret63", "index",
    )

    def __init__(self, symbol: str, rows: list[dict]):
        self.symbol = symbol
        rows = [r for r in rows if None not in (r["open"], r["high"], r["low"], r["close"]) and r["volume"] is not None]
        self.dates = [r["date"] for r in rows]
        self.o = [r["open"] for r in rows]
        self.h = [r["high"] for r in rows]
        self.l = [r["low"] for r in rows]
        self.c = [r["close"] for r in rows]
        self.v = [r["volume"] for r in rows]
        self.n = n = len(rows)
        self.sma20, self.sma50, self.sma200 = (ind.sma(self.c, k) for k in (20, 50, 200))
        self.atr = ind.atr(self.h, self.l, self.c, 14)
        self.rsi = ind.rsi(self.c, 14)
        self.vavg20 = _prior_mean(self.v, 20)
        self.vavg50 = _prior_mean(self.v, 50)
        self.stretch = [
            None if self.sma20[i] is None or not self.atr[i] else (self.c[i] - self.sma20[i]) / self.atr[i]
            for i in range(n)
        ]
        self.rv20 = _realized(self.c, 20)
        self.ret63 = [None] * n
        for i in range(63, n):
            if self.c[i - 63] > 0:
                self.ret63[i] = self.c[i] / self.c[i - 63] - 1
        self.index = {d: i for i, d in enumerate(self.dates)}

    def ready(self, i: int) -> bool:
        """True when SMA200, ATR and RSI exist at `i` (so every rule can read them)."""
        return i >= 0 and None not in (self.sma200[i], self.atr[i], self.rsi[i], self.vavg20[i])

    def vol_ratio(self, i: int) -> float | None:
        avg = self.vavg20[i]
        return self.v[i] / avg if avg else None


def _prior_mean(values: list[float], n: int) -> list[float | None]:
    """Mean of the `n` values BEFORE each position (the position itself is left out)."""
    out: list[float | None] = [None] * len(values)
    if len(values) <= n:
        return out
    window = sum(values[:n])
    out[n] = window / n
    for i in range(n + 1, len(values)):
        window += values[i - 1] - values[i - 1 - n]
        out[i] = window / n
    return out


def _realized(closes: list[float], n: int) -> list[float | None]:
    """Standard deviation of the last `n` daily returns (a fraction, not annualized). None until n returns exist."""
    size = len(closes)
    out: list[float | None] = [None] * size
    rets = [None] + [closes[i] / closes[i - 1] - 1 if closes[i - 1] > 0 else 0.0 for i in range(1, size)]
    for i in range(n, size):
        window = rets[i - n + 1 : i + 1]
        mean = sum(window) / n
        out[i] = math.sqrt(sum((x - mean) ** 2 for x in window) / n)
    return out
