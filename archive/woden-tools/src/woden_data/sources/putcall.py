"""Put/call sources for `market-now` (lane v2-L2).

1. CBOE daily market statistics page (`www.cboe.com`): TOTAL, INDEX, EQUITY and ETP put/call ratios of one trade date.
   The page embeds the ratios as JSON. The host `www.cboe.com` must be in `http.HOSTS`; when it is not, the read fails
   with `HostNotAllowed` and the caller prints MISSING (it never reaches around the allowlist).
2. E*TRADE option chains of SPY and QQQ (read only): put/call by volume and by open interest on the 2 nearest expiries.
   This is the live source in a session. Needs an ACTIVE token; the bridge never logs in.

Each block has `source` and `asOf`. A missing value is None, never 0.
"""

import re
from datetime import datetime

from .. import etrade_bridge, output
from ..core import Context
from ..errors import SourceError
from ._util import fetch_checked

CBOE_SOURCE = "cboe_daily_page"
CBOE_URL = "https://www.cboe.com/us/options/market_statistics/daily/"
CBOE_TTL = 300
CHAIN_SOURCE = "etrade_chains"
CHAIN_SYMBOLS = ("SPY", "QQQ")
CHAIN_EXPIRIES = 2

# page label -> output key
RATIOS = {
    "TOTAL PUT/CALL RATIO": "total",
    "INDEX PUT/CALL RATIO": "index",
    "EQUITY PUT/CALL RATIO": "equity",
    "EXCHANGE TRADED PRODUCTS PUT/CALL RATIO": "etp",
    "CBOE VOLATILITY INDEX (VIX) PUT/CALL RATIO": "vix",
}
_RATIO = re.compile(r'"name":"([A-Z0-9 /()]+PUT/CALL RATIO)","value":"([0-9.]+)"')
_DATE = re.compile(r'"selectedDate":"(\d{4}-\d{2}-\d{2})"')


def parse_daily(page: str) -> dict:
    """The ratios and the trade date of the CBOE daily page. Raise SourceError when the shape changed."""
    text = page.replace('\\"', '"')  # the page embeds the JSON as an escaped string
    found = {}
    for label, value in _RATIO.findall(text):
        key = RATIOS.get(label)
        if key and key not in found:
            found[key] = float(value)
    date = _DATE.search(text)
    missing = [k for k in ("total", "index", "equity") if k not in found]
    if missing or not date:
        raise SourceError("CBOE daily page lacks " + ", ".join(missing + ([] if date else ["selectedDate"])) + " (the shape changed)")
    return {"date": date.group(1), **found}


def read_cboe(ctx: Context) -> dict:
    """The CBOE daily put/call block. Raises SourceError, HostNotAllowed (host not on the allowlist) or a network error."""
    parsed, info = fetch_checked(ctx, CBOE_URL, None, source=CBOE_SOURCE, ttl=CBOE_TTL, expect="text", parse=parse_daily)
    return {
        "source": CBOE_SOURCE,
        "asOf": parsed["date"],
        "ratios": {k: v for k, v in parsed.items() if k != "date"},
        "basis": "trade date of the page; a running value while the session is open",
        "cache": info.to_dict(),
    }


def chains(symbols, now: datetime, seconds: float) -> tuple[list[dict], list[dict]]:
    """Put/call from E*TRADE chains. Return (rows, missing). A row: {symbol, source, asOf, expiries[...], putWalls[...]}.

    Imports `bottom_pack.chain_summary` so both commands use one definition of put/call.
    """
    from ..commands import bottom_pack  # local import: commands import sources, not the other way round at load time

    rows, missing = [], []
    state = etrade_bridge.token_state()
    if state != etrade_bridge.ACTIVE:
        return [], [{"source": CHAIN_SOURCE, "item": f"{s} put/call", "reason": f"E*TRADE token is {state}; this tool never logs in"} for s in symbols]
    today = now.astimezone(output.NY).date()
    left = seconds
    per = max(6.0, seconds / max(1, len(symbols)))
    for symbol in symbols:
        if left < 6:
            missing.append({"source": CHAIN_SOURCE, "item": f"{symbol} put/call", "reason": "command deadline; chain not read"})
            continue
        reply = etrade_bridge.option_chains(symbol, CHAIN_EXPIRIES, None, today, min(per, left))
        left -= per
        if not reply.expiries:
            missing.append({"source": CHAIN_SOURCE, "item": f"{symbol} put/call", "reason": reply.reason or "no chain returned"})
            continue
        rows.append(bottom_pack.chain_summary(symbol, reply, now))
        if reply.status != "ok":
            missing.append({"source": CHAIN_SOURCE, "item": f"{symbol} put/call (partial)", "reason": reply.reason or "chain read failed"})
    return rows, missing
