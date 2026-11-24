"""Pure math for the market read. No network, no file, no clock. Every function takes plain data.

The read itself (direction and why) is Woden's. Code supplies the numbers: the today line, the sector rank,
the direction inputs, and the hit rule used to score a called direction against SPY.
"""

from datetime import date, datetime

INDEXES = ("SPY", "QQQ", "IWM", "DIA", "RSP", "SMH")
SECTORS = {
    "XLK": "Technology", "XLF": "Financials", "XLE": "Energy", "XLV": "Health Care", "XLY": "Consumer Discretionary",
    "XLP": "Consumer Staples", "XLI": "Industrials", "XLB": "Materials", "XLU": "Utilities", "XLRE": "Real Estate",
    "XLC": "Communication",
}
DRIVERS = {"CL=F": "Oil (WTI)", "GC=F": "Gold", "ES=F": "S&P 500 futures", "NQ=F": "Nasdaq 100 futures", "DX-Y.NYB": "Dollar index"}
OFFENSIVE = ("XLK", "XLY", "XLC")
DEFENSIVE = ("XLU", "XLP", "XLV")

DIRECTIONS = ("up", "down", "sideways")
# SPY move (percent) that counts as "sideways" at each horizon in sessions. A called direction is a hit when
# up and the move is above +band, down and below -band, sideways and inside +-band.
BANDS = {1: 0.3, 5: 0.75, 10: 1.0}
HORIZON_FIELD = {1: "direction_today", 5: "direction", 10: "direction"}  # which called direction each horizon scores

LEAN_AT = 3  # mechanical lean: sum of signal leans at or above this = up, at or below minus this = down
FLAT_PCT = 0.05  # |today| below this prints FLAT in the today line

WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
WEEKDAYS_SHORT = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def num(value) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def pct_change(new, old) -> float | None:
    new, old = num(new), num(old)
    if new is None or not old:
        return None
    return round((new / old - 1) * 100, 2)


def ret(closes: list[float], sessions: int) -> float | None:
    """Percent return of the last close over the last `sessions` sessions."""
    if len(closes) <= sessions:
        return None
    return pct_change(closes[-1], closes[-1 - sessions])


def sma(closes: list[float], length: int) -> float | None:
    if len(closes) < length:
        return None
    return round(sum(closes[-length:]) / length, 4)


def _md(day: date) -> str:
    return f"{day.month}/{day.day}"


def today_line(price, previous_close, session_day: date, prior_day: date, today: date) -> dict:
    """The code line Woden copies: `SPY UP 4.7% vs Friday 11/20 close`.

    `session_day` = the session of `price`. `prior_day` = the session of `previous_close`. `today` = the clock date.
    When the session is not today the line says which session it is (market closed, or before the open).
    """
    pct = pct_change(price, previous_close)
    if pct is None:
        return {"line": "MISSING", "pct": None}
    word = "FLAT" if abs(pct) < FLAT_PCT else ("UP" if pct > 0 else "DOWN")
    line = f"SPY {word} {abs(pct):.1f}% vs {WEEKDAYS[prior_day.weekday()]} {_md(prior_day)} close"
    if session_day != today:
        line += f" (last session {WEEKDAYS_SHORT[session_day.weekday()]} {_md(session_day)}; market closed)"
    return {"line": line, "pct": pct, "word": word, "sessionDate": session_day.isoformat(), "priorCloseDate": prior_day.isoformat()}


def sector_rank(today_pct: dict, closes: dict, spy_closes: list[float]) -> dict:
    """Rank the sector funds by % today. Add 5 and 20 session return and the gap to SPY in percentage points."""
    rows = []
    spy5, spy20 = ret(spy_closes, 5), ret(spy_closes, 20)
    for sym, name in SECTORS.items():
        c = closes.get(sym) or []
        r5, r20 = ret(c, 5), ret(c, 20)
        rows.append({
            "symbol": sym, "name": name, "pctToday": today_pct.get(sym), "ret5": r5, "ret20": r20,
            "vsSpy5": None if r5 is None or spy5 is None else round(r5 - spy5, 2),
            "vsSpy20": None if r20 is None or spy20 is None else round(r20 - spy20, 2),
        })
    have = sorted((r for r in rows if r["pctToday"] is not None), key=lambda r: r["pctToday"], reverse=True)
    for i, r in enumerate(have, 1):
        r["rank"] = i
    lost = [dict(r, rank=None) for r in rows if r["pctToday"] is None]
    return {
        "rows": have + lost,
        "leaders": [r["symbol"] for r in have[:3]], "laggards": [r["symbol"] for r in have[::-1][:3]],
        "missing": [r["symbol"] for r in lost],
    }


