"""ATM straddle at the expiry that brackets an earnings date.

`straddle` makes one snapshot for one symbol. `straddles` reads a list of
symbols with earnings dates and makes one snapshot per row. Both are read-only:
they call `quotes`, `optionexpiredate` and `optionchains` only.

Bracketing rule (`pick_expiry`):
* BMO (before the open): the move is done at the open of the earnings day, so an
  expiry ON the earnings day already holds it. Take the first expiry on or after
  the earnings date.
* AMC (after the close) or unknown: the move comes after the close of the
  earnings day. An expiry on the earnings day does not hold it. Take the first
  expiry strictly after the earnings date.
"""

import json
import re
from datetime import date, datetime, timedelta

from . import api, clock, config, output, sessions, tokens
from .api import Result, dig
from .deadline import Deadline
from .errors import (
    ApiError,
    DeadlineExceeded,
    ETradeError,
    LoginNeeded,
    RateLimited,
    UsageError,
)

SOURCE = "etrade"
TIMES = ("BMO", "AMC", "unknown")
RULE_BMO = "on_or_after"
RULE_AMC = "after"
_TIME_WORDS = {
    "BMO": "BMO",
    "BEFORE": "BMO",
    "AMC": "AMC",
    "AFTER": "AMC",
}
_QUOTE_TIME = re.compile(r"^(\d{2}:\d{2}:\d{2}) (E[SD]T) (\d{2}-\d{2}-\d{4})$")
_PLAIN_ROW = re.compile(r"^([A-Za-z0-9.^_-]+)\s+(\d{4}-\d{2}-\d{2})(?:\s+(\S+))?$")

# Errors that end the whole `straddles` run: the next symbol would fail the same way.
_STOP_RUN = (LoginNeeded, DeadlineExceeded, RateLimited)


# ---- pure rules --------------------------------------------------------


def normalize_time(value) -> str:
    """BMO, AMC or unknown. Any other word is unknown."""
    if not isinstance(value, str):
        return "unknown"
    text = value.strip().upper().replace("_", " ")
    if text in _TIME_WORDS:
        return _TIME_WORDS[text]
    first = text.split(" ")[0] if text else ""
    return _TIME_WORDS.get(first, "unknown")


def pick_expiry(expiries: list[date], earnings: date, time: str) -> tuple[date, date | None, str]:
    """Return (expiry, previous expiry or None, rule). Raise ApiError if none fits."""
    by_date = sorted(set(expiries))
    if time == "BMO":
        rule, fits = RULE_BMO, lambda e: e >= earnings
    else:
        rule, fits = RULE_AMC, lambda e: e > earnings
    for index, expiry in enumerate(by_date):
        if fits(expiry):
            return expiry, (by_date[index - 1] if index else None), rule
    raise ApiError(f"no option expiry {'on or ' if time == 'BMO' else ''}after {earnings.isoformat()}")


def atm_strike(strikes: list[float], price: float) -> float:
    """The strike nearest to the price. A tie gives the lower strike."""
    if not strikes:
        raise ApiError("the chain has no strikes")
    return min(strikes, key=lambda s: (round(abs(s - price), 6), s))


