"""Orders: preview, place a stored preview, list, cancel.

Hard rules (each one is also a test in tests/test_orders_gate.py):
* Equity and single-leg option orders only. One leg.
* Price type is LIMIT. It is written once, in `_PRICE_TYPE`. No command takes it.
* `place_stored_preview` is the only code that reaches the place endpoint. It takes a
  preview id and a gate token. It rebuilds nothing: the body is the request JSON that
  `preview` stored, plus the preview id.
* It refuses unless `gate_order.py` logged a matching `PLACE_AUTHORIZED` record (gate.py), or
  the step is inside a `work-order` run that `gate_order.py` authorised (work_order.py).
* A place call is sent once. It never retries. If its result is unknown, the stored
  preview is marked `unknown` and a new place is refused.
"""

import json
import random
import re
import string
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from . import api, clock, config, gate, output, previews, tokens
from .api import Result, dig
from .errors import (
    ApiError,
    ETradeError,
    LoginNeeded,
    RateLimited,
    UsageError,
)
from .http import Client, as_list

SOURCE = "etrade"

TYPES = ("EQ", "OPTN")
ACTIONS = {"EQ": ("BUY", "SELL"), "OPTN": ("BUY_OPEN", "SELL_CLOSE")}
RIGHTS = ("CALL", "PUT")
TERMS = {"DAY": "GOOD_FOR_DAY", "GTC": "GOOD_UNTIL_CANCEL"}
STATUSES = (
    "OPEN",
    "EXECUTED",
    "CANCELLED",
    "INDIVIDUAL_FILLS",
    "CANCEL_REQUESTED",
    "EXPIRED",
    "REJECTED",
)

_PRICE_TYPE = "LIMIT"  # the only price type; the one place it is written
_SESSION = "REGULAR"
_NUMBER = re.compile(r"\d+(\.\d+)?")
_ID_CHARS = string.ascii_letters + string.digits
_PREVIEW_ID = re.compile(r"[A-Za-z0-9_-]{1,40}")
_RNG = random.SystemRandom()


# ---- the order and its rules ---------------------------------------------


@dataclass(frozen=True)
class OrderSpec:
    symbol: str
    type: str  # EQ or OPTN
    action: str
    qty: int
    limit: Decimal
    term: str  # DAY or GTC
    right: str | None = None
    strike: Decimal | None = None
    expiry: date | None = None


def _decimals(value: Decimal) -> int:
    exponent = value.normalize().as_tuple().exponent
    return -exponent if exponent < 0 else 0


def parse_price(text, what: str, max_decimals: int) -> Decimal:
    """A positive plain decimal number with at most `max_decimals` decimals."""
    if isinstance(text, Decimal):
        value = text
    else:
        text = str(text).strip()
        if not _NUMBER.fullmatch(text):
            raise UsageError(f"{what} must be a plain positive number")
        try:
            value = Decimal(text)
        except InvalidOperation:
            raise UsageError(f"{what} must be a plain positive number") from None
    if value <= 0:
        raise UsageError(f"{what} must be above 0")
    if _decimals(value) > max_decimals:
        raise UsageError(f"{what} has more than {max_decimals} decimals")
    return value


def make_spec(
    *,
    symbol,
    type,
    action,
    qty,
    limit,
    term,
    right=None,
    strike=None,
    expiry=None,
) -> OrderSpec:
    """Check every order rule. Raise UsageError on the first break. No network."""
    if type not in TYPES:
        raise UsageError("--type takes EQ or OPTN")
    symbol = api._symbol(symbol)  # noqa: SLF001 - one shared symbol rule
    if action not in ACTIONS[type]:
        raise UsageError(f"--action for {type} takes {' or '.join(ACTIONS[type])}")
    if term not in TERMS:
        raise UsageError("--term takes DAY or GTC")
    if isinstance(qty, bool) or not isinstance(qty, int):
        raise UsageError("--qty must be a whole number")
    cap = config.MAX_ORDER_QTY[type]
    if not 1 <= qty <= cap:
        raise UsageError(f"--qty for {type} must be from 1 to {cap}")
    limit = parse_price(limit, "--limit", config.ORDER_MAX_DECIMALS[type])
    if type == "EQ":
        if right is not None or strike is not None or expiry is not None:
            raise UsageError("--right, --strike and --expiry are for OPTN only")
    else:
        if right is None or strike is None or expiry is None:
            raise UsageError("OPTN needs --right, --strike and --expiry")
        if right not in RIGHTS:
            raise UsageError("--right takes CALL or PUT")
        strike = parse_price(strike, "--strike", 3)
        if not isinstance(expiry, date):
            raise UsageError("--expiry must be a date")
    return OrderSpec(symbol, type, action, qty, limit, term, right, strike, expiry)