def _avg(values: list) -> float | None:
    got = [v for v in values if v is not None]
    return round(sum(got) / len(got), 2) if got else None


def _signal(name: str, value, lean: int | None, rule: str) -> dict:
    return {"name": name, "value": "MISSING" if value is None else value, "lean": 0 if lean is None else lean, "checked": lean is not None, "rule": rule}


def _band(value, up_above: float, down_below: float) -> int | None:
    return None if value is None else (1 if value > up_above else -1 if value < down_below else 0)


def direction_inputs(
    *, spy_closes: list[float], today_pct: float | None, rsp_closes: list[float], breadth: dict | None,
    vix: float | None, vix3m: float | None, sectors: dict,
) -> dict:
    """Nine mechanical signals, each lean +1, 0 or -1. The sum is a mechanical lean, NOT the read: Woden judges."""
    sig = []
    last = spy_closes[-1] if spy_closes else None
    for length in (20, 50):
        m = sma(spy_closes, length)
        lean = None if m is None or last is None else (1 if last > m else -1)
        value = None if m is None or last is None else {"close": round(last, 2), f"sma{length}": m}
        sig.append(_signal(f"spy_vs_sma{length}", value, lean, f"SPY close above SMA{length} = +1, below = -1"))
    r5 = ret(spy_closes, 5)
    sig.append(_signal("spy_5d", r5, _band(r5, 1.0, -1.0), "SPY 5-session return above +1% = +1, below -1% = -1"))
    sig.append(_signal("spy_today", today_pct, _band(today_pct, 0.5, -0.5), "SPY today above +0.5% = +1, below -0.5% = -1"))
    adv = num(breadth.get("advancing")) if isinstance(breadth, dict) else None
    dec = num(breadth.get("declining")) if isinstance(breadth, dict) else None
    share = None if adv is None or dec is None or adv + dec == 0 else round(adv / (adv + dec) * 100, 1)
    sig.append(_signal("breadth_adv_share", share, _band(share, 60, 40), "advancing share of advancing + declining (Finviz all issues) above 60% = +1, below 40% = -1"))
    above = num(breadth.get("aboveSma50Pct")) if isinstance(breadth, dict) else None
    sig.append(_signal("breadth_above_sma50", above, _band(above, 60, 40), "share of issues above SMA50 above 60% = +1, below 40% = -1"))
    rsp5 = ret(rsp_closes, 5)
    ew = None if rsp5 is None or r5 is None else round(rsp5 - r5, 2)
    sig.append(_signal("equal_weight_vs_spy_5d", ew, _band(ew, 0.3, -0.5), "RSP minus SPY 5-session return above +0.3 pts = +1, below -0.5 pts = -1"))
    ratio = None if not vix or not vix3m else round(vix / vix3m, 2)
    sig.append(_signal("vix_term", ratio, None if ratio is None else (1 if ratio < 0.9 else -1 if ratio > 1.0 else 0), "VIX / VIX3M below 0.90 = +1, above 1.00 (backwardation) = -1"))
    by = {r["symbol"]: r.get("vsSpy5") for r in sectors.get("rows") or []}
    off, dfn = _avg([by.get(s) for s in OFFENSIVE]), _avg([by.get(s) for s in DEFENSIVE])
    gap = None if off is None or dfn is None else round(off - dfn, 2)
    sig.append(_signal("offense_vs_defense_5d", gap, _band(gap, 0.5, -0.5), "avg 5-session gap to SPY of XLK/XLY/XLC minus XLU/XLP/XLV above +0.5 pts = +1, below -0.5 = -1"))
    score = sum(s["lean"] for s in sig)
    lean = "up" if score >= LEAN_AT else "down" if score <= -LEAN_AT else "sideways"
    return {
        "signals": sig, "score": score, "checked": sum(1 for s in sig if s["checked"]), "of": len(sig), "lean": lean,
        "note": "mechanical lean from the signals above; it is NOT the read. Woden writes the direction.",
    }


def hit(direction: str, move_pct: float | None, sessions: int) -> bool | None:
    """Did the called direction match the SPY move? None when the move is not known yet."""
    if move_pct is None:
        return None
    band = BANDS[sessions]
    if direction == "up":
        return move_pct > band
    if direction == "down":
        return move_pct < -band
    return abs(move_pct) <= band


def session_index(dates: list[str], base_date: str, sessions: int) -> int | None:
    """Index of the bar `sessions` sessions after `base_date` in the sorted `dates` (the bars' own calendar). None if absent."""
    try:
        idx = dates.index(base_date) + sessions
    except ValueError:
        return None
    return idx if idx < len(dates) else None


def bar_final(day: str, now: datetime, session_end) -> bool:
    """True when the session of `day` has ended at `now`, so its bar is final."""
    return now >= session_end(date.fromisoformat(day))
