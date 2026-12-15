"""Earnings block (design 2.6). Names that report in the next 10 sessions.

Per name: report date and time (Nasdaq calendar, checked against E*TRADE `nextEarningDate`), implied move
(ATM straddle mid at the first expiry after the report, divided by the stock price), average and largest move
of past reports, implied / average past move, option IV / 20-day realized move.

- The straddle comes from `woden-etrade straddle` (read only), called as a subprocess with a timeout.
  Its expiry rule is the one of lane A4: BMO takes an expiry on or after the report day, AMC the first one after.
- Past moves: the Nasdaq earnings-surprise table lists the last 4 reports (dates only). The free source has no more,
  so the design's "last 8" is 4 here. The move of a report = the larger of the move on the report day and on the
  next session (the table has no BMO/AMC time).
This module only reads: it sends nothing to a broker.
"""

import json
import math
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

from .. import etrade_bridge
from ..errors import DataError
from ..sources import nasdaq, nasdaq_surprise
from ..sources._util import attempt

STRADDLE_SECONDS = 45
MAX_STRADDLES = 12
BUDGET_MIN = 20.0  # seconds left before the block stops starting new work


def trading_days(start: date, count: int) -> list[date]:
    day, out = start, []
    while len(out) < count:
        if day.weekday() < 5:
            out.append(day)
        day += timedelta(days=1)
    return out


def sessions_between(a: date, b: date) -> int:
    """Weekdays from a (exclusive) to b (inclusive). Holidays are not modelled."""
    n, d = 0, a
    while d < b:
        d += timedelta(days=1)
        if d.weekday() < 5:
            n += 1
    return n


def calendar(ctx, start: date, count: int = 10) -> tuple[dict[str, dict], list[str], int]:
    """symbol -> earliest report row in `count` sessions from `start`. Returns (rows, warnings, days failed)."""
    rows: dict[str, dict] = {}
    warnings: list[str] = []
    failed = 0
    for day in trading_days(start, count):
        if ctx.deadline.remaining() < BUDGET_MIN:
            warnings.append(f"earnings calendar stopped at {day}: the command deadline was near")
            failed += 1
            continue
        got, error = attempt(nasdaq.fetch_day, ctx, day)
        if error is not None:
            failed += 1
            warnings.append(f"earnings calendar {day}: {error.reason}")
            continue
        for r in got[0]:
            sym = r["symbol"]
            if sym not in rows or r["date"] < rows[sym]["date"]:
                rows[sym] = r
    return rows, warnings, failed


def recent_reports(ctx, end: date, count: int = 3) -> dict[str, dict]:
    """Names that reported on the last `count` sessions up to `end` (inclusive), by symbol. For A5."""
    out: dict[str, dict] = {}
    days, d = [], end
    while len(days) < count:
        if d.weekday() < 5:
            days.append(d)
        d -= timedelta(days=1)
    for day in days:
        if ctx.deadline.remaining() < BUDGET_MIN:
            break
        got, error = attempt(nasdaq.fetch_day, ctx, day)
        if error is None:
            for r in got[0]:
                out.setdefault(r["symbol"], r)
    return out


def day1_date(report_date: str, time_code: str, dates: list[str]) -> str | None:
    """First session that reacted to the report: the report day for BMO, the next session for AMC or unknown."""
    if time_code == "BMO":
        return report_date if report_date in dates else None
    later = [d for d in dates if d > report_date]
    return later[0] if later else None


def etrade_dates(symbols: list[str], seconds: float) -> dict[str, date | None]:
    """E*TRADE nextEarningDate for each symbol (25 per call). A failure gives an empty dict. Read only."""
    out: dict[str, date | None] = {}
    if etrade_bridge.token_state() != etrade_bridge.ACTIVE:
        return out
    for k in range(0, len(symbols), 25):
        reply = etrade_bridge.stock_quotes(symbols[k : k + 25], seconds)
        if reply.status != "ok":
            break
        for q in reply.quotes:
            sym = (q.get("Product") or {}).get("symbol")
            detail = q.get("All") if isinstance(q.get("All"), dict) else {}
            if sym:
                out[sym] = etrade_bridge.parse_date(detail.get("nextEarningDate"))
    return out


def etrade_exe() -> str | None:
    """The woden-etrade program next to this Python (same venv)."""
    for name in ("woden-etrade.exe", "woden-etrade"):
        p = Path(sys.executable).parent / name
        if p.exists():
            return str(p)
    return None


