"""Read calls and paging. Each function returns a Result.

A function returns only when the data is complete. A failed page raises, so
the command prints nothing on stdout. The one exception is `quotes`, which
reports missing symbols through `Result.missing`.
"""

import html
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timezone

from . import clock, config, output, sessions, tokens
from .errors import ApiError, UsageError
from .http import Client, as_list

SYMBOL_OK = re.compile(r"[A-Za-z0-9.:_^-]+")
LAST4 = re.compile(r"\d{4}")


@dataclass
class Result:
    data: object
    warnings: list[str] = field(default_factory=list)
    missing: list[str] | None = None
    extra: dict = field(default_factory=dict)  # extra top-level keys of the envelope


def dig(obj, *keys):
    """Walk nested dicts. Return None as soon as a step is missing."""
    for key in keys:
        if not isinstance(obj, dict):
            return None
        obj = obj.get(key)
    return obj


# ---- accounts ---------------------------------------------------------


def list_accounts(client: Client) -> list[dict]:
    data = client.get_data("/v1/accounts/list")
    accounts = as_list(dig(data, "AccountListResponse", "Accounts", "Account"))
    output.register_accounts(accounts)
    return accounts


def accounts(client: Client) -> Result:
    return Result(list_accounts(client))


def resolve_account(client: Client, last4: str) -> dict:
    if not LAST4.fullmatch(last4 or ""):
        raise UsageError("--account takes the last 4 digits of the account number")
    hits = [a for a in list_accounts(client) if str(a.get("accountId", "")).endswith(last4)]
    if len(hits) > 1:
        hits = [a for a in hits if a.get("accountStatus") != "CLOSED"]
    if not hits:
        raise UsageError(f"no account ends with ****{last4}")
    if len(hits) > 1:
        raise UsageError(f"more than one account ends with ****{last4}")
    if not hits[0].get("accountIdKey"):
        raise ApiError("account list has no key for the matched account")
    return hits[0]


def _account_path(account: dict, leaf: str) -> str:
    return f"/v1/accounts/{account['accountIdKey']}/{leaf}"


# ---- balance ----------------------------------------------------------

_COMPUTED_FIELDS = (
    "cashBuyingPower",
    "marginBuyingPower",
    "dtCashBuyingPower",
    "dtMarginBuyingPower",
    "cashAvailableForInvestment",
    "settledCashForInvestment",
    "unSettledCashForInvestment",
    "fundsWithheldFromPurchasePower",
    "netCash",
    "cashBalance",
    "accountBalance",
)
_TOP_FIELDS = (
    "accountType",
    "accountMode",
    "optionLevel",
    "dayTraderStatus",
    "accountDescription",
    "quoteMode",
)
_REQUIRED_BALANCE = ("cashBuyingPower", "optionLevel", "accountMode")


def balance(client: Client, account: dict) -> Result:
    data = client.get_data(
        _account_path(account, "balance"),
        {"instType": "BROKERAGE", "realTimeNAV": "true"},
    )
    reply = dig(data, "BalanceResponse")
    if not isinstance(reply, dict):
        raise ApiError("balance reply has no BalanceResponse")
    computed = reply.get("Computed") if isinstance(reply.get("Computed"), dict) else {}
    out: dict = {"accountId": reply.get("accountId", account.get("accountId"))}
    for name in _TOP_FIELDS:
        out[name] = reply.get(name)  # a missing field stays null, never 0
    for name in _COMPUTED_FIELDS:
        out[name] = computed.get(name)
    out["totalAccountValue"] = dig(computed, "RealTimeValues", "totalAccountValue")
    out["Cash"] = reply.get("Cash")
    out["Computed"] = computed or None
    out["Margin"] = reply.get("Margin")
    warnings = [f"{name} is missing in the E*TRADE reply" for name in _REQUIRED_BALANCE if out[name] is None]
    return Result(out, warnings)


# ---- portfolio (paged) ------------------------------------------------


