"""The 14 setup rules of design 2.5. One function per rule: (Series, index, Market, Extras) -> flag dict or None.

"Armed" = the daily rule is true at the close of bar `i`. The intraday trigger is the entry signal.
All numbers are starting values (design 2.0). A value the code could not check is named in `notChecked`;
the rule still runs (bucket criteria rank and describe, they reject nothing).

Choices where the design text leaves room (kept in docs/v2/L8.md):
- A1 "20-day low at or below the prior 40-day low": min(low, last 20 sessions) <= min(low, the 40 sessions before today).
- G2 "low within 0.25 ATR of SMA20 or SMA50": the low of one of the last 3 sessions is at or below that SMA + 0.25 ATR.
- A4 reads the run (stretch, RSI, gap) over the last 5 sessions; the break (first close below the prior-day low) is today.
- Entry level of a flag = the level the next session must cross (today's low for puts, today's high for calls).
"""

from dataclasses import dataclass, field

from .market import DRIVER_OF, Market
from .series import Series
from ..pctfmt import pct_text


@dataclass
class Extras:
    """Inputs that are not in the bars. Missing = the rule says `notChecked`."""

    sector_fund: str | None = None
    earn_sessions: int | None = None  # sessions to the next report
    iv_rv: float | None = None  # option IV / 20-day realized move (A6)
    reaction_day1: str | None = None  # date of the first session that reacted to a report (A5)
    past_moves: list[float] = field(default_factory=list)  # abs moves of the last reports, as fractions (A5)
    news_dir: str | None = None  # "up" or "down" when a material news tag exists (A8)
    dividend: dict | None = None  # {"yieldPctile5y": f, "covered": bool, "yearsNoCut": int} (S2)


def _down_target(c, atr, level):
    """Target of a put: `level` when it is at least 0.5 ATR below the close, else 2 ATR below the level."""
    return level if c - level >= 0.5 * atr else level - 2 * atr


def _up_target(c, atr, level, fallback_atr=2.0):
    return level if level - c >= 0.5 * atr else c + fallback_atr * atr


def _flag(*, cut, target, target2=None, trigger, entry, not_checked=None, facts=None, target_rule=None):
    return {
        "cut": round(cut, 4),
        "target": None if target is None else round(target, 4),
        "target2": None if target2 is None else round(target2, 4),
        "targetRule": target_rule,
        "trigger": trigger,
        "entry": entry,
        "notChecked": not_checked or [],
        "facts": {k: (round(v, 4) if isinstance(v, float) else v) for k, v in (facts or {}).items()},
    }


def _pct(S: Series, i: int, m: Market):
    return m.rs_pct(S.dates[i], m.rs_of(S.symbol, i))


# ---- aggressive: puts ------------------------------------------------------


def a1(S, i, m, x):
    if i < 210 or not S.ready(i) or S.sma50[i - 10] is None:
        return None
    c, s20, s50, s200, atr = S.c[i], S.sma20[i], S.sma50[i], S.sma200[i], S.atr[i]
    if not (c < s20 < s50 < s200) or not s50 < S.sma50[i - 10]:
        return None
    low20, prior40 = min(S.l[i - 19 : i + 1]), min(S.l[i - 40 : i])
    if low20 > prior40 or not 26 <= S.rsi[i] <= 45 or not -1.5 <= S.stretch[i] <= 0:
        return None
    pct = _pct(S, i, m)
    if pct is None or pct > 0.20:
        return None
    nc = []
    below = m.fund_below_sma50(x.sector_fund, S.dates[i])
    if below is None:
        nc.append("sector fund below SMA50")
    elif not below:
        return None
    return _flag(
        cut=s20 + 0.5 * atr, target=_down_target(c, atr, low20), target2=low20 - 2 * atr,
        trigger="price below the prior-day low, pace 1.2 or more", entry={"type": "below", "level": S.l[i]},
        not_checked=nc, facts={"rsi14": S.rsi[i], "stretch": S.stretch[i], "rs63Pct": pct, "low20": low20},
    )


