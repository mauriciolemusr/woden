"""Prices for alerts and shock checks. Each number carries asOf and source; a missing number is None (the text says MISSING).

- Alert price: E*TRADE (`woden-etrade quotes SYM`) in session and in extended hours; else the last close from Yahoo, marked delayed.
- Futures, crude, gold, dollar, 10-year: Yahoo v8 chart (delayed about 10 minutes for CME).
"""

from __future__ import annotations

import json
import os
import subprocess
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

CT = ZoneInfo("America/Chicago")
ETRADE_EXE = os.environ.get(
    "WODEN_ETRADE_EXE", r"C:\Users\you\Documents\dev\code\woden-tools\.venv\Scripts\woden-etrade.exe")
YAHOO_CHART = "https://query1.finance.yahoo.com/v8/finance/chart/{sym}?interval={interval}&range={range}"


def ct_now_text(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).astimezone(CT).strftime("%H:%M")


def _row_quote(row: dict, body_asof: str | None) -> dict | None:
    all_ = row.get("All") or {}
    ext = all_.get("ExtendedHourQuoteDetail") or {}
    in_ext = str(row.get("ahFlag", "")).lower() == "true" and ext.get("lastPrice")
    price = ext["lastPrice"] if in_ext else all_.get("lastTrade")
    pct = ext.get("percentChange") if in_ext else all_.get("changeClosePercentage")
    if price is None or not row.get("symbol"):
        return None
    return {"symbol": row["symbol"], "price": float(price), "pct": float(pct) if pct is not None else None,
            "asOf": row.get("asOf") or body_asof, "source": "E*TRADE", "session": row.get("session") or ("post" if in_ext else None)}


def etrade_quotes(symbols: list[str], timeout: float = 25.0, chunk: int = 25) -> dict[str, dict]:
    """E*TRADE quotes in chunks: {symbol: {price, pct, asOf, source, session}}. A failed chunk adds nothing (callers print MISSING)."""
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME")}
    out: dict[str, dict] = {}
    for i in range(0, len(symbols), chunk):
        try:
            done = subprocess.run([ETRADE_EXE, "quotes", *symbols[i:i + chunk]], capture_output=True, text=True,
                                  timeout=timeout, env=env)
            body = json.loads(done.stdout)
            for row in body["data"]["quotes"]:
                q = _row_quote(row, body.get("asOf"))
                if q:
                    out[q["symbol"]] = q
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
            continue
    return out


def etrade_quote(symbol: str, timeout: float = 12.0) -> dict | None:
    """One E*TRADE quote. None when the call fails (the caller prints MISSING)."""
    return etrade_quotes([symbol], timeout=timeout).get(symbol)


def yahoo_chart(fetcher, symbol: str, interval: str = "1m", range_: str = "1d") -> dict | None:
    """{meta, points:[(ts, close)]} from Yahoo v8 chart. None on any failure."""
    try:
        body = json.loads(fetcher.get_text(YAHOO_CHART.format(sym=symbol, interval=interval, range=range_)))
        res = body["chart"]["result"][0]
        ts = res.get("timestamp") or []
        closes = res["indicators"]["quote"][0].get("close") or []
        pts = [(t, c) for t, c in zip(ts, closes) if c is not None]
        return {"meta": res.get("meta") or {}, "points": pts}
    except Exception:  # noqa: BLE001 - a shock check never breaks the run
        return None


def move_pct(points: list[tuple[int, float]], minutes: float, now_ts: float | None = None) -> float | None:
    """Percent change of the last point against the last point at least `minutes` older. None when there is no such point."""
    if len(points) < 2:
        return None
    last_t, last = points[-1]
    base = None
    for t, c in reversed(points[:-1]):
        if last_t - t >= minutes * 60:
            base = c
            break
    if base in (None, 0):
        return None
    return (last - base) / base * 100.0


def price_for_alert(symbol: str, fetcher=None) -> dict | None:
    q = etrade_quote(symbol)
    if q is not None:
        return q
    if fetcher is None:
        return None
    ch = yahoo_chart(fetcher, symbol, "5m", "1d")
    if not ch or not ch["points"]:
        return None
    t, c = ch["points"][-1]
    prev = (ch["meta"] or {}).get("chartPreviousClose")
    return {"symbol": symbol, "price": c, "pct": (c - prev) / prev * 100 if prev else None,
            "asOf": datetime.fromtimestamp(t, timezone.utc).astimezone(CT).isoformat(timespec="seconds"),
            "source": "Yahoo (delayed)", "session": None}


def move_5min(symbol: str, fetcher) -> float | None:
    """Percent move of a name over the last 5 minutes (Yahoo 1-minute bars)."""
    ch = yahoo_chart(fetcher, symbol, "1m", "1d")
    return move_pct(ch["points"], 5) if ch else None
