"""The shared sanity check of fund quotes (item M3, 11/25). Standard library only: `livefix` runs it at send time.

A fund quote is dropped, and the caller prints MISSING with the reason, when:
- the market is closed and every fund of the pull shows price = prior close (at least `ROLLED_MIN` funds): a
  rolled-over overnight feed
  (11/25 01:33 CT E*TRADE sent the 11/23 close, 0.0%, stamped 11/24 15:00), or
- its day move is too far from the SPY day move (`GAP_LIMIT`, in percentage points), or
- its price is more than `BAND_PCT` percent from the prior close (the quote's own, or a stored daily close).

Why these numbers (2 years of daily bars, 500 sessions to 11/24/2026, `woden-data bars SYM --range 2y`):
- Largest gap to SPY on one day: RSP 2.5, QQQ 2.3, IWM 2.4, DIA 2.6, XLF 3.0, XLI 3.0, XLY 3.4, XLB 3.5, XLK 4.3,
  XLC 4.4, XLRE 4.8, KRE 5.5, XLV 6.2, XLE 6.4, XLU 6.6, XLP 6.6, SMH 10.3.
- Limit = the larger of 5 and 1.25 x that largest gap, rounded up. So no real day of those 2 years is dropped.
  A flat `max(5, 4 x median gap)` would have dropped SMH on 12 real days.
- Largest one-day move of any of these funds: 17.2% (SMH). So a price 25% from the prior close is not that fund.
Single stocks have no limit here: a real stock moves 30% or more on news.
USO, GLD, UUP, HYG and LQD do not follow SPY, so only the price band applies to them.
"""

from __future__ import annotations

from datetime import date

MARKET = "SPY"
GAP_LIMIT = {
    "RSP": 5.0, "QQQ": 5.0, "IWM": 5.0, "DIA": 5.0, "XLF": 5.0, "XLI": 5.0, "XLY": 5.0, "XLB": 5.0,
    "XLK": 6.0, "XLC": 6.0, "XLRE": 6.0, "KRE": 7.0, "XLV": 8.0, "XLE": 8.0, "XLU": 9.0, "XLP": 9.0, "SMH": 13.0,
}
BAND_PCT = 25.0
BANDED = frozenset(GAP_LIMIT) | {MARKET, "USO", "GLD", "UUP", "HYG", "LQD"}
REF_MAX_AGE_DAYS = 7  # a stored close older than this is no reference
ROLLED_MIN = 3  # this many funds exactly unchanged together, and none that moved, does not happen in a market


def _num(value) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0 else None


def move_pct(quote: dict) -> float | None:
    """The day move: price against the prior close when both are there, else the source's own percent."""
    price, prev = _num(quote.get("price")), _num(quote.get("prev"))
    if price and prev:
        return (price / prev - 1) * 100
    pct = quote.get("pct")
    return float(pct) if isinstance(pct, (int, float)) and not isinstance(pct, bool) else None


def _comparable(a: dict, b: dict) -> bool:
    """Two moves compare only on the same session day and the same price basis. `idle` = no trade yet today."""
    if "idle" in (a.get("basis"), b.get("basis")):
        return False
    if a.get("day") and b.get("day") and a["day"] != b["day"]:
        return False
    return (a.get("basis") == "extended") == (b.get("basis") == "extended")


def reason(symbol: str, quote: dict, market: dict | None = None, ref_close: float | None = None) -> str | None:
    """Why this quote must not be used, or None. `quote` and `market` (the SPY quote): {price, prev, pct, day, basis}."""
    symbol = symbol.upper()
    if symbol not in BANDED:
        return None
    price = _num(quote.get("price"))
    for close, name in ((_num(quote.get("prev")), "prior close"), (_num(ref_close), "stored close")):
        if price and close and abs(price / close - 1) * 100 > BAND_PCT:
            return (f"bad quote: price {price:,.2f} is {abs(price / close - 1) * 100:.0f}% from the {name} {close:,.2f} "
                    f"(limit {BAND_PCT:.0f}%)")
    limit = GAP_LIMIT.get(symbol)
    if limit is None or not market or not _comparable(quote, market):
        return None
    mine, theirs = move_pct(quote), move_pct(market)
    if mine is None or theirs is None or abs(mine - theirs) <= limit:
        return None
    return (f"bad quote: move {mine:+.1f}% is {abs(mine - theirs):.1f} points from {MARKET} {theirs:+.1f}% "
            f"(limit {limit:g})")


def ref_close(bars: list[dict], day: str | None) -> float | None:
    """The last stored daily close before `day` (YYYY-MM-DD), at most `REF_MAX_AGE_DAYS` old. None when there is none."""
    if not day:
        return None
    for bar in sorted(bars or [], key=lambda b: str(b.get("date")), reverse=True):
        stamp = str(bar.get("date"))
        if stamp >= day or not _num(bar.get("close")):
            continue
        try:
            old = (date.fromisoformat(day) - date.fromisoformat(stamp)).days
        except ValueError:
            return None
        return float(bar["close"]) if old <= REF_MAX_AGE_DAYS else None
    return None


def _rolled_feed(quotes: dict[str, dict]) -> dict[str, str]:
    """{symbol: reason} for all funds when not one of them moved at all. Only quotes pulled while the market is closed
    (`basis` = "closed") count: in a session or pre-market a flat fund is normal."""
    funds = {s: q for s, q in quotes.items()
             if s in BANDED and q.get("basis") == "closed" and _num(q.get("price")) and _num(q.get("prev"))}
    if len(funds) < ROLLED_MIN or any(q["price"] != q["prev"] for q in funds.values()):
        return {}
    why = f"bad quote: all {len(funds)} funds show price = prior close (0.0%), a rolled-over feed"
    return {s: why for s in funds}


def screen(quotes: dict[str, dict], ref_closes: dict[str, float] | None = None) -> dict[str, str]:
    """{symbol: reason} for the quotes to drop. SPY is checked first: a bad SPY is not used to judge the others."""
    refs = ref_closes or {}
    out = _rolled_feed(quotes)
    if out:
        return out
    market = quotes.get(MARKET)
    if market:
        why = reason(MARKET, market, None, refs.get(MARKET))
        if why:
            out[MARKET], market = why, None
    for symbol, quote in quotes.items():
        if symbol == MARKET:
            continue
        why = reason(symbol, quote, market, refs.get(symbol))
        if why:
            out[symbol] = why
    return out