def a2(S, i, m, x):
    if i < 210 or not S.ready(i) or S.sma50[i - 10] is None:
        return None
    c, s20, s50, s200, atr = S.c[i], S.sma20[i], S.sma50[i], S.sma200[i], S.atr[i]
    if not (c < s50 < s200) or not s50 < S.sma50[i - 10]:
        return None
    rally = max(S.h[i - 2 : i + 1])
    if rally < min(s20, s50) - 0.25 * atr or not 42 <= S.rsi[i] <= 60 or not c < S.c[i - 1]:
        return None
    vr = S.vol_ratio(i)
    if vr is None or vr < 1.0:
        return None
    low20 = min(S.l[i - 19 : i + 1])
    return _flag(
        cut=rally + 0.25 * atr, target=_down_target(c, atr, low20), target2=low20 - 2 * atr,
        trigger="price below the prior-day low, pace 1.2 or more", entry={"type": "below", "level": S.l[i]},
        facts={"rsi14": S.rsi[i], "rallyHigh": rally, "volRatio": vr, "low20": low20},
    )


def a3(S, i, m, x):
    if i < 70 or not S.ready(i):
        return None
    c, atr = S.c[i], S.atr[i]
    for j in range(i - 1, max(i - 11, 56), -1):  # never the break day itself
        level = min(S.l[j - 55 : j])
        vr = S.vol_ratio(j) if S.vavg20[j] else None
        if S.c[j] <= level and vr is not None and vr >= 1.5:
            if level - 0.5 * atr <= c <= level:
                break_low = min(S.l[j : i + 1])
                return _flag(
                    cut=level + 0.5 * atr, target=_down_target(c, atr, break_low), target2=break_low - 2 * atr,
                    trigger="price within 0.25 ATR of the broken level, then 0.5 ATR down from the day high",
                    entry={"type": "retest", "level": level, "withinAtr": 0.25},
                    facts={"brokenLevel": level, "breakDate": S.dates[j], "breakVolRatio": vr, "breakLow": break_low},
                )
            return None  # the latest break fails the location test
    return None


def a4(S, i, m, x):
    if i < 70 or not S.ready(i):
        return None
    c, atr = S.c[i], S.atr[i]
    if not (c < S.l[i - 1] and S.c[i - 1] >= S.l[i - 2]):  # first close below the prior-day low
        return None
    run = range(i - 5, i)
    big = any((S.stretch[k] or -9) >= 3.5 or (S.atr[k] and (S.c[k] - S.c[k - 10]) / S.atr[k] >= 3) for k in run)
    hot = any((S.rsi[k] or 0) >= 78 for k in range(i - 5, i + 1))
    gap = any(S.atr[k] and S.o[k] - S.c[k - 1] >= S.atr[k] for k in range(i - 4, i + 1))
    if not (big and hot and gap):
        return None
    s20 = S.sma20[i]
    run_high = max(S.h[i - 9 : i + 1])
    return _flag(
        cut=run_high, target=s20 if s20 < c - 0.25 * atr else c - 2 * atr, target2=c - 2 * atr,
        trigger="price below the prior-day low, pace 1.5 or more; enter after the close confirms",
        entry={"type": "below", "level": S.l[i]},
        facts={
            "peakStretch": max((S.stretch[k] or -9) for k in run),
            "peakRsi": max((S.rsi[k] or 0) for k in range(i - 5, i + 1)),
            "runHigh": run_high,
        },
    )


def a5(S, i, m, x):
    """Earnings reaction drift. Armed when the last bar is day 2 after the first reaction session."""
    if not x.reaction_day1 or not S.ready(i):
        return None
    j = S.index.get(x.reaction_day1)
    if j is None or j != i - 1 or j < 1:
        return None
    prev, c1, c2 = S.c[j - 1], S.c[j], S.c[i]
    move = c1 / prev - 1
    if abs(move) < 0.05 or c1 == prev:
        return None
    nc = []
    if x.past_moves:
        if abs(move) < 1.5 * (sum(x.past_moves) / len(x.past_moves)):
            return None
    else:
        nc.append("1.5x the average move of the last 8 reports")
    if (c2 - prev) / (c1 - prev) < 0.5:
        return None
    up = move > 0
    out = _flag(
        cut=prev, target=c2 + 0.5 * (c1 - prev),
        trigger="day 2: the gap still holds half or more at the 09:05 and 14:20 checks",
        entry={"type": "above" if up else "below", "level": S.h[i] if up else S.l[i]},
        not_checked=nc, facts={"day1Move": move, "day1": x.reaction_day1, "heldShare": (c2 - prev) / (c1 - prev)},
    )
    out["side"] = "call" if up else "put"
    return out


# ---- aggressive: calls -----------------------------------------------------


