"""Read calls and paging. Each function returns a Result.

A function returns only when the data is complete. A failed page raises, so
the command prints nothing on stdout. The one exception is `quotes`, which
reports missing symbols through `Result.missing`.
"""

import re
from dataclasses import dataclass, field
from datetime import date, datetime

from . import clock, config, output, tokens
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


def _market_hours(moment: datetime) -> bool:
    local = moment.astimezone(tokens.NY)
    minutes = local.hour * 60 + local.minute
    return local.weekday() < 5 and 9 * 60 + 30 <= minutes < 16 * 60


def quotes(client: Client, symbols: list[str]) -> Result:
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
        data = client.get_data(
            "/v1/market/quote/" + ",".join(batch),
            {"detailFlag": "ALL", "requireEarningsDate": "true"},
        )
        reply = dig(data, "QuoteResponse") or {}
        for item in as_list(reply.get("QuoteData")):
            product = item.get("Product") or {}
            found[returned_key(product)] = item
        for message in as_list(dig(reply, "Messages", "Message")):
            if isinstance(message, dict) and message.get("description"):
                warnings.append(str(message["description"]))

    market_open = _market_hours(clock.now())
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
        elif status == "INVALID" or (status != "REALTIME" and market_open):
            warnings.append(f"{label}: quoteStatus is {status}")
        out_quotes.append({"symbol": label, "quoteStatus": status, "delayed": delayed, **item})
    missing = [s for s in requested if request_key(s) not in found]
    data_out = {
        "requested": len(requested),
        "returned": len(out_quotes),
        "delayed": any_delayed,
        "quotes": out_quotes,
    }
    return Result(data_out, warnings, missing or None)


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
