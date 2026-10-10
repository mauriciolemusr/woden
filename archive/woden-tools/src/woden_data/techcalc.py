"""Build the fixed `technicals` shape from loaded bars. Pure given a `bardata.Loaded`.

All values are computed on full precision. Only the output is rounded: prices to 4
decimals, ratios and percents to 2.
"""

from datetime import date, timedelta

from . import indicators as ind
from .bardata import Loaded
from .errors import UsageError

BASIS = "last finished session"

# bars needed for each value (used in the warning text)
NEED = {
    "sma20": 20,
    "sma50": 50,
    "sma200": 200,
    "ema9": 9,
    "ema21": 21,
    "rsi14": 15,
    "macd": 34,
    "atr14": 14,
    "bollinger": 20,
    "volume ratio": 21,
    "breakout": 21,
}


def _r4(value):
    return None if value is None else round(value, 4)


def _r2(value):
    return None if value is None else round(value, 2)


def _last(series):
    return series[-1] if series else None


def compute(loaded: Loaded) -> tuple[dict, list[str]]:
    """Return (data, warnings). `data` has the same keys for every symbol."""
    warnings = list(loaded.warnings)
    rows = loaded.rows[:-1] if loaded.partial else loaded.rows
    if not rows:
        raise UsageError(f"no finished session bar for {loaded.symbol} yet")
    if loaded.partial:
        warnings.append(
            f"values use the last finished session ({rows[-1]['date']}); the open session is left out"
        )
    n = len(rows)
    dates = [r["date"] for r in rows]
    closes = [r["close"] for r in rows]
    highs = [r["high"] for r in rows]
    lows = [r["low"] for r in rows]
    volumes = [r["volume"] for r in rows]
    close = closes[-1]

    sma20, sma50, sma200 = (ind.sma(closes, k) for k in (20, 50, 200))
    ema9, ema21 = ind.ema(closes, 9), ind.ema(closes, 21)
    rsi14 = _last(ind.rsi(closes, 14))
    macd_line, macd_signal, macd_hist = (_last(s) for s in ind.macd(closes, 12, 26, 9))
    atr14 = _last(ind.atr(highs, lows, closes, 14))
    upper, middle, lower = (_last(s) for s in ind.bollinger(closes, 20, 2))
    vol_last, vol_avg, vol_ratio = ind.volume_ratio(volumes, 20)
    hl = ind.high_low_52w(dates, highs, lows)
    levels = ind.levels(dates, highs, lows, close)
    cross = ind.last_cross(dates, sma50, sma200)
    trend = ind.trend(close, _last(sma50), _last(sma200))
    brk = ind.breakout(highs, closes, volumes)

    checks = {
        "sma20": _last(sma20),
        "sma50": _last(sma50),
        "sma200": _last(sma200),
        "ema9": _last(ema9),
        "ema21": _last(ema21),
        "rsi14": rsi14,
        "macd": macd_hist,
        "atr14": atr14,
        "bollinger": middle,
        "volume ratio": vol_ratio,
        "breakout": brk["flag"],
    }
    for name, value in checks.items():
        if value is None:
            warnings.append(f"{name} is null: it needs {NEED[name]} bars with full data, have {n}")

    first = date_floor(dates[-1])
    if dates[0] > first:
        warnings.append(
            f"52-week range uses only {n} bars: history starts {dates[0]}, after {first}"
        )
    meta = loaded.meta
    if meta.get("regularMarketPrice") is None:
        warnings.append("lastPrice is null: the source gave no regularMarketPrice")

    data = {
        "symbol": loaded.symbol,
        "source": loaded.source,
        "asOf": dates[-1],
        "basis": BASIS,
        "basisDate": dates[-1],
        "close": _r4(close),
        "lastPrice": {
            "value": _r4(meta.get("regularMarketPrice")),
            "time": meta.get("regularMarketTime"),
        },
        "sma": {"20": _r4(_last(sma20)), "50": _r4(_last(sma50)), "200": _r4(_last(sma200))},
        "ema": {"9": _r4(_last(ema9)), "21": _r4(_last(ema21))},
        "rsi14": _r2(rsi14),
        "macd": {"line": _r4(macd_line), "signal": _r4(macd_signal), "histogram": _r4(macd_hist)},
        "atr14": _r4(atr14),
        "atrPct": _r2(None if atr14 is None else atr14 / close * 100),
        "bollinger": {
            "upper": _r4(upper),
            "middle": _r4(middle),
            "lower": _r4(lower),
            "percentB": _r2(ind.percent_b(close, upper, lower)),
        },
        "volume": {"last": None if vol_last is None else int(vol_last), "avg20": _r2(vol_avg), "ratio": _r2(vol_ratio)},
        "range52w": {
            "high": _r4(hl["high"]),
            "highDate": hl["highDate"],
            "low": _r4(hl["low"]),
            "lowDate": hl["lowDate"],
            "pctFromHigh": _r2((close / hl["high"] - 1) * 100),
            "pctFromLow": _r2((close / hl["low"] - 1) * 100 if hl["low"] else None),
        },
        "levels": {
            side: [{"price": _r4(lv["price"]), "date": lv["date"], "touches": lv["touches"]} for lv in levels[side]]
            for side in ("support", "resistance")
        },
        "trend": {
            "aboveSma50": trend["aboveSma50"],
            "aboveSma200": trend["aboveSma200"],
            "sma50AboveSma200": trend["sma50AboveSma200"],
            "lastCross": cross,
            "label": trend["label"],
        },
        "breakout": {
            "flag": brk["flag"],
            "close": _r4(brk["close"]),
            "high20": _r4(brk["high20"]),
            "volumeRatio": _r2(brk["volumeRatio"]),
        },
        "bars": {"count": n, "firstDate": dates[0], "lastDate": dates[-1]},
        "cache": loaded.cache.to_dict(),
    }
    return data, warnings


def date_floor(last_date: str) -> str:
    """The first date a full 52-week window needs: 365 days before the last date."""
    return (date.fromisoformat(last_date) - timedelta(days=365)).isoformat()