def new_client_order_id() -> str:
    """At most 20 characters, letters and digits only. Time part + random part."""
    stamp = int(clock.now().timestamp())
    digits, head = string.digits + string.ascii_lowercase, ""
    while stamp:
        stamp, rest = divmod(stamp, 36)
        head = digits[rest] + head
    head = head[-7:]
    tail = "".join(_RNG.choice(_ID_CHARS) for _ in range(20 - len(head)))
    return head + tail


def build_order_request(spec: OrderSpec, client_order_id: str) -> dict:
    """The inner request of a preview (and of the later place): no wrapper, no PreviewIds."""
    product: dict = {"securityType": spec.type, "symbol": spec.symbol}
    if spec.type == "OPTN":
        product.update(
            callPut=spec.right,
            expiryYear=spec.expiry.year,
            expiryMonth=spec.expiry.month,
            expiryDay=spec.expiry.day,
            strikePrice=float(spec.strike),
        )
    instrument = {
        "Product": product,
        "orderAction": spec.action,
        "quantityType": "QUANTITY",
        "quantity": spec.qty,
    }
    order = {
        "allOrNone": False,
        "priceType": _PRICE_TYPE,
        "limitPrice": float(spec.limit),
        "orderTerm": TERMS[spec.term],
        "marketSession": _SESSION,
        "Instrument": [instrument],
    }
    return {"orderType": spec.type, "clientOrderId": client_order_id, "Order": [order]}


# ---- reading E*TRADE replies ----------------------------------------------


def _dec(value) -> Decimal | None:
    try:
        return Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        return None