def straddle(symbol: str, report_date: str, time_code: str, exe: str | None = None) -> dict:
    """One `woden-etrade straddle` call. Returns {"ok": True, ...numbers...} or {"ok": False, "reason": ...}."""
    exe = exe or etrade_exe()
    if not exe:
        return {"ok": False, "reason": "woden-etrade program not found"}
    cmd = [exe, "straddle", symbol, "--earnings", report_date, "--time", time_code if time_code in ("BMO", "AMC") else "unknown",
           "--timeout", str(STRADDLE_SECONDS - 5)]
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, timeout=STRADDLE_SECONDS, check=False)
    except (subprocess.TimeoutExpired, OSError) as error:
        return {"ok": False, "reason": f"straddle call failed ({type(error).__name__})"}
    return parse_straddle(done.stdout, done.returncode)


def parse_straddle(stdout: str, code: int = 0) -> dict:
    try:
        body = json.loads(stdout)
        d = body["data"]
        s = d["straddle"]
        call, put = d["call"], d["put"]
        ivs = [x for x in (call.get("iv"), put.get("iv")) if isinstance(x, (int, float))]
        return {
            "ok": True, "source": "etrade", "asOf": s.get("asOf"), "underlyingAsOf": d["underlying"].get("asOf"),
            "price": d["underlying"]["price"], "expiry": d["expiry"]["date"], "strike": d["atm"]["strike"],
            "callMid": call.get("mid"), "putMid": put.get("mid"), "straddleMid": s.get("mid"),
            "impliedMovePct": s.get("impliedMovePct"), "iv": (sum(ivs) / len(ivs)) if ivs else None,
            "warnings": body.get("warnings", []),
        }
    except (ValueError, KeyError, TypeError):
        return {"ok": False, "reason": f"straddle gave no usable reply (exit {code})"}


def recompute_implied(price, call_mid, put_mid):
    """The hand check: (call mid + put mid) / price, as a percent. None when a leg is missing."""
    if not price or call_mid is None or put_mid is None:
        return None
    return round((call_mid + put_mid) / price * 100, 2)


def past_moves(ctx, series, symbol: str) -> dict:
    """Moves of the last reports (Nasdaq surprise dates) from the daily bars of `series`."""
    try:
        rows, _ = nasdaq_surprise.load(ctx, symbol)
    except DataError as error:
        return {"moves": [], "reason": error.reason}
    moves = []
    for r in rows:
        d = r.get("dateReported")
        if not d or d not in series.index:
            continue
        i = series.index[d]
        cand = []
        for j in (i, i + 1):
            if 0 < j < series.n:
                cand.append(abs(series.c[j] / series.c[j - 1] - 1))
        if cand:
            moves.append({"date": d, "move": round(max(cand), 4)})
    vals = [m["move"] for m in moves]
    return {
        "moves": moves, "reports": len(vals),
        "avgPct": round(100 * sum(vals) / len(vals), 2) if vals else None,
        "largestPct": round(100 * max(vals), 2) if vals else None,
        "source": nasdaq_surprise.SOURCE,
    }


def block_row(cal: dict, series, sessions: int, past: dict | None, st: dict | None, etrade_date, trend: dict) -> dict:
    """One earnings-block row. Every figure carries its source; a missing figure is the word MISSING."""
    miss = "MISSING"
    implied = st.get("impliedMovePct") if st and st.get("ok") else None
    avg = (past or {}).get("avgPct")
    ratio = round(implied / avg, 2) if implied is not None and avg else None
    reading = None
    if ratio is not None:
        reading = "options cheap for the event" if ratio < 0.8 else "options expensive for the event" if ratio > 1.2 else "options fair"
    iv = st.get("iv") if st and st.get("ok") else None
    rv = series.rv20[-1] if series is not None and series.rv20[-1] is not None else None
    rv_ann = rv * math.sqrt(252) if rv is not None else None
    cal_date = date.fromisoformat(cal["date"])
    return {
        "symbol": cal["symbol"], "name": cal.get("name"), "reportDate": cal["date"], "reportTime": cal["time"],
        "reportSource": "nasdaq_earnings", "sessionsToReport": sessions,
        "etradeNextDate": etrade_date.isoformat() if etrade_date else miss,
        "dateAgrees": None if etrade_date is None else etrade_date == cal_date,
        "impliedMovePct": implied if implied is not None else miss,
        "implied": ({k: st[k] for k in ("source", "asOf", "underlyingAsOf", "price", "expiry", "strike", "callMid", "putMid", "straddleMid")}
                    if st and st.get("ok") else {"reason": (st or {}).get("reason", "not requested")}),
        "pastMoves": past if past else miss,
        "avgPastMovePct": avg if avg is not None else miss,
        "largestPastMovePct": (past or {}).get("largestPct", miss),
        "impliedOverAvg": ratio if ratio is not None else miss, "impliedReading": reading or miss,
        "optionIv": round(iv, 4) if iv is not None else miss,
        "realized20Annualized": round(rv_ann, 4) if rv_ann is not None else miss,
        "ivOverRealized": round(iv / rv_ann, 2) if iv is not None and rv_ann else miss,
        **trend,
    }