def portfolio(client: Client, account: dict) -> Result:
    path = _account_path(account, "portfolio")
    positions: list = []
    totals = None
    page, pages = 1, 0
    while True:
        data = client.get_data(
            path,
            {
                "view": "COMPLETE",
                "totalsRequired": "true",
                "count": str(config.PAGE_SIZE),
                "pageNumber": str(page),
            },
        )
        pages += 1
        if data is None:
            if page == 1:
                break  # 204: no positions
            raise ApiError(f"portfolio page {page} returned no content")
        reply = dig(data, "PortfolioResponse")
        if not isinstance(reply, dict):
            raise ApiError("portfolio reply has no PortfolioResponse")
        totals = totals or reply.get("Totals")
        next_page = None
        for block in as_list(reply.get("AccountPortfolio")):
            positions.extend(as_list(block.get("Position")))
            totals = totals or block.get("Totals")
            if block.get("nextPageNo") not in (None, ""):
                next_page = int(block["nextPageNo"])
            elif block.get("totalPages") and page < int(block["totalPages"]):
                next_page = page + 1
        if next_page is None:
            break
        if next_page <= page or pages >= config.MAX_PAGES:
            raise ApiError("portfolio paging did not advance")
        page = next_page
    out = {
        "accountId": account.get("accountId"),
        "positionCount": len(positions),
        "pages": pages,
        "totals": totals,
        "positions": positions,
    }
    return Result(out)


# ---- quotes -----------------------------------------------------------


