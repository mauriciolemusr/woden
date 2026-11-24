"""Per-symbol chart analysis. Pure: lists of finished daily bars in, plain numbers out.

Terms (design v2, part 2): ATR = 14-day average true range (Wilder). Stretch = (close - SMA20) / ATR.
RS63 = 63-day return of the name minus 63-day return of SPY. Strength rank = rank of the 63-day
return among the universe (1 = strongest).
"""

from .. import indicators as ind
from .weekly import weekly_bars

MISSING = "MISSING"
MIN_BARS = 50  # SMA50 is the longest average every output needs
RANK_BARS = 64  # 63 sessions of return need 64 closes
GAP_LOOKBACK = 20  # sessions
GAP_MIN_ATR = 0.25  # smallest gap worth a line, in ATR
LEVEL_COUNT = 3  # support and resistance lines kept on each side
MERGE_PCT = 1.0


def _num(value, digits: int = 4):
    return MISSING if value is None else round(value, digits)


def ret63(closes: list[float]) -> float | None:
    """63-session return in percent, or None with fewer than 64 closes."""
    if len(closes) < RANK_BARS or closes[-RANK_BARS] <= 0:
        return None
    return (closes[-1] / closes[-RANK_BARS] - 1.0) * 100.0


def rank_desc(returns: dict[str, float]) -> dict[str, int]:
    """Rank 1 = highest return. Ties go by symbol name, so a rerun gives the same ranks."""
    ranked = sorted(returns, key=lambda s: (-returns[s], s))
    return {symbol: i + 1 for i, symbol in enumerate(ranked)}


def trend_label(close: float, sma50: float | None, sma200: float | None, sma50_before: float | None) -> str:
    """up | down | flat.

    With SMA200: up = close > SMA50 > SMA200, down = close < SMA50 < SMA200 (the `technicals` rule).
    Without SMA200 (a young symbol): up = close > SMA50 and SMA50 above its value 10 sessions ago,
    down = the reverse. Anything else is flat.
    """
    if sma50 is None:
        return "flat"
    if sma200 is not None:
        if close > sma50 > sma200:
            return "up"
        if close < sma50 < sma200:
            return "down"
        return "flat"
    if sma50_before is None:
        return "flat"
    if close > sma50 and sma50 > sma50_before:
        return "up"
    if close < sma50 and sma50 < sma50_before:
        return "down"
    return "flat"


def weekly_trend(weeks: list[dict]) -> str:
    """Weekly trend: up = close > SMA10w > SMA40w, down = the reverse, flat otherwise or with < 10 weeks.

    With 10 to 39 weeks: up = close > SMA10w and the SMA10w rises over 4 weeks; down = the reverse.
    """
    closes = [w["close"] for w in weeks]
    fast = ind.sma(closes, 10)
    if len(closes) < 10 or fast[-1] is None:
        return "flat"
    slow = ind.sma(closes, 40)[-1]
    close = closes[-1]
    if slow is not None:
        if close > fast[-1] > slow:
            return "up"
        if close < fast[-1] < slow:
            return "down"
        return "flat"
    before = fast[-5] if len(fast) >= 5 else None
    if before is None:
        return "flat"
    if close > fast[-1] and fast[-1] > before:
        return "up"
    if close < fast[-1] and fast[-1] < before:
        return "down"
    return "flat"


def open_gaps(rows: list[dict], atr: float | None, lookback: int = GAP_LOOKBACK, min_atr: float = GAP_MIN_ATR) -> list[dict]:
    """Gaps of the last `lookback` sessions that no later bar has closed. Oldest first.

    Gap up on session i: low[i] > high[i-1]; zone = [high[i-1], low[i]]. Gap down: high[i] < low[i-1];
    zone = [high[i], low[i-1]]. A later bar that trades into the zone shrinks it from the near edge; a bar
    that crosses the whole zone closes it. A gap smaller than `min_atr` ATR is not kept.
    Each gap: lo, hi, side (up|down), date.
    """
    start = max(1, len(rows) - lookback)
    min_size = (atr or 0.0) * min_atr
    gaps = []
    for i in range(start, len(rows)):
        prev, cur = rows[i - 1], rows[i]
        if cur["low"] > prev["high"]:
            lo, hi, side = prev["high"], cur["low"], "up"
        elif cur["high"] < prev["low"]:
            lo, hi, side = cur["high"], prev["low"], "down"
        else:
            continue
        for later in rows[i + 1 :]:
            if side == "up":
                if later["low"] <= lo:
                    hi = lo  # closed
                    break
                hi = min(hi, later["low"])
            else:
                if later["high"] >= hi:
                    lo = hi  # closed
                    break
                lo = max(lo, later["high"])
        if hi - lo > 0 and hi - lo >= min_size:
            gaps.append({"lo": lo, "hi": hi, "side": side, "date": cur["date"]})
    return gaps


