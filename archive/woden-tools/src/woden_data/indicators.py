"""Technical indicators. One pure function per formula: lists in, lists or values out.

Every series function returns a list as long as its input. A position that lacks
enough history holds None, never 0. Nothing here rounds: the commands round the
output only.
"""

import math
from datetime import date, timedelta


def sma(values: list[float], n: int) -> list[float | None]:
    """Simple moving average: the mean of the last `n` values. None for the first n-1 positions."""
    out: list[float | None] = [None] * len(values)
    if n <= 0 or len(values) < n:
        return out
    window = sum(values[:n])
    out[n - 1] = window / n
    for i in range(n, len(values)):
        window += values[i] - values[i - n]
        out[i] = window / n
    return out


def ema(values: list[float], n: int) -> list[float | None]:
    """Exponential moving average. Seed = SMA of the first `n` values, at index n-1.

    After the seed: ema[i] = values[i] * k + ema[i-1] * (1 - k), with k = 2 / (n + 1).
    """
    out: list[float | None] = [None] * len(values)
    if n <= 0 or len(values) < n:
        return out
    k = 2.0 / (n + 1)
    out[n - 1] = sum(values[:n]) / n
    for i in range(n, len(values)):
        out[i] = values[i] * k + out[i - 1] * (1 - k)
    return out


def rsi(closes: list[float], n: int = 14) -> list[float | None]:
    """Relative Strength Index with Wilder smoothing.

    change[i] = close[i] - close[i-1]. The first average gain and average loss are the
    plain mean of the first `n` changes (first RSI at index n). After that:
    avg = (previous avg * (n - 1) + current gain or loss) / n.
    RSI = 100 - 100 / (1 + avg gain / avg loss). With no loss, RSI is 100
    (50 when the gain is also 0).
    """
    out: list[float | None] = [None] * len(closes)
    if n <= 0 or len(closes) < n + 1:
        return out
    gains = [max(closes[i] - closes[i - 1], 0.0) for i in range(1, len(closes))]
    losses = [max(closes[i - 1] - closes[i], 0.0) for i in range(1, len(closes))]
    avg_gain = sum(gains[:n]) / n
    avg_loss = sum(losses[:n]) / n
    out[n] = _rsi_value(avg_gain, avg_loss)
    for i in range(n, len(gains)):
        avg_gain = (avg_gain * (n - 1) + gains[i]) / n
        avg_loss = (avg_loss * (n - 1) + losses[i]) / n
        out[i + 1] = _rsi_value(avg_gain, avg_loss)
    return out


def _rsi_value(avg_gain: float, avg_loss: float) -> float:
    if avg_loss == 0:
        return 50.0 if avg_gain == 0 else 100.0
    return 100.0 - 100.0 / (1.0 + avg_gain / avg_loss)


def macd(
    closes: list[float], fast: int = 12, slow: int = 26, signal: int = 9
) -> tuple[list[float | None], list[float | None], list[float | None]]:
    """MACD. Return (line, signal, histogram).

    line = EMA(fast) - EMA(slow), first value at index slow-1.
    signal = EMA(signal) of the line values (seed = SMA of the first `signal` line values).
    histogram = line - signal.
    """
    fast_ema, slow_ema = ema(closes, fast), ema(closes, slow)
    line: list[float | None] = [
        f - s if f is not None and s is not None else None for f, s in zip(fast_ema, slow_ema)
    ]
    first = next((i for i, v in enumerate(line) if v is not None), None)
    sig: list[float | None] = [None] * len(closes)
    if first is not None:
        tail = ema([v for v in line[first:]], signal)
        sig[first:] = tail
    hist = [l - s if l is not None and s is not None else None for l, s in zip(line, sig)]
    return line, sig, hist


