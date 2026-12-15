"""Values that need the whole universe on one date: RS63 percentile, breadth, median realized move,
SPY and sector fund state, driver funds. Built once per run from `Series` objects. Pure.

RS63 = 63-day return of the name minus the 63-day return of SPY (design 2.0 terms).
Percentile = share of the universe with a lower RS63 (0 = weakest, 1 = strongest).
"""

from bisect import bisect_left
from statistics import median

from .series import Series

SECTOR_FUNDS = ["XLK", "XLF", "XLV", "XLY", "XLP", "XLE", "XLI", "XLB", "XLU", "XLRE", "XLC"]
DRIVER_OF = {"XLE": "USO"}  # sector fund -> driver fund. Banks need the 10-year yield: no bars stored (MISSING).
DRIVER_STALE_DAYS = 6


class Market:
    def __init__(self, universe: dict[str, Series], spy: Series | None, funds: dict[str, Series] | None = None):
        self.universe = universe
        self.spy = spy
        self.funds = funds or {}
        self.rs: dict[str, list[float | None]] = {}
        self._rs_sorted: dict[str, list[float]] = {}
        self._above50: dict[str, list[int]] = {}
        self._rv: dict[str, list[float]] = {}
        self._build()

    # ---- build ----------------------------------------------------------

    def _spy_ret63(self, date: str):
        if self.spy is None:
            return None
        i = self.spy.index.get(date)
        return None if i is None else self.spy.ret63[i]

    def _build(self) -> None:
        by_date_rs: dict[str, list[float]] = {}
        above: dict[str, list[int]] = {}
        rvs: dict[str, list[float]] = {}
        for sym, s in self.universe.items():
            arr: list[float | None] = [None] * s.n
            for i in range(s.n):
                d = s.dates[i]
                if s.ret63[i] is not None:
                    base = self._spy_ret63(d)
                    if base is not None:
                        arr[i] = s.ret63[i] - base
                        by_date_rs.setdefault(d, []).append(arr[i])
                if s.sma50[i] is not None:
                    a = above.setdefault(d, [0, 0])
                    a[1] += 1
                    a[0] += 1 if s.c[i] > s.sma50[i] else 0
                if s.rv20[i] is not None:
                    rvs.setdefault(d, []).append(s.rv20[i])
            self.rs[sym] = arr
        self._rs_sorted = {d: sorted(v) for d, v in by_date_rs.items()}
        self._above50 = above
        self._rv = {d: [median(v)] for d, v in rvs.items()}

    # ---- lookups --------------------------------------------------------

    def rs_of(self, sym: str, i: int):
        arr = self.rs.get(sym)
        return None if arr is None else arr[i]

    def rs_pct(self, date: str, value) -> float | None:
        ranked = self._rs_sorted.get(date)
        if value is None or not ranked or len(ranked) < 20:
            return None
        return bisect_left(ranked, value) / len(ranked)

    def breadth(self, date: str) -> float | None:
        a = self._above50.get(date)
        return None if not a or a[1] < 20 else a[0] / a[1]

    def med_rv(self, date: str):
        v = self._rv.get(date)
        return v[0] if v else None

    def universe_size(self, date: str) -> int:
        return len(self._rs_sorted.get(date, ()))

    def _spy_i(self, date: str):
        return None if self.spy is None else self.spy.index.get(date)

    def spy_above_sma50(self, date: str):
        i = self._spy_i(date)
        if i is None or self.spy.sma50[i] is None:
            return None
        return self.spy.c[i] > self.spy.sma50[i]

    def spy_state(self, date: str) -> dict | None:
        i = self._spy_i(date)
        if i is None or self.spy.sma50[i] is None:
            return None
        s = self.spy
        return {
            "close": s.c[i], "sma50": s.sma50[i], "rsi14": s.rsi[i], "aboveSma50": s.c[i] > s.sma50[i],
            "ret20": (s.c[i] / s.c[i - 20] - 1) if i >= 20 else None, "date": date, "source": "bars",
        }

    def washout(self, date: str, k: int = 5):
        """True when, in the last `k` sessions, SPY RSI was 30 or less or breadth was 20% or less. None = no data."""
        i = self._spy_i(date)
        if i is None or i < k or self.spy.rsi[i] is None:
            return None
        for j in range(i - k + 1, i + 1):
            b = self.breadth(self.spy.dates[j])
            if (self.spy.rsi[j] is not None and self.spy.rsi[j] <= 30) or (b is not None and b <= 0.20):
                return True
        return False

    def spy_above_prior_high(self, date: str):
        i = self._spy_i(date)
        if i is None or i < 1:
            return None
        return self.spy.c[i] > self.spy.h[i - 1]

    def fund_below_sma50(self, fund: str | None, date: str):
        s = self.funds.get(fund) if fund else None
        i = None if s is None else s.index.get(date)
        if i is None or s.sma50[i] is None:
            return None
        return s.c[i] < s.sma50[i]

    def fund_ret20(self, fund: str | None, date: str):
        s = self.funds.get(fund) if fund else None
        i = None if s is None else s.index.get(date)
        if i is None or i < 20:
            return None
        return s.c[i] / s.c[i - 20] - 1

    def driver(self, fund: str | None, date: str) -> dict | None:
        """State of the driver fund of a sector fund on `date`, or None (MISSING or stale)."""
        name = DRIVER_OF.get(fund or "")
        s = self.funds.get(name) if name else None
        if s is None or not s.n:
            return None
        i = s.index.get(date)
        if i is None:  # allow a driver bar a few days old
            older = [d for d in s.dates if d <= date]
            if not older:
                return None
            i = s.index[older[-1]]
            from datetime import date as D

            if (D.fromisoformat(date) - D.fromisoformat(s.dates[i])).days > DRIVER_STALE_DAYS:
                return None
        if i < 20 or s.sma50[i] is None or s.sma50[i - 10] is None:
            return None
        return {
            "fund": name, "asOf": s.dates[i], "close": s.c[i], "sma50": s.sma50[i],
            "aboveRisingSma50": s.c[i] > s.sma50[i] and s.sma50[i] > s.sma50[i - 10],
            "gain20": s.c[i] / s.c[i - 20] - 1,
        }

    def sector_ranks(self, date: str) -> list[tuple[str, float]]:
        """Sector funds, strongest first, by 20-day return minus SPY 20-day return."""
        i = self._spy_i(date)
        if i is None or i < 20:
            return []
        spy20 = self.spy.c[i] / self.spy.c[i - 20] - 1
        out = []
        for f in SECTOR_FUNDS:
            r = self.fund_ret20(f, date)
            if r is not None:
                out.append((f, r - spy20))
        return sorted(out, key=lambda t: -t[1])
