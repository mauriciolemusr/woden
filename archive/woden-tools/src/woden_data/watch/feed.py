"""Pull quotes from E*TRADE (read only) and turn each quote into one tick row (design 2.3).

Every symbol gets a row: a symbol with no quote in the reply is a `MISSING` row (all values NULL). Never a 0.
"""

import datetime as dt
import time
from dataclasses import dataclass, field

from .. import etrade_bridge, output, quotecheck
from . import rules, schedule


@dataclass
class Feed:
    items: dict[str, dict] = field(default_factory=dict)  # symbol -> E*TRADE quote item
    errors: list[str] = field(default_factory=list)
    requests: int = 0
    seconds: float = 0.0
    token: str = etrade_bridge.ACTIVE


def to_etrade(symbol: str) -> str:
    """E*TRADE writes a share class with a dot: BRK-B is BRK.B. One shared helper: `etrade_bridge.etrade_symbol`."""
    return etrade_bridge.etrade_symbol(symbol)


def fetch(symbols: list[str], seconds: float = rules.FEED_SECONDS, bridge=etrade_bridge) -> Feed:
    """Quotes for all symbols, `QUOTE_CHUNK` per call, inside `seconds`. A failed chunk is retried once while time is left."""
    feed = Feed()
    back = {to_etrade(s).upper(): s for s in symbols}  # E*TRADE name -> our name
    started = time.monotonic()
    feed.token = bridge.token_state()
    if feed.token != bridge.ACTIVE:
        feed.errors.append(f"E*TRADE token is {feed.token}: no quotes pulled (login needed; never retry an SMS login)")
        return feed
    for i in range(0, len(symbols), rules.QUOTE_CHUNK):
        chunk = [to_etrade(s) for s in symbols[i : i + rules.QUOTE_CHUNK]]
        for attempt in (1, 2):
            left = seconds - (time.monotonic() - started)
            if left < 1.0:
                feed.errors.append(f"time budget used: {len(chunk)} symbol(s) from {chunk[0]} not pulled")
                break
            reply = bridge.stock_quotes(chunk, left)
            feed.requests += reply.requests
            if reply.status == "ok":
                for item in reply.quotes:
                    feed.items[back.get(str(item.get("symbol", "")).upper(), str(item.get("symbol", "")).upper())] = item
                break
            if attempt == 2:
                feed.errors.append(f"quote call failed for {len(chunk)} symbol(s) from {chunk[0]}: {reply.reason}")
    feed.seconds = time.monotonic() - started
    return feed


def rejected(rows: dict[str, dict]) -> dict[str, str]:
    """{symbol: reason} for the tick rows that fail the shared sanity check (`quotecheck`)."""
    views = {}
    for symbol, row in rows.items():
        if row.get("last") is None:
            continue
        ts = row.get("trade_ts")
        day = dt.datetime.fromtimestamp(ts, dt.timezone.utc).astimezone(output.NY).date().isoformat() if ts else None
        if row.get("price_kind") == "extended":
            basis = "extended"
        else:  # pre-market with no trade yet: its 0% is not a move
            basis = "idle" if row.get("session") == "pre" else "regular"
        views[symbol] = {"price": row["last"], "prev": row.get("prev_close"), "day": day, "basis": basis}
    return quotecheck.screen(views)


def _num(value, positive: bool = True):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if positive and value <= 0:
        return None
    return float(value)


def row_from_quote(symbol: str, item: dict | None, session: str, now_utc, day: str, slot: str, sweep_id: int) -> dict:
    """One `watch_ticks` row (raw fields only). `item` None = a MISSING row."""
    now_ct = schedule.to_ct(now_utc)
    base = {
        "sweep_id": sweep_id, "day": day, "slot": slot, "ts_utc": now_utc.isoformat(timespec="seconds"),
        "ts_ct": now_ct.isoformat(timespec="seconds"), "session": session, "symbol": symbol, "source": rules.SOURCE,
        "as_of": now_ct.isoformat(timespec="seconds"),
    }
    if not item:
        return {**base, "status": "MISSING"}
    detail = item.get("All") if isinstance(item.get("All"), dict) else {}
    ext = detail.get("ExtendedHourQuoteDetail") if isinstance(detail.get("ExtendedHourQuoteDetail"), dict) else {}
    last, kind, trade_ts = _num(detail.get("lastTrade")), "regular", detail.get("timeOfLastTrade") or item.get("dateTimeUTC")
    if session in ("pre", "post") and _num(ext.get("lastPrice")):
        last, kind, trade_ts = _num(ext.get("lastPrice")), "extended", ext.get("timeOfLastTrade") or trade_ts
    quote_status = item.get("quoteStatus") or detail.get("quoteStatus")
    volume = detail.get("totalVolume")
    row = {
        **base, "last": last, "bid": _num(detail.get("bid")), "ask": _num(detail.get("ask")), "open": _num(detail.get("open")),
        "day_high": _num(detail.get("high")), "day_low": _num(detail.get("low")), "prev_close": _num(detail.get("previousClose")),
        "volume": int(volume) if isinstance(volume, (int, float)) and not isinstance(volume, bool) and volume >= 0 else None,
        "trade_ts": int(trade_ts) if isinstance(trade_ts, (int, float)) else None, "quote_status": quote_status, "price_kind": kind,
    }
    status = "OK"
    if last is None or quote_status == "INVALID":
        status = "INVALID"
    elif quote_status == "DELAYED" or item.get("delayed"):
        status = "DELAYED"
    elif session == "regular" and row["trade_ts"] is not None and now_utc.timestamp() - row["trade_ts"] > rules.STALE_SECONDS:
        status = "STALE"
    row["status"] = status
    return row
