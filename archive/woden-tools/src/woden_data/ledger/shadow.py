"""Account vs a SPY shadow account (design 5.1).

Account return without deposits = time-weighted: each day r = (value - deposits that day) / previous value - 1, chained.
A deposit counts at the day's end, the same as the shadow account buys SPY at that day's close ("buys SPY with each
deposit on the same day"). The shadow account starts with the base value in SPY at the base close and buys SPY with each
deposit at that day's close. Both gains in dollars are value - base value - deposits.
A day with a deposit but no SPY close (holiday) uses the last close before it.
"""

from datetime import date, timedelta

from . import MISSING
from .prices import Closes

FLAT_RUN_WARN = 3
BIG_DAY_PCT = 8.0


def _pct(x: float) -> float:
    return round(x * 100, 2)


def compute(marks: list[tuple[str, float]], flows: list[tuple[str, float]], spy: Closes, base: str, end: str) -> dict:
    """One period from mark date `base` to mark date `end`. `marks` sorted (date, value). `flows` (date, amount)."""
    values = dict(marks)
    if base not in values or end not in values or base >= end:
        return {"status": MISSING, "why": "need two account marks, base before end"}
    days = [d for d, _ in marks if base < d <= end]
    chain, prev_date, twr = [], base, 1.0
    for d in days:
        dep = sum(a for fd, a in flows if prev_date < fd <= d)
        r = (values[d] - dep) / values[prev_date] - 1
        twr *= 1 + r
        chain.append({"date": d, "deposit": dep, "return_pct": _pct(r)})
        prev_date = d
    deposits = [(fd, a) for fd, a in flows if base < fd <= end]
    base_close = spy.close_on("SPY", base)
    end_close = spy.close_on("SPY", end)
    if base_close is None or end_close is None:
        return {"status": MISSING, "why": spy.failed.get("SPY", "SPY close missing for the base or end date")}
    shares = values[base] / base_close[0]
    warnings = []
    for fd, a in deposits:
        got = spy.close_on("SPY", fd)
        if got is None:
            return {"status": MISSING, "why": f"SPY close missing for the deposit of {fd}"}
        shares += a / got[0]
    total_dep = round(sum(a for _, a in deposits), 2)
    shadow_end = shares * end_close[0]
    account_gain = values[end] - values[base] - total_dep
    shadow_gain = shadow_end - values[base] - total_dep
    spy_ret = end_close[0] / base_close[0] - 1
    acct = _pct(twr - 1)
    ahead = round(acct - _pct(spy_ret), 2)
    word = "ahead of" if ahead > 0 else "behind" if ahead < 0 else "level with"
    line = (f"{base} to {end}: account {acct:+.2f}% (${account_gain:+,.2f} without ${total_dep:,.2f} deposits) vs SPY {_pct(spy_ret):+.2f}% "
            f"(shadow ${shadow_gain:+,.2f}): {word} SPY by {abs(ahead):.2f} points")
    return {
        "status": "ok", "base_date": base, "end_date": end, "base_value": values[base], "end_value": values[end], "deposits": total_dep,
        "account_return_pct": acct, "account_gain": round(account_gain, 2), "spy_return_pct": _pct(spy_ret),
        "spy_base_close": base_close[0], "spy_end_close": end_close[0], "shadow_value": round(shadow_end, 2),
        "shadow_gain": round(shadow_gain, 2), "ahead_points": ahead, "line": line, "days": chain, "warnings": warnings,
        "source": f"account marks + SPY {spy.source}",
    }


def mark_warnings(marks: list[tuple[str, float]], flows: list[tuple[str, float]]) -> list[str]:
    """Warn about marks that look wrong: the same value on 3+ sessions in a row (a stale mark), or a day move over
    {BIG_DAY_PCT}% with no deposit on that day (a deposit may be credited a day before its transaction date)."""
    out = flat_run_warnings(marks)
    for (d0, v0), (d1, v1) in zip(marks, marks[1:]):
        dep = sum(a for fd, a in flows if d0 < fd <= d1)
        if dep == 0 and v0 and abs(v1 / v0 - 1) * 100 > BIG_DAY_PCT:
            out.append(f"account value moved {(v1 / v0 - 1) * 100:+.1f}% on {d1} with no deposit that day: check for a deposit credited before its transaction date")
    return out


def flat_run_warnings(marks: list[tuple[str, float]]) -> list[str]:
    """Warn when the account value repeats on 3+ sessions in a row: a stale mark, not a real flat day."""
    out, run, start = [], 1, None
    for i in range(1, len(marks) + 1):
        same = i < len(marks) and marks[i][1] == marks[i - 1][1]
        if same:
            run += 1
            start = start or marks[i - 1][0]
        else:
            if run >= FLAT_RUN_WARN:
                out.append(f"account mark {marks[i - 1][1]:,.2f} repeats {run} times from {start}: stale marks, the daily returns there are not real")
            run, start = 1, None
    return out


def periods(marks: list[tuple[str, float]], end: str | None = None) -> dict[str, tuple[str, str]]:
    """The base and end mark date for week, month and since start. `end` limits the last mark (ISO date)."""
    usable = [(d, v) for d, v in marks if end is None or d <= end]
    if len(usable) < 2:
        return {}
    last = usable[-1][0]
    dates = [d for d, _ in usable]
    week_cut = (date.fromisoformat(last) - timedelta(days=7)).isoformat()
    month_cut = date.fromisoformat(last).replace(day=1).isoformat()
    out = {}
    for name, rule in (("week", lambda d: d <= week_cut), ("month", lambda d: d < month_cut), ("since_start", None)):
        if rule is None:
            base = dates[0]
        else:
            before = [d for d in dates if rule(d)]
            base = before[-1] if before else dates[0]
        if base < last:
            out[name] = (base, last)
    return out