def merge_levels(groups: list[list[dict]], close: float, count: int = LEVEL_COUNT, merge_pct: float = MERGE_PCT) -> dict:
    """Merge level lists (daily pivots + weekly pivots) into one. Touches add up; price is the touch-weighted mean.

    Levels within `merge_pct` percent of the running mean join. Support = levels below `close`, nearest first.
    Resistance = levels at or above `close`, nearest first.
    """
    flat = sorted((lv for g in groups for lv in g), key=lambda lv: lv["price"])
    merged: list[dict] = []
    for lv in flat:
        if merged and lv["price"] <= merged[-1]["price"] * (1 + merge_pct / 100.0):
            top = merged[-1]
            total = top["touches"] + lv["touches"]
            top["price"] = (top["price"] * top["touches"] + lv["price"] * lv["touches"]) / total
            top["touches"] = total
            top["date"] = max(top["date"], lv["date"])
        else:
            merged.append(dict(lv))
    support = sorted((lv for lv in merged if lv["price"] < close), key=lambda lv: -lv["price"])
    resistance = sorted((lv for lv in merged if lv["price"] >= close), key=lambda lv: lv["price"])
    return {"support": support[:count], "resistance": resistance[:count]}


def chart_levels(rows: list[dict]) -> dict:
    """Support and resistance from daily pivots (5 bars each side, 120 sessions) and weekly pivots (2 weeks, 104 weeks)."""
    close = rows[-1]["close"]
    dates, highs, lows = [r["date"] for r in rows], [r["high"] for r in rows], [r["low"] for r in rows]
    daily = ind.levels(dates, highs, lows, close, window=5, lookback=120, merge_pct=MERGE_PCT, count=50)
    weeks = weekly_bars(rows)
    weekly = {"support": [], "resistance": []}
    if len(weeks) >= 7:
        weekly = ind.levels(
            [w["date"] for w in weeks],
            [w["high"] for w in weeks],
            [w["low"] for w in weeks],
            close,
            window=2,
            lookback=104,
            merge_pct=MERGE_PCT,
            count=50,
        )
    groups = [daily["support"] + daily["resistance"], weekly["support"] + weekly["resistance"]]
    return merge_levels(groups, close)


def analyze(rows: list[dict]) -> dict | None:
    """Full chart analysis of one symbol from finished daily bars (oldest first). None when fewer than MIN_BARS bars."""
    n = len(rows)
    if n < MIN_BARS:
        return None
    dates = [r["date"] for r in rows]
    highs, lows = [r["high"] for r in rows], [r["low"] for r in rows]
    closes, volumes = [r["close"] for r in rows], [r["volume"] for r in rows]
    close = closes[-1]
    sma20, sma50, sma200 = (ind.sma(closes, k) for k in (20, 50, 200))
    atr = ind.atr(highs, lows, closes, 14)[-1]
    if atr is None or atr <= 0 or sma20[-1] is None or sma50[-1] is None:
        return None
    sma50_before = sma50[-11] if n >= 61 else None
    weeks = weekly_bars(rows)
    levels = chart_levels(rows)
    gaps = open_gaps(rows, atr)
    hl = ind.high_low_52w(dates, highs, lows)
    window20 = volumes[-20:]
    avg_vol20 = sum(window20) / 20 if len(window20) == 20 and all(v is not None for v in window20) else None
    ref = {
        "prior_high": _num(highs[-1]),
        "prior_low": _num(lows[-1]),
        "prior_close": _num(close),
        "high20": _num(max(highs[-20:])) if n >= 20 else MISSING,
        "low20": _num(min(lows[-20:])) if n >= 20 else MISSING,
        "high55": _num(max(highs[-55:])) if n >= 55 else MISSING,
        "low55": _num(min(lows[-55:])) if n >= 55 else MISSING,
        "high52w": _num(hl["high"]),
        "low52w": _num(hl["low"]),
        "sma20": _num(sma20[-1]),
        "sma50": _num(sma50[-1]),
        "sma200": _num(sma200[-1]),
        "avg_vol20": _num(avg_vol20, 0),
    }
    return {
        "asOf": dates[-1],
        "bars": n,
        "close": close,
        "trend": trend_label(close, sma50[-1], sma200[-1], sma50_before),
        "weekly_trend": weekly_trend(weeks),
        "stretch": round((close - sma20[-1]) / atr, 2),
        "atr": round(atr, 4),
        "ret63": ret63(closes),
        "support": [round(lv["price"], 4) for lv in levels["support"]],
        "resistance": [round(lv["price"], 4) for lv in levels["resistance"]],
        "level_detail": levels,
        "gaps": gaps,
        "ref": ref,
    }
