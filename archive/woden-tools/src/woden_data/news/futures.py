"""Price shock with no news yet (design 6.2, rule 3). Pure functions plus one `check` that reads Yahoo charts.

- Outside the session: S&P or Nasdaq futures move 1.0% or more in 60 minutes, or 1.5% or more from the 15:00 CT close.
- Crude moves 5% or more in a day. The 10-year yield moves 15 basis points or more in a day (any hour).
- In session SPY and QQQ (1% in 15 minutes) belong to `tape-watch` (lane L3); this check skips futures then.
"""

from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from . import market_data

CT = ZoneInfo("America/Chicago")
FUT_60MIN_PCT = 1.0
FUT_FROM_CLOSE_PCT = 1.5
CRUDE_DAY_PCT = 5.0
YIELD_DAY_BP = 15.0
FUTURES = {"ES=F": "S&P 500 futures", "NQ=F": "Nasdaq futures"}


def in_session(ts: float) -> bool:
    """Regular session, Central Time: weekday 08:30 to 15:00 (a holiday is not known here)."""
    t = datetime.fromtimestamp(ts, timezone.utc).astimezone(CT)
    return t.weekday() < 5 and (8, 30) <= (t.hour, t.minute) < (15, 0)


def close_1500_point(points: list[tuple[int, float]], now_ts: float):
    """The last point at or before 15:00 CT on the latest weekday whose 15:00 is already past. None when none exists."""
    best = None
    for t, c in points:
        dt = datetime.fromtimestamp(t, timezone.utc).astimezone(CT)
        if dt.weekday() >= 5:
            continue
        if (dt.hour, dt.minute) <= (15, 0) and (dt.hour, dt.minute) >= (14, 0) and t <= now_ts:
            best = (t, c)
    return best


def evaluate_futures(symbol: str, label: str, points: list[tuple[int, float]], now_ts: float) -> list[dict]:
    out = []
    if len(points) < 3:
        return out
    last_t, last = points[-1]
    m60 = market_data.move_pct(points, 60)
    if m60 is not None and abs(m60) >= FUT_60MIN_PCT:
        out.append(_shock(symbol, label, "futures_shock", m60, "in 60 minutes", last, last_t))
    ref = close_1500_point(points, now_ts)
    if ref and ref[1]:
        from_close = (last - ref[1]) / ref[1] * 100
        if abs(from_close) >= FUT_FROM_CLOSE_PCT:
            out.append(_shock(symbol, label, "futures_shock", from_close, "from the 15:00 CT close", last, last_t))
    return out[:1]  # one shock per symbol; the larger window text is enough


def _shock(symbol, label, event, pct, window, price, ts) -> dict:
    d = "up" if pct > 0 else "down"
    return {
        "name": "MARKET", "event": event, "symbol": symbol, "direction": d, "pct": round(pct, 2), "price": price,
        "asOf": datetime.fromtimestamp(ts, timezone.utc).astimezone(CT).isoformat(timespec="seconds"),
        "source": "Yahoo (delayed ~10 min)", "window": window,
        "text": f"{label} {d} {abs(pct):.1f}% {window}, now {price:,.2f}",
    }


def evaluate_day_move(symbol, label, event, price, prev, threshold, unit_scale=1.0, ts=None) -> dict | None:
    """Crude (percent) and 10-year (basis points, `unit_scale`=100 turns percentage points into bp)."""
    if price is None or not prev:
        return None
    if event == "yield_shock":
        bp = (price - prev) * unit_scale
        if abs(bp) < threshold:
            return None
        pct = bp
        text = f"{label} {'up' if bp > 0 else 'down'} {abs(bp):.0f} basis points today, now {price:.2f}%"
    else:
        pct = (price - prev) / prev * 100
        if abs(pct) < threshold:
            return None
        text = f"{label} {'up' if pct > 0 else 'down'} {abs(pct):.1f}% today, now {price:,.2f}"
    d = "up" if pct > 0 else "down"
    return {"name": "MARKET", "event": event, "symbol": symbol, "direction": d, "pct": round(pct, 2), "price": price,
            "asOf": datetime.fromtimestamp(ts or 0, timezone.utc).astimezone(CT).isoformat(timespec="seconds") if ts else None,
            "source": "Yahoo (delayed ~10 min)", "window": "day", "text": text}


def check(fetcher, now_ts: float) -> tuple[list[dict], list[str]]:
    """Run the shock checks. Return (shocks, failures). A failed read goes to `failures`, never to a guess."""
    shocks: list[dict] = []
    failures: list[str] = []
    if not in_session(now_ts):
        for sym, label in FUTURES.items():
            ch = market_data.yahoo_chart(fetcher, sym, "5m", "5d")
            if not ch:
                failures.append(f"MISSING: {sym} chart")
                continue
            shocks += evaluate_futures(sym, label, ch["points"], now_ts)
    ch = market_data.yahoo_chart(fetcher, "CL=F", "5m", "1d")
    if ch and ch["points"]:
        t, c = ch["points"][-1]
        s = evaluate_day_move("CL=F", "Crude oil", "crude_shock", c, (ch["meta"] or {}).get("chartPreviousClose"), CRUDE_DAY_PCT, ts=t)
        if s:
            shocks.append(s)
    else:
        failures.append("MISSING: CL=F chart")
    ch = market_data.yahoo_chart(fetcher, "^TNX", "5m", "1d")
    if ch and ch["points"]:
        t, c = ch["points"][-1]
        prev = (ch["meta"] or {}).get("chartPreviousClose")
        scale = 10.0 if c and c > 20 else 1.0  # an old quote scale of yield x 10
        s = evaluate_day_move("^TNX", "10-year yield", "yield_shock", c / scale, (prev / scale) if prev else None,
                              YIELD_DAY_BP, unit_scale=100.0, ts=t)
        if s:
            shocks.append(s)
    else:
        failures.append("MISSING: ^TNX chart")
    return shocks, failures