def a6(S, i, m, x):
    if x.earn_sessions is None or not 5 <= x.earn_sessions <= 12 or i < 70 or not S.ready(i):
        return None
    c, s20, s50, atr = S.c[i], S.sma20[i], S.sma50[i], S.atr[i]
    rs = m.rs_of(S.symbol, i)
    if not (c > s20 > s50) or rs is None or rs <= 0:
        return None
    nc = []
    if x.iv_rv is None:
        nc.append("option IV / 20-day realized move")
    elif x.iv_rv > 1.3:
        return None
    prior_high = max(S.h[i - 19 : i + 1])
    return _flag(
        cut=s20, target=_up_target(c, atr, prior_high, 1.5), target2=c + 1.5 * atr,
        trigger="price above the prior-day high, pace 1.0 or more; the call says sell before the report or hold through",
        entry={"type": "above", "level": S.h[i]}, not_checked=nc,
        facts={"sessionsToReport": x.earn_sessions, "rs63": rs, "ivRv": x.iv_rv},
    )


def a7(S, i, m, x):
    d = S.dates[i]
    if i < 210 or not S.ready(i) or not m.washout(d) or not m.spy_above_prior_high(d):
        return None
    pct = _pct(S, i, m)
    c, atr = S.c[i], S.atr[i]
    if pct is None or pct < 0.80 or c <= S.sma200[i]:
        return None
    s20, s50 = S.sma20[i], S.sma50[i]
    tgt = next((t for t in (s20, s50) if t - c >= 0.25 * atr), c + 1.5 * atr)
    return _flag(
        cut=min(S.l[i - 9 : i + 1]), target=tgt, target2=s50 if s50 > tgt else None,
        trigger="SPY above its prior-day high after 13:30 with 70% or more of names up",
        entry={"type": "above", "level": S.h[i]},
        not_checked=["VIX9D above VIX (no stored history)"], facts={"rs63Pct": pct, "breadth": m.breadth(d)},
    )


def a8(S, i, m, x):
    if x.news_dir not in ("up", "down") or i < 70 or not S.ready(i):
        return None
    c, atr = S.c[i], S.atr[i]
    move = c / S.c[i - 1] - 1
    sign = 1 if x.news_dir == "up" else -1
    vr = S.vol_ratio(i)
    if move * sign < 1.5 * atr / c or vr is None or vr < 2.0:
        return None
    if sign > 0:
        tgt, level, kind = _up_target(c, atr, max(S.h[i - 19 : i + 1])), S.h[i], "above"
    else:
        tgt, level, kind = _down_target(c, atr, min(S.l[i - 19 : i + 1])), S.l[i], "below"
    out = _flag(
        cut=S.c[i - 1], target=tgt, trigger="the move holds half or more after 30 minutes (2 sweeps)",
        entry={"type": kind, "level": level}, facts={"move": move, "volRatio": vr, "news": x.news_dir},
    )
    out["side"] = "call" if sign > 0 else "put"
    return out


# ---- growth ----------------------------------------------------------------


def g1(S, i, m, x):
    d = S.dates[i]
    if i < 210 or not S.ready(i):
        return None
    pct = _pct(S, i, m)
    c, s50, atr = S.c[i], S.sma50[i], S.atr[i]
    if pct is None or pct < 0.90 or c <= s50:
        return None
    hi52 = max(S.h[max(0, i - 251) : i + 1])
    spy_up = m.spy_above_sma50(d)
    band = 0.05 if spy_up else 0.10
    if c < hi52 * (1 - band):
        return None
    med, rv = m.med_rv(d), S.rv20[i]
    if med is None or rv is None or rv > med:
        return None
    return _flag(
        cut=s50 - 0.5 * atr, target=_up_target(c, atr, hi52), target_rule="52-week high; then hold while above SMA50",
        trigger="new 20-day high with pace 1.5 or more, or a touch of SMA20 that holds",
        entry={"type": "above", "level": S.h[i]},
        not_checked=[] if spy_up is not None else ["SPY above SMA50"],
        facts={"rs63Pct": pct, "high52w": hi52, "band": band, "rv20": rv},
    )