def atr(highs: list[float], lows: list[float], closes: list[float], n: int = 14) -> list[float | None]:
    """Average True Range with Wilder smoothing.

    TR[0] = high - low. TR[i] = max(high - low, |high - previous close|, |low - previous close|).
    First ATR (index n-1) = mean of the first `n` TR. After that:
    ATR[i] = (ATR[i-1] * (n - 1) + TR[i]) / n.
    """
    size = len(closes)
    out: list[float | None] = [None] * size
    if n <= 0 or size < n:
        return out
    tr = [highs[0] - lows[0]]
    for i in range(1, size):
        tr.append(max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1])))
    out[n - 1] = sum(tr[:n]) / n
    for i in range(n, size):
        out[i] = (out[i - 1] * (n - 1) + tr[i]) / n
    return out


def bollinger(
    closes: list[float], n: int = 20, width: float = 2.0
) -> tuple[list[float | None], list[float | None], list[float | None]]:
    """Bollinger bands. Return (upper, middle, lower).

    middle = SMA(n). upper/lower = middle +/- width * population standard deviation
    (divide by n, not n-1) of the last `n` closes.
    """
    middle = sma(closes, n)
    upper: list[float | None] = [None] * len(closes)
    lower: list[float | None] = [None] * len(closes)
    for i in range(n - 1, len(closes)):
        mean = middle[i]
        variance = sum((c - mean) ** 2 for c in closes[i - n + 1 : i + 1]) / n
        sd = math.sqrt(variance)
        upper[i], lower[i] = mean + width * sd, mean - width * sd
    return upper, middle, lower


def percent_b(close: float, upper: float | None, lower: float | None) -> float | None:
    """(close - lower) / (upper - lower). None when the bands are missing or flat."""
    if upper is None or lower is None or upper == lower:
        return None
    return (close - lower) / (upper - lower)


def volume_ratio(volumes: list[float | None], n: int = 20) -> tuple[float | None, float | None, float | None]:
    """Return (last volume, average of the `n` sessions BEFORE the last, last / average).

    None when there are fewer than n+1 volumes, a needed volume is missing, or the average is 0.
    """
    if len(volumes) < n + 1:
        return None, None, None
    last = volumes[-1]
    window = volumes[-n - 1 : -1]
    if last is None or any(v is None for v in window):
        return last, None, None
    avg = sum(window) / n
    return last, avg, (last / avg if avg > 0 else None)


def high_low_52w(dates: list[str], highs: list[float], lows: list[float], days: int = 365) -> dict:
    """Highest high and lowest low over the last `days` calendar days, up to the last date.

    The window holds dates after (last date - days). Return high, highDate, low, lowDate
    (all None when there are no bars). On a tie the latest date wins.
    """
    if not dates:
        return {"high": None, "highDate": None, "low": None, "lowDate": None}
    cutoff = (date.fromisoformat(dates[-1]) - timedelta(days=days)).isoformat()
    start = next((i for i, d in enumerate(dates) if d > cutoff), 0)
    hi = max(range(start, len(dates)), key=lambda i: (highs[i], i))
    lo = min(range(start, len(dates)), key=lambda i: (lows[i], -i))
    return {"high": highs[hi], "highDate": dates[hi], "low": lows[lo], "lowDate": dates[lo]}


def swings(highs: list[float], lows: list[float], window: int = 5) -> tuple[list[int], list[int]]:
    """Pivot indexes. Return (pivot highs, pivot lows).

    A pivot high is higher than the `window` highs on each side. A pivot low is lower than
    the `window` lows on each side. The first and last `window` bars cannot be pivots.
    """
    pivot_highs, pivot_lows = [], []
    for i in range(window, len(highs) - window):
        side_h = highs[i - window : i] + highs[i + 1 : i + window + 1]
        side_l = lows[i - window : i] + lows[i + 1 : i + window + 1]
        if highs[i] > max(side_h):
            pivot_highs.append(i)
        if lows[i] < min(side_l):
            pivot_lows.append(i)
    return pivot_highs, pivot_lows


