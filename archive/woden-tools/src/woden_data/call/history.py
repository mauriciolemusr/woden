"""The 2-year line (design 2.8) and realized volatility. Pure functions on daily bar rows. The line informs; it never blocks.

Until L8 gives a record per setup, the line is the name's own record: the cases of the stored 2-year daily bars where the
close sat in the same location band (stretch from SMA20 within +-1.5 ATR) and on the same side of SMA50 as the trade.
Windows overlap, so the cases are not independent: the line says so.
"""

import datetime as dt
import math

from .. import indicators as ind
from ..pctfmt import pct_text

BAND_ATR = 1.5
WINDOW_DAYS = 730  # the cases start within the last 2 years; the bars before them only warm up the averages
MIN_WARMUP = 50  # bars before the first case (the 50-day average)
SESSIONS_PER_WEEK = 5 / 7  # calendar days to sessions


def sessions_of(horizon_days: int) -> int:
    return max(1, round(horizon_days * SESSIONS_PER_WEEK))


def realized_vol(closes: list[float], n: int = 20) -> float | None:
    """Annualized stdev of the last `n` daily log returns. None when there are not enough closes."""
    if len(closes) < n + 1:
        return None
    rets = [math.log(closes[i] / closes[i - 1]) for i in range(len(closes) - n, len(closes)) if closes[i - 1] > 0 and closes[i] > 0]
    if len(rets) < 2:
        return None
    mean = sum(rets) / len(rets)
    var = sum((r - mean) ** 2 for r in rets) / (len(rets) - 1)
    return math.sqrt(var) * math.sqrt(252)


def two_year_line(rows: list[dict], up: bool, horizon_days: int) -> dict:
    """-> {cases, madeMoneyPct, avgPct, sessions, text} or {text: "not checked: ..."}.

    A case starts on a day of the last 2 years (730 calendar days before the last bar) and needs `h` sessions after it. The
    bars before the window give the 50-day average and the ATR their lookback, so a call needs about 2 years + 50 bars + h.
    """
    h = sessions_of(horizon_days)
    if len(rows) < MIN_WARMUP + 30 + h:
        return {"text": f"not checked: 2-year line (only {len(rows)} daily bars; {MIN_WARMUP + 30 + h} needed for a horizon of {horizon_days} days)"}
    first_case = (dt.date.fromisoformat(rows[-1]["date"]) - dt.timedelta(days=WINDOW_DAYS)).isoformat()
    closes = [r["close"] for r in rows]
    s20, s50 = ind.sma(closes, 20), ind.sma(closes, 50)
    atr = ind.atr([r["high"] for r in rows], [r["low"] for r in rows], closes, 14)
    wins, rets = 0, []
    for i in range(len(rows) - h):
        if rows[i]["date"] < first_case:
            continue
        if None in (s20[i], s50[i], atr[i]) or not atr[i]:
            continue
        if abs((closes[i] - s20[i]) / atr[i]) > BAND_ATR:
            continue
        if (closes[i] > s50[i]) != up:
            continue
        ret = (closes[i + h] / closes[i] - 1) * 100 * (1 if up else -1)  # money made in the trade direction
        rets.append(ret)
        wins += ret > 0
    if not rets:
        return {"text": "not checked: 2-year line (no case in the same location and trend)"}
    n = len(rets)
    line = {"cases": n, "madeMoneyPct": round(wins / n * 100), "avgPct": round(sum(rets) / n, 1), "sessions": h,
            "span": f"{rows[0]['date']} to {rows[-1]['date']}"}
    line["text"] = (
        f"this name, last 2 years, same location and trend: {n} cases, {line['madeMoneyPct']}% made money, "
        f"average {pct_text(line['avgPct'])} in {h} sessions (windows overlap; not a setup record)"
    )
    return line