def g2(S, i, m, x):
    if i < 210 or not S.ready(i) or S.sma200[i - 20] is None:
        return None
    c, s50, s200, atr = S.c[i], S.sma50[i], S.sma200[i], S.atr[i]
    if not (c > s50 > s200) or not s200 > S.sma200[i - 20] or not 40 <= S.rsi[i] <= 55:
        return None
    touch = any(
        S.atr[k] and S.sma20[k] is not None and S.sma50[k] is not None
        and (S.l[k] <= S.sma20[k] + 0.25 * S.atr[k] or S.l[k] <= S.sma50[k] + 0.25 * S.atr[k])
        for k in range(i - 2, i + 1)
    )
    rs = m.rs_of(S.symbol, i)
    vr = S.vol_ratio(i)
    if not touch or rs is None or rs <= 0 or not c > S.c[i - 1] or vr is None or vr < 1.0:
        return None
    low3 = min(S.l[i - 2 : i + 1])
    prior_high = max(S.h[i - 19 : i + 1])
    return _flag(
        cut=low3 - 0.25 * atr, target=_up_target(c, atr, prior_high), target2=c + 2 * atr,
        trigger="price above the prior-day high, pace 1.0 or more", entry={"type": "above", "level": S.h[i]},
        facts={"rsi14": S.rsi[i], "rs63": rs, "volRatio": vr, "pullbackLow": low3},
    )


def g3(S, i, m, x):
    if i < 70 or not S.ready(i) or S.vavg50[i] is None:
        return None
    c, atr = S.c[i], S.atr[i]
    level = max(S.h[i - 55 : i])
    if c < level or S.v[i] / S.vavg50[i] < 2.0:
        return None
    seg_hi, seg_lo = max(S.h[i - 40 : i]), min(S.l[i - 40 : i])
    depth = (seg_hi - seg_lo) / seg_hi
    rng = S.h[i] - S.l[i]
    if depth > 0.25 or rng <= 0 or (c - S.l[i]) / rng < 0.75:
        return None
    return _flag(
        cut=level - 0.5 * atr, target=level + (seg_hi - seg_lo), target_rule="breakout level + depth of the base",
        trigger="price above the 55-day high by 0.1 ATR with pace 1.5 or more; confirmed at 14:45 with pace 2.0 or more",
        entry={"type": "above", "level": S.h[i]},
        facts={"breakout": level, "baseDepth": depth, "volVs50": S.v[i] / S.vavg50[i]},
    )


# ---- safe ------------------------------------------------------------------


def s1(S, i, m, x):
    if i < 210 or not S.ready(i):
        return None
    c, atr = S.c[i], S.atr[i]
    if not (c > max(S.h[i - 10 : i]) and S.c[i - 1] <= max(S.h[i - 11 : i - 1])):  # first close above the 10-day high
        return None
    deep = any(
        (S.rsi[k] is not None and S.rsi[k] <= 30)
        or (S.sma200[k] is not None and S.atr[k] and S.c[k] <= S.sma200[k] - 2 * S.atr[k])
        for k in range(i - 19, i + 1)
    )
    if not deep:
        return None
    return _flag(
        cut=min(S.l[i - 19 : i + 1]), target=_up_target(c, atr, S.sma200[i]), target_rule="SMA200; then hold",
        trigger="first close above the 10-day high; intraday: price above the 10-day high, pace 1.0 or more",
        entry={"type": "above", "level": max(S.h[i - 10 : i])},
        not_checked=[
            "free cash flow positive 4 quarters", "net debt / EBITDA below 2", "dividend at 70% of free cash flow or less",
        ],
        facts={"rsi14": S.rsi[i], "sma200": S.sma200[i]},
    )


def s2(S, i, m, x):
    """Quality at value. Needs dividend inputs (no stored source yet): without them the rule gives no flag."""
    div = x.dividend
    if not div or i < 252 or not S.ready(i):
        return None
    c = S.c[i]
    if div.get("yieldPctile5y", 0) < 2 / 3 or not div.get("covered") or div.get("yearsNoCut", 0) < 5:
        return None
    if c < 0.7 * S.c[i - 252]:
        return None
    return _flag(
        cut=c * 0.88, target=None, target_rule="hold for years; buy in 2 or 3 tranches",
        trigger="no intraday trigger; tranches at SMA200 and the prior support",
        entry={"type": "tranches", "levels": [round(S.sma200[i], 4)]},
        facts={"yieldPctile5y": div.get("yieldPctile5y"), "yearsNoCut": div.get("yearsNoCut")},
    )