def _positive(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def mid_price(bid, ask):
    """(bid + ask) / 2, or None when a side is 0 or missing. Never 0."""
    b, a = _positive(bid), _positive(ask)
    if b is None or a is None:
        return None
    return round((b + a) / 2, 4)


def leg_block(option: dict | None, kind: str, as_of: str) -> tuple[dict, list[str]]:
    """One leg of the straddle and its warnings."""
    option = option or {}
    greeks = option.get("OptionGreeks") if isinstance(option.get("OptionGreeks"), dict) else {}
    bid, ask = _number(option.get("bid")), _number(option.get("ask"))
    mid = mid_price(bid, ask)
    warnings: list[str] = []
    if not option:
        warnings.append(f"{kind}: the chain has no {kind} at this strike")
    elif mid is None:
        warnings.append(f"{kind}: bid or ask is 0 or missing; mid is null")
    elif (ask - bid) / mid > config.STRADDLE_WIDE_MARKET:
        warnings.append(f"{kind}: wide market, (ask - bid) / mid = {(ask - bid) / mid:.2f}")
    block = {
        "source": SOURCE,
        "asOf": as_of,
        "strike": _number(option.get("strikePrice")),
        "bid": bid,
        "ask": ask if _positive(ask) is not None else None,
        "mid": mid,
        "last": _number(option.get("lastPrice")),
        "volume": option.get("volume"),
        "openInterest": option.get("openInterest"),
        "iv": _number(greeks.get("iv")),
        "delta": _number(greeks.get("delta")),
    }
    return block, warnings


# ---- time helpers ------------------------------------------------------


def quote_as_of(text) -> str | None:
    """Quote time `10:00:00 EDT 10-12-2026` as an ISO time in New York. None if unreadable."""
    match = _QUOTE_TIME.match(str(text or ""))
    if not match:
        return None
    try:
        moment = datetime.strptime(f"{match[3]} {match[1]}", "%m-%d-%Y %H:%M:%S")
    except ValueError:
        return None
    return moment.replace(tzinfo=tokens.NY).isoformat(timespec="seconds")


def epoch_as_of(value) -> str | None:
    try:
        return datetime.fromtimestamp(int(value), tokens.NY).isoformat(timespec="seconds")
    except (TypeError, ValueError, OverflowError, OSError):
        return None


# ---- one snapshot ------------------------------------------------------


def _underlying(client, symbol: str) -> tuple[dict, list[str]]:
    result = api.quotes(client, [symbol])
    quotes = result.data["quotes"]
    if not quotes:
        raise ApiError(f"{symbol}: E*TRADE returned no quote")
    item = quotes[0]
    detail = item.get("All") if isinstance(item.get("All"), dict) else {}
    price = _positive(detail.get("lastTrade"))
    if price is None:
        raise ApiError(f"{symbol}: the quote has no last trade price")
    raw_time = item.get("dateTime")
    block = {
        "source": SOURCE,
        "asOf": quote_as_of(raw_time) or raw_time or output.as_of(),
        "price": price,
        "bid": _number(detail.get("bid")),
        "ask": _number(detail.get("ask")),
        "quoteStatus": item.get("quoteStatus"),
    }
    return block, list(result.warnings)


def snapshot(client, symbol: str, earnings: date, time: str = "unknown") -> Result:
    symbol = api._symbol(symbol)  # noqa: SLF001 - one shared symbol rule
    if time not in TIMES:
        raise UsageError("--time takes BMO, AMC or unknown")
    underlying, warnings = _underlying(client, symbol)
    price = underlying["price"]

    expiries = []
    for item in api.expirations(client, symbol).data["expirations"]:
        expiries.append(date(item["year"], item["month"], item["day"]))
    expiry, previous, rule = pick_expiry(expiries, earnings, time)
    expiry_block = {
        "source": SOURCE,
        "asOf": output.as_of(),
        "date": expiry.isoformat(),
        "rule": rule,
        "daysAfterEarnings": (expiry - earnings).days,
        "previousExpiry": previous.isoformat() if previous else None,
    }

    chain_result = api.chains(client, symbol, expiry, price, config.STRADDLE_STRIKES)
    chain = chain_result.data
    warnings += chain_result.warnings
    pairs = {}
    for pair in chain["pairs"]:
        call, put = pair.get("Call"), pair.get("Put")
        strike = _number((call or put or {}).get("strikePrice"))
        if strike is not None:
            pairs[strike] = (call, put)
    if not pairs:
        raise ApiError(f"{symbol}: the chain for {expiry.isoformat()} has no strikes")
    chain_as_of = epoch_as_of(chain.get("timeStamp")) or output.as_of()
    if chain.get("quoteType") not in (None, "REALTIME") and sessions.session_of(clock.now()) == sessions.REGULAR:
        warnings.append(f"chain quoteType is {chain.get('quoteType')}, not REALTIME")

    strikes = sorted(pairs)
    strike = atm_strike(strikes, price)
    index = strikes.index(strike)
    call, put = pairs[strike]
    call_block, call_warn = leg_block(call, "call", chain_as_of)
    put_block, put_warn = leg_block(put, "put", chain_as_of)
    warnings += call_warn + put_warn
    call_block["strike"] = put_block["strike"] = strike

    mid = None if call_block["mid"] is None or put_block["mid"] is None else round(
        call_block["mid"] + put_block["mid"], 4
    )
    ask = None if call_block["ask"] is None or put_block["ask"] is None else round(
        call_block["ask"] + put_block["ask"], 4
    )
    if mid is None:
        warnings.append("straddle mid is null because a leg has no mid")
    data = {
        "symbol": symbol,
        "earnings": {"source": "caller", "asOf": output.as_of(), "date": earnings.isoformat(), "time": time},
        "underlying": underlying,
        "expiry": expiry_block,
        "atm": {
            "source": SOURCE,
            "asOf": chain_as_of,
            "strike": strike,
            "strikeBelow": strikes[index - 1] if index else None,
            "strikeAbove": strikes[index + 1] if index + 1 < len(strikes) else None,
        },
        "call": call_block,
        "put": put_block,
        "straddle": {
            "source": SOURCE,
            "asOf": chain_as_of,
            "mid": mid,
            "ask": ask,
            "impliedMovePct": None if mid is None else round(mid / price * 100, 2),
            "breakevenLow": None if mid is None else round(strike - mid, 4),
            "breakevenHigh": None if mid is None else round(strike + mid, 4),
        },
        "asOf": output.as_of(),
    }
    return Result(data, warnings)


# ---- the list command --------------------------------------------------


def _row(symbol, earnings: date, time) -> dict:
    return {"symbol": str(symbol).upper(), "date": earnings, "time": normalize_time(time)}


def parse_rows(text: str) -> tuple[list[dict], list[str]]:
    """Rows from a plain list or from the `woden-data earnings-window` JSON. Detects the form."""
    warnings: list[str] = []
    rows: list[dict] = []
    stripped = text.strip()
    if stripped.startswith("{"):
        try:
            body = json.loads(stripped)
        except ValueError:
            raise UsageError("the file looks like JSON but does not parse") from None
        items = dig(body, "data", "rows")
        if not isinstance(items, list):
            raise UsageError("the JSON file has no data.rows list")
        for item in items:
            try:
                rows.append(_row(item["symbol"], date.fromisoformat(str(item["date"])[:10]), item.get("time")))
            except (KeyError, TypeError, ValueError):
                warnings.append("a JSON row has no usable symbol or date; skipped")
        return rows, warnings
    for number, line in enumerate(text.splitlines(), 1):
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        match = _PLAIN_ROW.match(line)
        try:
            if not match:
                raise ValueError
            rows.append(_row(match[1], date.fromisoformat(match[2]), match[3]))
        except ValueError:
            warnings.append(f"line {number} is not 'SYM YYYY-MM-DD [BMO|AMC]'; skipped")
    return rows, warnings


def select_rows(rows: list[dict], days: int, today: date | None = None) -> list[dict]:
    """Rows whose earnings date is today or up to `days` calendar days ahead. No repeats."""
    today = today or clock.now().astimezone(tokens.NY).date()
    last = today + timedelta(days=days)
    seen, kept = set(), []
    for row in rows:
        key = (row["symbol"], row["date"])
        if today <= row["date"] <= last and key not in seen:
            seen.add(key)
            kept.append(row)
    return kept


def compact_row(data: dict, warnings: list[str]) -> dict:
    return {
        "symbol": data["symbol"],
        "earnings": data["earnings"]["date"],
        "time": data["earnings"]["time"],
        "expiry": data["expiry"]["date"],
        "rule": data["expiry"]["rule"],
        "underlying": data["underlying"]["price"],
        "strike": data["atm"]["strike"],
        "callMid": data["call"]["mid"],
        "putMid": data["put"]["mid"],
        "straddleMid": data["straddle"]["mid"],
        "impliedMovePct": data["straddle"]["impliedMovePct"],
        "ivCall": data["call"]["iv"],
        "ivPut": data["put"]["iv"],
        "warnings": warnings,
    }


class CountingClient:
    """Wrap a Client and count the requests. `api` only calls `get_data`."""

    def __init__(self, client):
        self._client = client
        self.requests = 0

    def get_data(self, path, params=None):
        self.requests += 1
        return self._client.get_data(path, params)


def run_rows(client, rows: list[dict], deadline: Deadline | None = None) -> tuple[list[dict], list[dict], int, list[str]]:
    """Snapshot each row. Return (snapshots, failures, request count, notes)."""
    counter = CountingClient(client)
    done: list[dict] = []
    failed: list[dict] = []
    notes: list[str] = []
    for index, row in enumerate(rows):
        try:
            if deadline is not None:
                deadline.check()
            result = snapshot(counter, row["symbol"], row["date"], row["time"])
            done.append({"data": result.data, "warnings": result.warnings})
        except _STOP_RUN as error:
            for rest in rows[index:]:
                failed.append({"symbol": rest["symbol"], "reason": error.reason})
            notes.append(f"run stopped early: {error.reason}")
            break
        except ETradeError as error:
            failed.append({"symbol": row["symbol"], "reason": error.reason})
    return done, failed, counter.requests, notes


def straddles(client, text: str, days: int, deadline: Deadline | None = None, store=None) -> Result:
    """The `straddles` command. `store(snapshots)` returns (path, rows written) or None."""
    started = clock.monotonic()
    all_rows, warnings = parse_rows(text)
    rows = select_rows(all_rows, days)
    done, failed, requests, notes = run_rows(client, rows, deadline)
    warnings += notes
    out_rows = []
    for item in done:
        out_rows.append(compact_row(item["data"], item["warnings"]))
        warnings += [f"{item['data']['symbol']}: {w}" for w in item["warnings"]]
    stored = None
    if store is not None and done:
        path, written = store([item["data"] for item in done])
        stored = {"path": path, "rows": written}
    data = {
        "count": len(out_rows),
        "rows": out_rows,
        "stored": stored,
        "requests": requests,
        "seconds": round(clock.monotonic() - started, 1),
    }
    if failed:
        data["failed"] = failed
    return Result(data, warnings, [f["symbol"] for f in failed] or None)