def _num(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _iso_ms(value) -> str | None:
    """E*TRADE time in epoch milliseconds, as an ISO time in New York."""
    try:
        return datetime.fromtimestamp(int(value) / 1000, tokens.NY).isoformat(timespec="seconds")
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _number_block(value, as_of: str):
    number = _num(value)
    if number is None:
        return None
    return {"value": number, "source": SOURCE, "asOf": as_of}


def _messages(*nodes) -> list[dict]:
    """Every Message in the given reply nodes: code, type, description. Nothing is dropped."""
    found: list[dict] = []
    for node in nodes:
        if not isinstance(node, dict):
            continue
        for key, value in node.items():
            if key.lower() not in ("messagelist", "messages", "message"):
                continue
            if key.lower() != "message" and isinstance(value, dict):
                value = value.get("Message")
            for item in as_list(value):
                if isinstance(item, dict):
                    row = {
                        "code": item.get("code"),
                        "type": item.get("type"),
                        "description": item.get("description"),
                    }
                    if row not in found:
                        found.append(row)
    return found


def _message_warnings(messages: list[dict]) -> list[str]:
    return [
        f"E*TRADE {m.get('type') or 'message'} {m.get('code')}: {m.get('description')}"
        for m in messages
    ]


def _same_number(left, right) -> bool:
    a, b = _dec(left), _dec(right)
    return a is not None and b is not None and a == b


def echo_problems(sent: dict, echo_order) -> list[str]:
    """Compare the order E*TRADE echoes with the request. Return what differs.

    A field that E*TRADE leaves out counts as a difference.
    """
    problems: list[str] = []
    order = sent["Order"][0]
    instrument = order["Instrument"][0]
    product = instrument["Product"]
    echoes = as_list(echo_order)
    if len(echoes) != 1 or not isinstance(echoes[0], dict):
        return ["the reply does not hold exactly one order"]
    got = echoes[0]
    legs = as_list(got.get("Instrument"))
    if len(legs) != 1 or not isinstance(legs[0], dict):
        return ["the reply does not hold exactly one leg"]
    leg = legs[0]
    got_product = leg.get("Product") if isinstance(leg.get("Product"), dict) else {}

    def check(name, ok):
        if not ok:
            problems.append(name)

    check("priceType", got.get("priceType") == _PRICE_TYPE)
    check("limitPrice", _same_number(got.get("limitPrice"), order["limitPrice"]))
    check("orderTerm", got.get("orderTerm") == order["orderTerm"])
    if got.get("marketSession") not in (None, order["marketSession"]):
        problems.append("marketSession")
    check("orderAction", leg.get("orderAction") == instrument["orderAction"])
    check("quantity", _same_number(leg.get("quantity"), instrument["quantity"]))
    check("symbol", str(got_product.get("symbol", "")).upper() == product["symbol"])
    if got_product.get("securityType") not in (None, product["securityType"]):
        problems.append("securityType")
    if product["securityType"] == "OPTN":
        check("callPut", str(got_product.get("callPut", "")).upper() == product["callPut"])
        check("strikePrice", _same_number(got_product.get("strikePrice"), product["strikePrice"]))
        for name in ("expiryYear", "expiryMonth", "expiryDay"):
            check(name, _same_number(got_product.get(name), product[name]))
    return problems


def describe_order(sent: dict) -> dict:
    """The order block for the output, built from a request that passed the echo check."""
    order = sent["Order"][0]
    instrument = order["Instrument"][0]
    product = instrument["Product"]
    expiry = None
    if product["securityType"] == "OPTN":
        expiry = f"{product['expiryYear']:04d}-{product['expiryMonth']:02d}-{product['expiryDay']:02d}"
    terms = {v: k for k, v in TERMS.items()}
    return {
        "symbol": product["symbol"],
        "type": product["securityType"],
        "right": product.get("callPut"),
        "strike": product.get("strikePrice"),
        "expiry": expiry,
        "action": instrument["orderAction"],
        "quantity": instrument["quantity"],
        "limitPrice": order["limitPrice"],
        "priceType": order["priceType"],
        "term": terms[order["orderTerm"]],
    }


def _to_wire_id(preview_id: str):
    return int(preview_id) if preview_id.isdigit() else preview_id


def _first(items, key):
    for item in as_list(items):
        if isinstance(item, dict) and item.get(key) not in (None, ""):
            return item[key]
    return None


# ---- preview --------------------------------------------------------------


def verify_option_exists(client: Client, spec: OrderSpec) -> None:
    """The expiry must be listed and the strike must be in its chain. Else a usage error."""
    expiries = {e["date"] for e in api.expirations(client, spec.symbol).data["expirations"]}
    if spec.expiry.isoformat() not in expiries:
        raise UsageError(f"{spec.symbol} has no option expiry on {spec.expiry.isoformat()}")
    chain = api.chains(
        client,
        spec.symbol,
        spec.expiry,
        strike_near=float(spec.strike),
        strikes=config.ORDER_CHAIN_STRIKES,
        chain_type=spec.right,
    ).data
    side = "Call" if spec.right == "CALL" else "Put"
    strikes = sorted(
        {
            s
            for pair in chain["pairs"]
            if isinstance(pair, dict) and isinstance(pair.get(side), dict)
            for s in [_num(pair[side].get("strikePrice"))]
            if s is not None
        }
    )
    if float(spec.strike) not in strikes:
        near = ", ".join(f"{s:g}" for s in strikes[:7]) or "none"
        raise UsageError(
            f"strike {float(spec.strike):g} is not in the {spec.symbol} {spec.expiry.isoformat()} "
            f"{spec.right} chain (strikes near it: {near})"
        )


def preview(client: Client, account: dict, spec: OrderSpec, *, verify_contract: bool = True) -> Result:
    """Ask E*TRADE to preview one order and store the answer. This places nothing.

    `verify_contract=False`: the caller already checked that the option exists (work_order.py).
    """
    if spec.type == "OPTN" and verify_contract:
        verify_option_exists(client, spec)
    client_order_id = new_client_order_id()
    request = build_order_request(spec, client_order_id)
    started = clock.now()  # the preview life starts before the call, never after
    data = client.send_json(
        "POST",
        api._account_path(account, "orders/preview"),  # noqa: SLF001
        {"PreviewOrderRequest": request},
        retry=True,
    )
    reply = dig(data, "PreviewOrderResponse")
    if not isinstance(reply, dict):
        raise ApiError("preview reply has no PreviewOrderResponse")
    problems = echo_problems(request, reply.get("Order"))
    if problems:
        raise ApiError("preview echo does not match the request: " + ", ".join(problems))
    preview_id = _first(reply.get("PreviewIds"), "previewId")
    if preview_id is None:
        raise ApiError("preview reply has no previewId")
    preview_id = str(preview_id)
    if not _PREVIEW_ID.fullmatch(preview_id):
        raise ApiError("preview id has characters that are not allowed")

    masked = output.mask_id(account.get("accountId"))
    previews.save(preview_id, client_order_id, account["accountIdKey"], masked, request, started)
    saved = previews.get(preview_id)

    got = as_list(reply.get("Order"))[0]
    as_of = _iso_ms(reply.get("previewTime")) or output.as_of()
    messages = _messages(reply, got)
    estimate = {
        "total": _number_block(got.get("estimatedTotalAmount"), as_of),
        "commission": _number_block(got.get("estimatedCommission"), as_of),
        "totalOrderValue": _number_block(
            reply.get("totalOrderValue", got.get("orderValue")), as_of
        ),
    }
    total_commission = reply.get("totalCommission", got.get("totalCommission"))
    if total_commission is not None:
        estimate["totalCommission"] = _number_block(total_commission, as_of)
    out = {
        "previewId": preview_id,
        "previewCreatedAt": saved.created_at.astimezone(tokens.NY).isoformat(timespec="seconds"),
        "expiresAt": previews.expires_at(saved).astimezone(tokens.NY).isoformat(timespec="seconds"),
        "clientOrderId": client_order_id,
        "account": masked,
        "order": describe_order(request),
        "estimate": estimate,
        "messages": messages,
        "placeCommand": f"scripts/gate_order.py (same order, no --dry-run); preview {preview_id} is placed only with a gate token",
        "source": SOURCE,
        "asOf": as_of,
    }
    warnings = _message_warnings(messages)
    missing = [k for k in ("total", "commission") if estimate[k] is None]
    warnings += [f"estimate {k} is missing in the E*TRADE reply" for k in missing]
    return Result(out, warnings)


# ---- place a stored preview -----------------------------------------------


def _is_expired_reply(error: ApiError) -> bool:
    text = (error.api_message or "").lower()
    return "preview" in text and any(w in text for w in ("expire", "invalid", "not found"))


def _unknown_error(error: ETradeError, note: str) -> ETradeError:
    """The same error class, with the reason that tells the caller to check the orders."""
    try:
        return type(error)(f"{note} ({error.reason})")
    except TypeError:
        return ApiError(note)


STORED_INVALID = "stored preview failed validation; re-preview"
_CLIENT_ORDER_ID = re.compile(r"[A-Za-z0-9]{1,20}")


def _stored_request_is_valid(record: previews.Record) -> bool:
    """True only if the stored request is exactly what `preview` writes for a valid order.

    It reads the order back from the stored JSON, runs the same validators as `preview`
    (`make_spec`), rebuilds the request with the same builder and demands the same JSON.
    It also checks the client order id and the SHA-256 saved at preview time.
    """
    try:
        request = record.request
        if previews.request_hash(request) != record.request_sha256:
            return False
        if not _CLIENT_ORDER_ID.fullmatch(str(request.get("clientOrderId", ""))):
            return False
        if request["clientOrderId"] != record.client_order_id:
            return False
        if set(request) != {"orderType", "clientOrderId", "Order"}:  # also bars PreviewIds
            return False
        (order,) = request["Order"]
        (leg,) = order["Instrument"]
        product = leg["Product"]
        terms = {v: k for k, v in TERMS.items()}
        option = {}
        if request["orderType"] == "OPTN":
            option = {
                "right": product["callPut"],
                "strike": Decimal(str(product["strikePrice"])),
                "expiry": date(product["expiryYear"], product["expiryMonth"], product["expiryDay"]),
            }
        spec = make_spec(
            symbol=product["symbol"],
            type=request["orderType"],
            action=leg["orderAction"],
            qty=leg["quantity"],
            limit=Decimal(str(order["limitPrice"])),
            term=terms[order["orderTerm"]],
            **option,
        )
        rebuilt = build_order_request(spec, record.client_order_id)
        return json.dumps(rebuilt, sort_keys=True) == json.dumps(request, sort_keys=True)
    except Exception:  # any odd shape is a failed validation
        return False


def _refuse_stored(record: previews.Record) -> None:
    if not _stored_request_is_valid(record):
        previews.set_status(record.preview_id, previews.FAILED)
        raise ApiError(STORED_INVALID)


def place_stored_preview(client: Client, preview_id: str, gate_token: str | None, authorize=None) -> Result:
    """Place the order of one stored, unused, fresh preview. Sent once, never retried.

    `gate_token` is the one-use token that scripts/gate_order.py logged for this preview.
    Without a matching gate record the call is refused before any network call (see gate.py).

    `authorize(preview_id, request)` replaces that check for one step of a work-order run. The
    run checked and claimed its own gate token (work_order.py); the callable raises on a step
    outside that order. The `place` command cannot set it.
    """
    if not _PREVIEW_ID.fullmatch(preview_id or ""):
        raise UsageError("--preview-id has characters that are not allowed")
    checked = previews.check(preview_id)
    _refuse_stored(checked)  # an invalid stored preview is marked failed, token or not
    if authorize is None:
        gate.verify_place(preview_id, checked.request, gate_token)  # no gate_order record: refused here
    else:
        authorize(preview_id, checked.request)
    tokens.require_live()  # a dead token must not burn the preview
    record = previews.claim(preview_id)  # unused -> placing, atomic
    _refuse_stored(record)  # the row that will be sent, as claimed
    output.register_accounts([{"accountIdKey": record.account_key}])
    body = {
        "PlaceOrderRequest": {
            **record.request,
            "PreviewIds": [{"previewId": _to_wire_id(record.preview_id)}],
        }
    }
    path = f"/v1/accounts/{record.account_key}/orders/place"
    try:
        data = client.send_json("POST", path, body, retry=False)
    except (LoginNeeded, RateLimited) as error:  # E*TRADE refused before it acted
        previews.set_status(preview_id, previews.FAILED)
        raise error
    except ApiError as error:
        if error.ambiguous:
            previews.set_status(preview_id, previews.UNKNOWN)
            raise _unknown_error(error, previews.STATE_UNKNOWN_REASON) from None
        if _is_expired_reply(error):
            previews.set_status(preview_id, previews.EXPIRED)
            raise UsageError("preview expired, re-preview") from None
        previews.set_status(preview_id, previews.FAILED)
        raise
    except BaseException as error:  # network, timeout, deadline, anything unexpected
        previews.set_status(preview_id, previews.UNKNOWN)
        if isinstance(error, ETradeError):
            raise _unknown_error(error, previews.STATE_UNKNOWN_REASON) from None
        raise

    reply = dig(data, "PlaceOrderResponse")
    order_id = _first(reply.get("OrderIds"), "orderId") if isinstance(reply, dict) else None
    if order_id is None:
        previews.set_status(preview_id, previews.UNKNOWN)
        raise ApiError("place reply has no orderId; " + previews.STATE_UNKNOWN_REASON)
    problems = echo_problems(record.request, reply.get("Order"))
    placed_at = _iso_ms(reply.get("placedTime"))
    messages = _messages(reply, *as_list(reply.get("Order")))
    masked = record.account_masked
    if problems:
        previews.set_status(preview_id, previews.PLACED_MISMATCH, str(order_id))
        error = ApiError(
            f"ORDER PLACED (orderId {order_id}) but the E*TRADE echo does not match the preview: "
            + ", ".join(problems)
            + ". Check it with `woden-etrade orders`."
        )
        error.extra = {"orderId": order_id, "previewId": preview_id, "account": masked}
        raise error
    previews.set_status(preview_id, previews.PLACED, str(order_id))
    out = {
        "orderId": order_id,
        "previewId": preview_id,
        "placedTime": placed_at,
        "account": masked,
        "order": describe_order(record.request),
        "messages": messages,
        "clientOrderId": record.client_order_id,
        "source": SOURCE,
        "asOf": placed_at or output.as_of(),
    }
    return Result(out, _message_warnings(messages))


# ---- list orders ------------------------------------------------------------


def _order_rows(order: dict, as_of: str) -> list[dict]:
    rows = []
    for detail in as_list(order.get("OrderDetail")):
        if not isinstance(detail, dict):
            continue
        legs = [i for i in as_list(detail.get("Instrument")) if isinstance(i, dict)]
        for index, leg in enumerate(legs or [{}]):
            product = leg.get("Product") if isinstance(leg.get("Product"), dict) else {}
            expiry = None
            if all(product.get(k) is not None for k in ("expiryYear", "expiryMonth", "expiryDay")):
                try:
                    expiry = "{:04d}-{:02d}-{:02d}".format(
                        int(product["expiryYear"]), int(product["expiryMonth"]), int(product["expiryDay"])
                    )
                except (TypeError, ValueError):
                    expiry = None
            rows.append(
                {
                    "orderId": order.get("orderId"),
                    "status": detail.get("status"),
                    "placedTime": _iso_ms(detail.get("placedTime")),
                    "executedTime": _iso_ms(detail.get("executedTime")),
                    "symbol": product.get("symbol"),
                    "type": product.get("securityType"),
                    "right": product.get("callPut"),
                    "strike": _num(product.get("strikePrice")),
                    "expiry": expiry,
                    "action": leg.get("orderAction"),
                    "quantity": {
                        "ordered": leg.get("orderedQuantity"),
                        "filled": leg.get("filledQuantity"),
                    },
                    "limitPrice": _num(detail.get("limitPrice")),
                    "priceType": detail.get("priceType"),
                    "averageExecutionPrice": _num(leg.get("averageExecutionPrice")),
                    "term": detail.get("orderTerm"),
                    "leg": index + 1,
                    "legs": len(legs) or 1,
                    "source": SOURCE,
                    "asOf": as_of,
                }
            )
    return rows


def list_orders(
    client: Client,
    account: dict,
    status: str | None = None,
    start: date | None = None,
    end: date | None = None,
    symbol: str | None = None,
) -> Result:
    path = api._account_path(account, "orders")  # noqa: SLF001
    params: dict = {"count": str(config.PAGE_SIZE)}
    if status:
        params["status"] = status
    if start and end:
        params["fromDate"] = start.strftime("%m%d%Y")
        params["toDate"] = end.strftime("%m%d%Y")
    if symbol:
        params["symbol"] = api._symbol(symbol)  # noqa: SLF001
    rows: list[dict] = []
    pages, previous = 0, None
    as_of = output.as_of()
    while True:
        data = client.get_data(path, params)
        pages += 1
        if data is None:
            if pages > 1:
                raise ApiError(f"orders page {pages} returned no content")
            break  # 204 on page 1: a complete, empty result
        reply = dig(data, "OrdersResponse")
        if not isinstance(reply, dict):
            raise ApiError("orders reply has no OrdersResponse")
        page_orders = [o for o in as_list(reply.get("Order")) if isinstance(o, dict)]
        for order in page_orders:
            rows.extend(_order_rows(order, as_of))
        marker = reply.get("marker")
        if not page_orders or not marker:
            break
        if marker == previous or pages >= config.MAX_PAGES:
            raise ApiError("orders paging did not advance")
        previous = marker
        params["marker"] = str(marker)
    out = {
        "accountId": account.get("accountId"),
        "orderCount": len({r["orderId"] for r in rows}),
        "rowCount": len(rows),
        "pages": pages,
        "orders": rows,
    }
    return Result(out)


# ---- cancel -----------------------------------------------------------------


def cancel_order(client: Client, account: dict, order_id: int) -> Result:
    """Cancel one order. Sent once, never retried."""
    if isinstance(order_id, bool) or not isinstance(order_id, int) or order_id <= 0:
        raise UsageError("--order-id must be a whole number above 0")
    unknown = "cancel state unknown: run `woden-etrade orders` to see the order status"
    try:
        data = client.send_json(
            "PUT",
            api._account_path(account, "orders/cancel"),  # noqa: SLF001
            {"CancelOrderRequest": {"orderId": order_id}},
            retry=False,
        )
    except (LoginNeeded, RateLimited):
        raise
    except ApiError as error:
        if error.ambiguous:
            raise _unknown_error(error, unknown) from None
        raise
    except ETradeError as error:  # network, timeout, deadline, unavailable
        raise _unknown_error(error, unknown) from None
    reply = dig(data, "CancelOrderResponse")
    if not isinstance(reply, dict):
        raise ApiError("cancel reply has no CancelOrderResponse; " + unknown)
    if str(reply.get("orderId")) != str(order_id):
        raise ApiError("cancel reply names a different order; " + unknown)
    messages = _messages(reply)
    cancelled_at = _iso_ms(reply.get("cancelTime"))
    out = {
        "orderId": order_id,
        "cancelTime": cancelled_at,
        "account": output.mask_id(account.get("accountId")),
        "messages": messages,
        "source": SOURCE,
        "asOf": cancelled_at or output.as_of(),
    }
    return Result(out, _message_warnings(messages))