def s3(S, i, m, x):
    d = S.dates[i]
    if i < 210 or not S.ready(i) or x.sector_fund not in DRIVER_OF:
        return None
    drv = m.driver(x.sector_fund, d)
    if drv is None or not drv["aboveRisingSma50"] or drv["gain20"] <= 0:
        return None
    c = S.c[i]
    above200 = c > S.sma200[i]
    turn = (not above200) and c > max(S.h[i - 10 : i]) and any((S.rsi[k] or 99) <= 35 for k in range(i - 19, i + 1))
    fund = m.fund_ret20(x.sector_fund, d)
    if not (above200 or turn) or fund is None or c / S.c[i - 20] - 1 < fund:
        return None
    return _flag(
        cut=min(S.l[i - 19 : i + 1]), target=None,
        target_rule="hold; staged. Also cut when the driver closes below its SMA50",
        trigger="driver up 2% or more on the day and the name above the prior-day high",
        entry={"type": "above", "level": S.h[i]},
        facts={"driver": drv["fund"], "driverGain20": drv["gain20"], "driverAsOf": drv["asOf"]},
    )


# id, name, side, bucket, horizon (sessions), history (the rule can run on stored bars), function
RULES = [
    {"id": "A1", "name": "Downtrend continuation", "side": "put", "bucket": "aggressive", "horizon": 10, "history": True, "fn": a1},
    {"id": "A2", "name": "Failed rally", "side": "put", "bucket": "aggressive", "horizon": 10, "history": True, "fn": a2},
    {"id": "A3", "name": "Break and retest", "side": "put", "bucket": "aggressive", "horizon": 10, "history": True, "fn": a3},
    {"id": "A4", "name": "Blow-off top", "side": "put", "bucket": "aggressive", "horizon": 10, "history": True, "fn": a4},
    {"id": "A5", "name": "Earnings reaction drift", "side": "put/call", "bucket": "aggressive", "horizon": 10, "history": False, "fn": a5},
    {"id": "A6", "name": "Run-up into a report", "side": "call", "bucket": "aggressive", "horizon": 10, "history": False, "fn": a6},
    {"id": "A7", "name": "Washed-out bounce", "side": "call", "bucket": "aggressive", "horizon": 10, "history": True, "fn": a7},
    {"id": "A8", "name": "News reaction", "side": "put/call", "bucket": "aggressive", "horizon": 10, "history": False, "fn": a8},
    {"id": "G1", "name": "Leader that held up", "side": "shares", "bucket": "growth", "horizon": 20, "history": True, "fn": g1},
    {"id": "G2", "name": "Pullback in an uptrend", "side": "shares", "bucket": "growth", "horizon": 20, "history": True, "fn": g2},
    {"id": "G3", "name": "Breakout on volume", "side": "shares", "bucket": "growth", "horizon": 20, "history": True, "fn": g3},
    {"id": "S1", "name": "Oversold quality that has based", "side": "shares", "bucket": "safe", "horizon": 20, "history": True, "fn": s1},
    {"id": "S2", "name": "Quality at value", "side": "shares", "bucket": "safe", "horizon": 20, "history": False, "fn": s2},
    {"id": "S3", "name": "Driver turn", "side": "shares", "bucket": "safe", "horizon": 20, "history": True, "fn": s3},
]
BY_ID = {r["id"]: r for r in RULES}
# Leader route (design 2.5): G2 and G3 taken as a call when the play is short-term.
LEADER_ROUTE = {"G2", "G3"}


def evaluate(S: Series, i: int, m: Market, x: Extras, ids=None) -> list[dict]:
    """All armed flags of one name at bar `i`. Each flag: setup, side, direction, bucket, horizon + the rule fields."""
    out = []
    for rule in RULES:
        if ids is not None and rule["id"] not in ids:
            continue
        flag = rule["fn"](S, i, m, x)
        if flag is None:
            continue
        side = flag.pop("side", rule["side"])
        flag.update(
            setup=rule["id"], setupName=rule["name"], side=side, direction="down" if side == "put" else "up",
            bucket=rule["bucket"], horizon=rule["horizon"], symbol=S.symbol, asOfDate=S.dates[i], close=S.c[i],
            atr=round(S.atr[i], 4), atrPct=round(S.atr[i] / S.c[i] * 100, 2), stretch=round(S.stretch[i], 2),
            rsi14=round(S.rsi[i], 1),
        )
        # % today for the message line "Company (TICKER) $px · **x.x%**" (format_check: a price needs its %)
        day = (S.c[i] / S.c[i - 1] - 1) * 100 if i and S.c[i - 1] else None
        flag["dayMovePct"] = None if day is None else round(day, 2)
        flag["dayMoveText"] = pct_text(day)
        if rule["id"] in LEADER_ROUTE:
            flag["leaderRoute"] = {
                "side": "call", "bucket": "aggressive", "horizon": "10 to 30 sessions", "when": "the play is short-term",
            }
        out.append(flag)
    return out
