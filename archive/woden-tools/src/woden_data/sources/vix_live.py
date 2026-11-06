"""Live ^VIX, ^VIX9D, ^VIX3M from the Yahoo v7 quote (index quotes, 15 minutes delayed). One call, no cache.

Each block says `basis`: `live` when the regular session is open and the quote is fresh, else `prior_close`
(the last close the feed has). The CBOE history files (`cboe.py`) are the named backup and are always `prior_close`.
"""

from datetime import datetime

from .. import market, output
from ..core import Context
from ..errors import SourceError
from . import yahoo_quote

SOURCE = "yahoo_quote"
SYMBOLS = {"vix": "^VIX", "vix9d": "^VIX9D", "vix3m": "^VIX3M"}
MAX_AGE_MINUTES = 30  # the feed is 15 minutes late by design; 15 more minutes of slack


def _block(row: dict, now: datetime, warnings: list[str]) -> tuple[dict, str | None]:
    """Return (block, problem). `problem` is set when the value is too old for an open session."""
    price, stamp = row.get("price"), row.get("priceTime")
    if not isinstance(price, (int, float)) or not stamp:
        raise SourceError(f"Yahoo quote for {row['symbol']} has no price or no time")
    moment = datetime.fromisoformat(stamp)
    age = (now - moment).total_seconds() / 60
    state = row.get("marketState")
    in_session = market.is_open(now)
    if in_session and state != "REGULAR":
        warnings.append(f"{row['symbol']}: Yahoo says marketState {state} during regular hours (holiday?); basis is prior_close")
    live = in_session and state == "REGULAR"
    problem = None
    if live and age > MAX_AGE_MINUTES:
        problem = f"{row['symbol']} is stale: asOf {output.iso_ny(moment)} is {age:.0f} min old in an open session (limit {MAX_AGE_MINUTES})"
    local = moment.astimezone(output.NY)
    block = {
        "source": SOURCE,
        "symbol": row["symbol"],
        "close": round(float(price), 4),
        "_close": float(price),
        "asOf": output.iso_ny(moment),
        "date": local.date().isoformat(),
        "basis": "live" if live and problem is None else "prior_close",
        "previousClose": row.get("previousClose"),
        "marketState": state,
        "delayMinutes": row.get("delayMinutes"),
        "ageMinutes": round(age, 1),
    }
    return block, problem


def read(ctx: Context, warnings: list[str]) -> tuple[dict, list[str]]:
    """Return ({key: block}, problems). A symbol missing from the reply raises SourceError."""
    names = list(SYMBOLS.values())
    raw = yahoo_quote.check(ctx.http.get_crumbed(yahoo_quote.URL, yahoo_quote.params(names)))
    rows = {str(r["symbol"]).upper(): yahoo_quote.row(r) for r in raw}
    now = ctx.now()
    blocks, problems = {}, []
    for key, name in SYMBOLS.items():
        if name not in rows:
            raise SourceError(f"Yahoo quote reply has no {name}")
        blocks[key], problem = _block(rows[name], now, warnings)
        if problem:
            problems.append(problem)
    return blocks, problems