def levels(
    dates: list[str],
    highs: list[float],
    lows: list[float],
    close: float,
    window: int = 5,
    lookback: int = 120,
    merge_pct: float = 1.0,
    count: int = 3,
) -> dict:
    """Support and resistance from the recent pivots.

    Pivot highs and pivot lows from the last `lookback` bars form one pool of prices.
    Sorted prices merge into one level while the next price is within `merge_pct` percent of
    the level's mean. A level has price (mean), date (latest pivot in it) and touches
    (pivot count). Support = the `count` levels below `close`, nearest first. Resistance =
    the `count` levels at or above `close`, nearest first.
    """
    start = max(0, len(highs) - lookback)
    pivot_highs, pivot_lows = swings(highs[start:], lows[start:], window)
    points = [(highs[start + i], dates[start + i]) for i in pivot_highs]
    points += [(lows[start + i], dates[start + i]) for i in pivot_lows]
    points.sort()
    groups: list[list[tuple[float, str]]] = []
    for point in points:
        if groups:
            mean = sum(p for p, _ in groups[-1]) / len(groups[-1])
            if point[0] <= mean * (1 + merge_pct / 100.0):
                groups[-1].append(point)
                continue
        groups.append([point])
    found = [
        {
            "price": sum(p for p, _ in g) / len(g),
            "date": max(d for _, d in g),
            "touches": len(g),
        }
        for g in groups
    ]
    support = sorted((lv for lv in found if lv["price"] < close), key=lambda lv: -lv["price"])
    resistance = sorted((lv for lv in found if lv["price"] >= close), key=lambda lv: lv["price"])
    return {"support": support[:count], "resistance": resistance[:count]}


def last_cross(dates: list[str], fast: list[float | None], slow: list[float | None]) -> dict:
    """The latest crossing of `fast` and `slow` (SMA 50 and SMA 200 in `technicals`).

    golden = fast moves from at-or-below slow to above slow. death = the reverse.
    The date is the first bar on the new side. Return {"type": None, "date": None} if none.
    """
    result = {"type": None, "date": None}
    prev = None
    for d, f, s in zip(dates, fast, slow):
        if f is None or s is None:
            continue
        side = 1 if f > s else -1
        if prev is not None and side != prev:
            result = {"type": "golden" if side == 1 else "death", "date": d}
        prev = side
    return result


def trend(close: float, sma50: float | None, sma200: float | None) -> dict:
    """Trend flags and label.

    aboveSma50 = close > SMA 50. aboveSma200 = close > SMA 200. sma50AboveSma200 = SMA 50 > SMA 200.
    Label rule:
      uptrend   = close > SMA 50 and SMA 50 > SMA 200
      downtrend = close < SMA 50 and SMA 50 < SMA 200
      mixed     = both averages exist and neither rule holds
      unknown   = SMA 50 or SMA 200 is missing (not enough bars)
    """
    above50 = None if sma50 is None else close > sma50
    above200 = None if sma200 is None else close > sma200
    cross = None if sma50 is None or sma200 is None else sma50 > sma200
    if sma50 is None or sma200 is None:
        label = "unknown"
    elif close > sma50 and sma50 > sma200:
        label = "uptrend"
    elif close < sma50 and sma50 < sma200:
        label = "downtrend"
    else:
        label = "mixed"
    return {"aboveSma50": above50, "aboveSma200": above200, "sma50AboveSma200": cross, "label": label}


def breakout(
    highs: list[float], closes: list[float], volumes: list[float | None], n: int = 20, min_ratio: float = 1.5
) -> dict:
    """Breakout on the last bar.

    flag = close > highest high of the `n` sessions BEFORE the last bar, and volume ratio
    > `min_ratio`. flag is None when there are fewer than n+1 bars or the ratio is missing.
    """
    if len(closes) < n + 1:
        return {"flag": None, "close": closes[-1] if closes else None, "high20": None, "volumeRatio": None}
    high_n = max(highs[-n - 1 : -1])
    _, _, ratio = volume_ratio(volumes, n)
    flag = None if ratio is None else (closes[-1] > high_n and ratio > min_ratio)
    return {"flag": flag, "close": closes[-1], "high20": high_n, "volumeRatio": ratio}