def _int_or(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def request_key(symbol: str) -> str:
    """Normal form of a requested symbol; option symbols compare by parts."""
    parts = symbol.upper().split(":")
    if len(parts) == 6:
        try:
            y, m, d = int(parts[1]), int(parts[2]), int(parts[3])
            return f"{parts[0]}:{y}:{m}:{d}:{parts[4]}:{float(parts[5]):g}"
        except ValueError:
            pass
    return symbol.upper()


def returned_key(product: dict) -> str:
    symbol = str(product.get("symbol", "")).upper()
    if product.get("securityType") == "OPTN":
        y, m, d = (_int_or(product.get(k)) for k in ("expiryYear", "expiryMonth", "expiryDay"))
        try:
            strike = float(product.get("strikePrice"))
        except (TypeError, ValueError):
            strike = None
        kind = str(product.get("callPut", "")).upper()
        if None not in (y, m, d, strike) and kind:
            return f"{symbol}:{y}:{m}:{d}:{kind}:{strike:g}"
    return symbol


LIVE_STATUSES = ("REALTIME", "INDICATIVE_REALTIME", "EH_REALTIME")
_TIME_BLOCKS = ("All", "Intraday", "Option", "Week52", "Fundamental")
SOURCE = "E*TRADE quote"
MISSING = "MISSING"


def _epoch(value) -> datetime | None:
    """E*TRADE epoch (seconds, sometimes ms) to an aware datetime. None when absent or odd."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number <= 0:
        return None
    if number > 1e11:
        number /= 1000.0
    try:
        return datetime.fromtimestamp(number, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None


def last_trade_time(item: dict) -> datetime | None:
    """The time of the last trade of a quote row. Never the top-level `dateTime`: it is a day off after hours."""
    for block in _TIME_BLOCKS:
        found = _epoch(dig(item, block, "timeOfLastTrade"))
        if found is not None:
            return found
    return None


def stamp(item: dict, now: datetime) -> dict:
    """The freshness fields of one quote row: asOf, ageSec, session, live, source. Missing is the word MISSING."""
    traded = last_trade_time(item)
    basis = "timeOfLastTrade"
    session = sessions.session_of(now)
    if traded is None and session == sessions.REGULAR and str(item.get("ahFlag")).lower() != "true":
        # INTRADAY rows carry no trade time. In the regular session the row stamp is the best time there is.
        traded, basis = _epoch(item.get("dateTimeUTC")), "dateTime"
    status = item.get("quoteStatus")
    return {
        "asOfBasis": basis if traded else MISSING,
        "asOf": traded.astimezone(output.CT).isoformat(timespec="seconds") if traded else MISSING,
        "ageSec": max(0, int((now - traded).total_seconds())) if traded else MISSING,
        "session": session,
        "live": status in LIVE_STATUSES,
        "source": SOURCE,
    }


def quotes(client: Client, symbols: list[str], detail: str = "ALL") -> Result:
    if detail not in config.QUOTE_DETAILS:
        raise UsageError("--detail must be one of " + ", ".join(config.QUOTE_DETAILS))
    requested: list[str] = []
    for symbol in symbols:
        if not SYMBOL_OK.fullmatch(symbol):
            raise UsageError("a symbol has characters that are not allowed")
        if symbol.upper() not in requested:
            requested.append(symbol.upper())
    if not requested:
        raise UsageError("give at least one symbol")

    found: dict[str, dict] = {}
    warnings: list[str] = []
    for start in range(0, len(requested), config.QUOTE_BATCH):
        batch = requested[start : start + config.QUOTE_BATCH]
        params = {"detailFlag": detail, "requireEarningsDate": "true"}
        if len(batch) > config.QUOTE_BATCH_PLAIN:
            params["overrideSymbolCount"] = "true"
            params["skipMiniOptionsCheck"] = "true"
        data = client.get_data("/v1/market/quote/" + ",".join(batch), params)
        reply = dig(data, "QuoteResponse") or {}
        for item in as_list(reply.get("QuoteData")):
            product = item.get("Product") or {}
            found[returned_key(product)] = item
        for message in as_list(dig(reply, "Messages", "Message")):
            if isinstance(message, dict) and message.get("description"):
                warnings.append(str(message["description"]))

    now = clock.now()
    out_quotes: list[dict] = []
    any_delayed = False
    for symbol in requested:
        item = found.get(request_key(symbol))
        if item is None:
            continue
        status = item.get("quoteStatus")
        delayed = status == "DELAYED"
        any_delayed = any_delayed or delayed
        label = (item.get("Product") or {}).get("symbol", symbol)
        if delayed:
            warnings.append(f"{label}: quote is DELAYED, not real time")
        elif status is None:
            warnings.append(f"{label}: quoteStatus is missing")
        elif status == "INVALID":
            warnings.append(f"{label}: quoteStatus is {status}")
        out_quotes.append({"symbol": label, "quoteStatus": status, "delayed": delayed, **stamp(item, now), **item})
    if detail != "ALL" and any(r["asOf"] == MISSING for r in out_quotes):
        warnings.append("asOf is MISSING on some rows: this detail level has no trade time outside the regular session; use --detail ALL")
    missing = [s for s in requested if request_key(s) not in found]
    data_out = {
        "requested": len(requested),
        "returned": len(out_quotes),
        "delayed": any_delayed,
        "session": sessions.session_of(now),
        "quotes": out_quotes,
    }
    return Result(data_out, warnings, missing or None)


# ---- alerts inbox (read only) and name lookup ---------------------------


def alerts(client: Client, count: int = 25, unread: bool = False, category: str | None = None) -> Result:
    """The alerts inbox, newest first. Read only: the DELETE path is not on the allowlist."""
    if not 1 <= count <= config.ALERTS_MAX:
        raise UsageError(f"--count takes 1 to {config.ALERTS_MAX}")
    params: dict = {"count": str(count), "direction": "DESC"}
    if unread:
        params["status"] = "UNREAD"
    if category:
        params["category"] = category
    list_accounts(client)  # registers account ids, so output masks them inside alert text
    data = client.get_data("/v1/user/alerts", params)
    rows = []
    for alert in as_list(dig(data, "AlertsResponse", "Alert")):
        created = _epoch(alert.get("createTime"))
        rows.append(
            {
                "id": alert.get("id"),
                "createTime": created.astimezone(output.CT).isoformat(timespec="seconds") if created else MISSING,
                "subject": alert.get("subject"),
                "status": alert.get("status"),
                "source": "E*TRADE alerts",
            }
        )
    out = {"count": len(rows), "asked": count, "unreadOnly": unread, "alerts": rows}
    warnings = [f"inbox may hold more than {count}"] if len(rows) >= count else []
    return Result(out, warnings)


_STYLE = re.compile(r"<style.*?</style>", re.S | re.I)
_BREAKS = re.compile(r"</(p|div|tr|h\d|li)>|<br\s*/?>", re.I)
_ANY_TAG = re.compile(r"<[^>]+>")
_CSS_RULE = re.compile(r"[^{}<>]*\{[^{}]*\}")


def alert_text(markup: str | None) -> str:
    """Plain text of an alert body: no style block, no tags, one blank line at most."""
    if not isinstance(markup, str):
        return MISSING
    text = _BREAKS.sub("\n", _CSS_RULE.sub(" ", _STYLE.sub(" ", markup)))
    text = html.unescape(_ANY_TAG.sub(" ", text))
    lines = [" ".join(line.split()) for line in text.splitlines()]
    return "\n".join(line for line in lines if line) or MISSING


def alert(client: Client, alert_id: int) -> Result:
    """One alert with its text. Read only. E*TRADE marks the alert READ when it is read."""
    list_accounts(client)
    data = client.get_data(f"/v1/user/alerts/{int(alert_id)}")
    detail = dig(data, "AlertDetailsResponse")
    if not isinstance(detail, dict):
        raise ApiError("alert reply has no AlertDetailsResponse")
    out = {k: v for k, v in detail.items() if k != "msgText"}
    for name in ("createTime", "readTime", "deleteTime"):
        moment = _epoch(detail.get(name))
        if moment:
            out[name] = moment.astimezone(output.CT).isoformat(timespec="seconds")
    out["text"] = alert_text(detail.get("msgText"))
    out["source"] = "E*TRADE alerts"
    return Result(out, ["E*TRADE marks an alert READ when this command reads it"])


def lookup(client: Client, name: str) -> Result:
    """Find symbols by company name."""
    name = (name or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9 .&'_-]{1,60}", name):
        raise UsageError("name has characters that are not allowed (letters, digits, space . & ' _ -)")
    data = client.get_data("/v1/market/lookup/" + name)
    rows = as_list(dig(data, "LookupResponse", "Data"))
    return Result({"query": name, "matches": rows, "source": "E*TRADE lookup"})


# ---- option expirations and chains -------------------------------------


def _symbol(value: str) -> str:
    if not SYMBOL_OK.fullmatch(value or "") or ":" in value:
        raise UsageError("symbol has characters that are not allowed")
    return value.upper()


def expirations(client: Client, symbol: str) -> Result:
    symbol = _symbol(symbol)
    data = client.get_data(
        "/v1/market/optionexpiredate", {"symbol": symbol, "expiryType": "ALL"}
    )
    items = as_list(dig(data, "OptionExpireDateResponse", "ExpirationDate"))
    out = []
    for item in items:
        y, m, d = (_int_or(item.get(k)) for k in ("year", "month", "day"))
        if None in (y, m, d):
            raise ApiError("an expiration date is incomplete")
        out.append(
            {
                "date": f"{y:04d}-{m:02d}-{d:02d}",
                "expiryType": item.get("expiryType"),
                "year": y,
                "month": m,
                "day": d,
            }
        )
    return Result({"symbol": symbol, "expirations": out})


def chains(
    client: Client,
    symbol: str,
    expiry: date,
    strike_near: float | None = None,
    strikes: int | None = None,
    chain_type: str = "CALLPUT",
) -> Result:
    symbol = _symbol(symbol)
    params: dict = {
        "symbol": symbol,
        "expiryYear": str(expiry.year),
        "expiryMonth": str(expiry.month),
        "expiryDay": str(expiry.day),
        "priceType": "ALL",
        "includeWeekly": "true",
        "skipAdjusted": "true",
        "chainType": chain_type,
    }
    if strike_near is not None:
        params["strikePriceNear"] = f"{strike_near:g}"
    if strikes is not None:
        params["noOfStrikes"] = str(strikes)
    data = client.get_data("/v1/market/optionchains", params)
    warnings: list[str] = []
    if data is None:
        pairs, reply = [], {}
        warnings.append("E*TRADE returned no option data for this expiry")
    else:
        reply = dig(data, "OptionChainResponse")
        if not isinstance(reply, dict):
            raise ApiError("chain reply has no OptionChainResponse")
        pairs = as_list(reply.get("OptionPair"))
    out = {
        "symbol": symbol,
        "expiry": expiry.isoformat(),
        "nearPrice": reply.get("nearPrice"),
        "quoteType": reply.get("quoteType"),
        "timeStamp": reply.get("timeStamp"),
        "pairsReturned": len(pairs),
        "pairs": pairs,
    }
    return Result(out, warnings)


# ---- transactions (paged) ---------------------------------------------


def transactions(
    client: Client,
    account: dict,
    start: date | None = None,
    end: date | None = None,
    limit: int | None = None,
) -> Result:
    path = _account_path(account, "transactions")
    params: dict = {"count": str(config.PAGE_SIZE)}
    if start:
        params["startDate"] = start.strftime("%m%d%Y")
    if end:
        params["endDate"] = end.strftime("%m%d%Y")
    items: list = []
    warnings: list[str] = []
    pages, previous, truncated = 0, None, False
    while True:
        data = client.get_data(path, params)
        pages += 1
        if data is None:
            if pages > 1:
                raise ApiError(f"transactions page {pages} returned no content")
            break  # 204 on page 1: a complete, empty result
        reply = dig(data, "TransactionListResponse")
        if not isinstance(reply, dict):
            raise ApiError("transactions reply has no TransactionListResponse")
        page_items = as_list(reply.get("Transaction"))
        items.extend(page_items)
        if limit is not None and len(items) >= limit:
            truncated = len(items) > limit or bool(reply.get("marker"))
            items = items[:limit]
            break
        marker = reply.get("marker")
        if not page_items or not marker or reply.get("moreTransactions") in (False, "false"):
            break
        if marker == previous or pages >= config.MAX_PAGES:
            raise ApiError("transactions paging did not advance")
        previous = marker
        params["marker"] = str(marker)
    if truncated:
        warnings.append(f"output cut at --max {limit}; more transactions exist")
    out = {
        "accountId": account.get("accountId"),
        "transactionCount": len(items),
        "pages": pages,
        "truncated": truncated,
        "transactions": items,
    }
    return Result(out, warnings)


# ---- chain snapshot ---------------------------------------------------


def _num(value):
    """A number or None. Never 0 for a missing value."""
    try:
        return float(value) if value is not None and value != "" else None
    except (TypeError, ValueError):
        return None


def _whole(value):
    number = _num(value)
    return int(number) if number is not None else None


def flatten_chain(symbol: str, expiry: str, chain: dict, taken_at: str, snap_date: str) -> list[dict]:
    """One row per contract (call and put) of a `chains` result."""
    stamp_time = _epoch(chain.get("timeStamp"))
    quote_time = stamp_time.astimezone(output.CT).isoformat(timespec="seconds") if stamp_time else None
    rows: list[dict] = []
    for pair in chain.get("pairs") or []:
        for side in ("Call", "Put"):
            leg = pair.get(side)
            if not isinstance(leg, dict) or not leg.get("osiKey"):
                continue
            greeks = leg.get("OptionGreeks") if isinstance(leg.get("OptionGreeks"), dict) else {}
            rows.append(
                {
                    "snap_date": snap_date,
                    "osi_key": leg["osiKey"],
                    "symbol": symbol,
                    "expiry": expiry,
                    "strike": _num(leg.get("strikePrice")),
                    "side": side.upper(),
                    "taken_at": taken_at,
                    "near_price": _num(chain.get("nearPrice")),
                    "quote_type": chain.get("quoteType"),
                    "quote_time": quote_time,
                    "bid": _num(leg.get("bid")),
                    "ask": _num(leg.get("ask")),
                    "last": _num(leg.get("lastPrice")),
                    "volume": _whole(leg.get("volume")),
                    "open_interest": _whole(leg.get("openInterest")),
                    "in_the_money": leg.get("inTheMoney"),
                    "iv": _num(greeks.get("iv")),
                    "delta": _num(greeks.get("delta")),
                    "gamma": _num(greeks.get("gamma")),
                    "theta": _num(greeks.get("theta")),
                    "vega": _num(greeks.get("vega")),
                }
            )
    return rows


def chain_snapshot(
    client: Client,
    symbols: list[str],
    expiries: int,
    max_dte: int | None,
    strikes: int | None,
    store=None,
) -> Result:
    """Read the nearest expiries of each symbol and store one row per contract per day.

    `store(rows) -> (path, written)` is called once per symbol, so a later failure keeps earlier work.
    A symbol that fails is listed in `missing`. Read only: every call is a GET.
    """
    today = tokens.now_ny().date()  # for the expiry range
    snap_date = sessions.data_date(clock.now())  # the trading day the numbers belong to
    taken_at = tokens.now_ny().isoformat(timespec="seconds")
    out_symbols: list[dict] = []
    missing: list[str] = []
    warnings: list[str] = []
    file_path, stored = None, 0
    seen: set[str] = set()
    for raw in symbols:
        symbol = _symbol(raw)
        if symbol in seen:
            continue
        seen.add(symbol)
        try:
            listed = expirations(client, symbol).data["expirations"]
            chosen = [e for e in listed if date.fromisoformat(e["date"]) >= today]
            if max_dte is not None:
                chosen = [e for e in chosen if (date.fromisoformat(e["date"]) - today).days <= max_dte]
            chosen = chosen[:expiries]
            if not chosen:
                raise ApiError("no expiry in the range asked")
            rows: list[dict] = []
            for e in chosen:
                chain = chains(client, symbol, date.fromisoformat(e["date"]), None, strikes).data
                if chain["pairsReturned"] == 0:
                    warnings.append(f"{symbol} {e['date']}: no contracts returned")
                rows.extend(flatten_chain(symbol, e["date"], chain, taken_at, snap_date.isoformat()))
        except ApiError as error:
            missing.append(symbol)
            warnings.append(f"{symbol}: {error.reason}")
            continue
        if store is not None:
            file_path, written = store(rows)
            stored += written
        out_symbols.append(
            {
                "symbol": symbol,
                "expiries": [e["date"] for e in chosen],
                "contracts": len(rows),
                "totalOpenInterest": sum(r["open_interest"] or 0 for r in rows),
                "totalVolume": sum(r["volume"] or 0 for r in rows),
                "oiMissing": sum(1 for r in rows if r["open_interest"] is None),
                "nearPrice": rows[0]["near_price"] if rows else None,
                "asOf": taken_at,
                "source": "E*TRADE optionchains",
            }
        )
    data = {
        "snapDate": snap_date.isoformat(),
        "stored": bool(store),
        "file": file_path,
        "rowsStored": stored,
        "symbols": out_symbols,
    }
    return Result(data, warnings, missing or None)
