"""work-order: one step that reads the live quote and places, then keeps the limit right.

Owner, 2026-11-24 23:47 CT (fleet/decisions.md): check bid and ask in the same step as the
order, aim cheaper, never pay extra, adjust while it rests.

Price rules (BUY; a SELL mirrors each one):
* The limit is never above the mid and never the ask.
* Bid and ask one tick apart: the order rests at the bid.
* Wider: the first third of the window rests one tick under the mid, then at the mid.
* The limit is never above the owner's worst price (--max-price).
* The bid moves above --max-price: the work ends.
* Our own order never moves our mid. A quoted bid at one of our own limits is read as the bid
  that stood before that order. Without this, each new order raises the mid and the next one
  follows it up toward the ask.

Safety rules:
* One order rests at a time. A new order is sent only after the old one reads as final.
  Its quantity is what was asked minus every fill. So fills never pass the asked quantity.
* An unclear result (place, cancel or status) ends the work. Nothing more is sent.
* A live run needs a one-use token that scripts/gate_order.py logged (the owner approval
  check). Each place goes through the `place` handler and its stored-preview checks.
"""

import hashlib
import hmac
import sqlite3
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import date
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal, InvalidOperation

from . import api, clock, config, gate, orders, output, previews, tokens
from .errors import (
    ApiError,
    ETradeError,
    NetworkError,
    RateLimited,
    Unavailable,
    UsageError,
)

BUY, SELL = "BUY", "SELL"
SIDES = (BUY, SELL)
_OPTION_ACTIONS = {BUY: "BUY_OPEN", SELL: "SELL_CLOSE"}

AUTHORIZED = "WORK_AUTHORIZED"  # the gate record that allows one live run
AUTH_MAX_AGE = 120.0  # seconds between the gate record and the start of the run
HOW = "use scripts/gate_order.py (it checks the owner approval, then runs work-order)"

DEFAULT_SECONDS = 60.0
MAX_SECONDS = 600.0
EXTRA_SECONDS = 90.0  # command deadline = --max-seconds + this (final cancel included)
INTERVAL = 2.5  # seconds between two checks of a resting order
UNDER_MID_SHARE = 1 / 3  # share of the window that rests one tick under the mid
QUOTE_MAX_AGE = 120.0
MISSES_BEFORE_CANCEL = 2  # checks with no usable quote before the resting order is cancelled
SETTLE_TRIES = 10  # status reads that wait for a cancel to become final
SETTLE_WAIT = 0.5
FINAL = frozenset(("EXECUTED", "CANCELLED", "REJECTED", "EXPIRED"))

_TRANSIENT = (NetworkError, RateLimited, Unavailable, ApiError)  # a read that can work next time


# ---- the job --------------------------------------------------------------


@dataclass(frozen=True)
class Job:
    spec: orders.OrderSpec  # spec.limit is the owner's worst price
    side: str
    max_seconds: float
    leave_open: bool

    @property
    def bound(self) -> Decimal:
        return self.spec.limit


def make_job(
    *,
    symbol,
    type,
    side,
    qty,
    max_price=None,
    min_price=None,
    term="DAY",
    right=None,
    strike=None,
    expiry=None,
    max_seconds=DEFAULT_SECONDS,
    leave_open=False,
) -> Job:
    """Check every rule of one work-order. No network."""
    if side not in SIDES:
        raise UsageError("--side takes BUY or SELL")
    if side == BUY and (max_price is None or min_price is not None):
        raise UsageError("a BUY takes --max-price (the most you pay), not --min-price")
    if side == SELL and (min_price is None or max_price is not None):
        raise UsageError("a SELL takes --min-price (the least you take), not --max-price")
    if not 0 < max_seconds <= MAX_SECONDS:
        raise UsageError(f"--max-seconds takes a number above 0 and up to {MAX_SECONDS:g}")
    name = "--max-price" if side == BUY else "--min-price"
    bound = orders.parse_price(
        max_price if side == BUY else min_price, name, config.ORDER_MAX_DECIMALS.get(type, 2)
    )
    spec = orders.make_spec(
        symbol=symbol,
        type=type,
        action=side if type == "EQ" else _OPTION_ACTIONS[side],
        qty=qty,
        limit=bound,
        term=term,
        right=right,
        strike=strike,
        expiry=expiry,
    )
    return Job(spec, side, float(max_seconds), bool(leave_open))


# ---- the owner gate -------------------------------------------------------


def _same(a, b) -> bool:
    try:
        return Decimal(str(a)) == Decimal(str(b))
    except (InvalidOperation, ValueError):
        return False


def _covers(record: dict, job: Job, last4: str) -> bool:
    """True when the gate record is for this order, and the run's worst price is not looser."""
    spec = job.spec
    if (
        str(record.get("account", "")) != str(last4)
        or str(record.get("symbol", "")).upper() != spec.symbol
        or record.get("type") != spec.type
        or record.get("action") != spec.action
        or record.get("term") != spec.term
        or not _same(record.get("qty"), spec.qty)
    ):
        return False
    if spec.type == "OPTN" and not (
        record.get("right") == spec.right
        and _same(record.get("strike"), spec.strike)
        and record.get("expiry") == spec.expiry.isoformat()
    ):
        return False
    try:
        allowed = Decimal(str(record.get("limit")))
    except (InvalidOperation, ValueError):
        return False
    return job.bound <= allowed if job.side == BUY else job.bound >= allowed


def verify_authorization(job: Job, last4: str, token: str | None) -> None:
    """Raise UsageError unless gate_order logged a fresh record for this order and token."""
    if not token:
        raise UsageError(f"work-order refused: no gate token (or use --dry-run). {HOW}")
    now = clock.now().timestamp()
    for row in reversed(list(gate._records(gate.log_path()))):  # noqa: SLF001 - one log reader
        if row.get("gate") != "order" or row.get("result") != AUTHORIZED:
            continue
        if not hmac.compare_digest(str(row.get("work_token", "")).encode(), str(token).encode()):
            continue
        try:
            age = now - float(row.get("epoch"))
        except (TypeError, ValueError):
            continue
        if age > AUTH_MAX_AGE or age < -30:
            raise UsageError(f"work-order refused: the gate record is {age:.0f} s old; run gate_order again")
        if not _covers(row.get("order") or {}, job, last4):
            raise UsageError("work-order refused: the gate record is for a different order")
        return
    raise UsageError(f"work-order refused: no gate_order record for this token. {HOW}")


def claim_token(token: str) -> None:
    """One token, one run. The second claim is refused."""
    path = previews.db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(token.encode()).hexdigest()
    with closing(sqlite3.connect(path, timeout=10)) as conn, conn:
        conn.execute("CREATE TABLE IF NOT EXISTS work_tokens (sha256 TEXT PRIMARY KEY, used_at TEXT)")
        try:
            conn.execute("INSERT INTO work_tokens VALUES (?, ?)", (digest, clock.now().isoformat()))
        except sqlite3.IntegrityError:
            raise UsageError("work-order refused: this gate token was already used") from None


def check_step(job: Job, request: dict) -> None:
    """The stored preview of one step must stay inside the authorised order."""
    try:
        (order,) = request["Order"]
        (leg,) = order["Instrument"]
        product = leg["Product"]
        spec = job.spec
        limit = Decimal(str(order["limitPrice"]))
        inside = (
            product["symbol"] == spec.symbol
            and request["orderType"] == spec.type
            and leg["orderAction"] == spec.action
            and order["orderTerm"] == orders.TERMS[spec.term]
            and 1 <= leg["quantity"] <= spec.qty
            and (limit <= job.bound if job.side == BUY else limit >= job.bound)
        )
        if inside and spec.type == "OPTN":
            expiry = date(product["expiryYear"], product["expiryMonth"], product["expiryDay"])
            inside = (
                product["callPut"] == spec.right
                and _same(product["strikePrice"], spec.strike)
                and expiry == spec.expiry
            )
    except (KeyError, TypeError, ValueError, InvalidOperation):
        inside = False
    if not inside:
        raise UsageError("place refused: this step is outside the order that gate_order authorised")


# ---- prices ---------------------------------------------------------------


def tick_for(type_: str, bid: Decimal, ask: Decimal) -> Decimal:
    """The price step. Options quoted on a coarser grid keep that grid (always a valid price)."""
    mid = (bid + ask) / 2
    if type_ == "EQ":
        return Decimal("0.01") if mid >= 1 else Decimal("0.0001")
    high = mid >= 3
    base = Decimal("0.05") if high else Decimal("0.01")
    for coarse in ((Decimal("0.10"),) if high else ()) + (Decimal("0.05"),):
        if bid % coarse == 0 and ask % coarse == 0:
            return max(base, coarse)
    return base


def _on_grid(value: Decimal, tick: Decimal, rounding) -> Decimal:
    return ((value / tick).to_integral_value(rounding=rounding) * tick).quantize(tick)


def limit_price(side: str, bid: Decimal, ask: Decimal, bound: Decimal, type_: str, under: bool) -> Decimal:
    """The limit for one quote. `under` = one tick better than the mid. Needs 0 < bid < ask."""
    tick = tick_for(type_, bid, ask)
    mid = (bid + ask) / 2
    if side == BUY:
        if ask - bid <= tick:
            price = _on_grid(bid, tick, ROUND_FLOOR)
        else:
            price = _on_grid(mid - tick if under else mid, tick, ROUND_FLOOR)
            price = max(price, _on_grid(bid, tick, ROUND_FLOOR))
        return min(price, _on_grid(bound, tick, ROUND_FLOOR))
    if ask - bid <= tick:
        price = _on_grid(ask, tick, ROUND_CEILING)
    else:
        price = _on_grid(mid + tick if under else mid, tick, ROUND_CEILING)
        price = min(price, _on_grid(ask, tick, ROUND_CEILING))
    return max(price, _on_grid(bound, tick, ROUND_CEILING))


def _max_age(type_: str) -> float | None:
    return QUOTE_MAX_AGE if type_ == "EQ" else None


def past_bound(side: str, bid: Decimal, ask: Decimal, bound: Decimal) -> bool:
    """The whole market is on the wrong side of the owner's worst price."""
    return bid > bound if side == BUY else ask < bound


@dataclass(frozen=True)
class Quote:
    bid: Decimal | None
    ask: Decimal | None
    status: str | None = None
    age: float | None = None


def quote_problem(quote: Quote, live: bool = True, max_age: float | None = QUOTE_MAX_AGE) -> str | None:
    """Why this quote cannot price an order. `live=False` skips the real-time checks (dry run).

    `max_age=None` skips the age check: an option quote carries the time of its last change.
    """
    if quote.bid is None or quote.ask is None:
        return "no bid and ask in the quote"
    if quote.bid <= 0 or quote.ask <= 0:
        return "no two-sided quote"
    if quote.ask <= quote.bid:
        return "bid and ask are locked or crossed"
    if live:
        if quote.status not in api.LIVE_STATUSES:
            return f"quote status is {quote.status}, not real time"
        if max_age is not None and (quote.age is None or not -30 <= quote.age <= max_age):
            return "quote is stale or has no time"
    return None


# ---- the E*TRADE side -----------------------------------------------------


class PlaceUnknown(Exception):
    """A place call whose result is not known. An order may exist."""


class PlacedWrong(Exception):
    """An order was placed but E*TRADE echoed something else. Cancel it."""

    def __init__(self, order_id, reason: str):
        super().__init__(reason)
        self.order_id = order_id


class Unsettled(Exception):
    """An order did not read as final. Nothing more may be sent."""


@dataclass(frozen=True)
class OrderState:
    status: str
    final: bool
    filled: int | None  # None = E*TRADE did not say
    price: float | None  # average fill price


def _decimal(value) -> Decimal | None:
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return number if number.is_finite() else None


def _whole(value) -> int | None:
    number = _decimal(value)
    return None if number is None else int(number)


def read_state(rows: list[dict]) -> OrderState | None:
    """One order's state from its `orders` rows. None when it is not listed."""
    if not rows:
        return None
    statuses = {str(r.get("status") or "").upper() for r in rows}
    ordered = max((_whole(r["quantity"].get("ordered")) or 0 for r in rows), default=0)
    parts = [(_whole(r["quantity"].get("filled")), r.get("averageExecutionPrice")) for r in rows]
    known = [q for q, _ in parts if q is not None]
    if statuses == {"EXECUTED"}:
        filled = ordered or sum(known) or None
    elif known:
        filled = min(sum(known), ordered) if ordered else sum(known)
    else:
        filled = None
    priced = [(q, p) for q, p in parts if q and p]
    shares = sum(q for q, _ in priced)
    price = round(sum(q * p for q, p in priced) / shares, 4) if shares else None
    if price is None and filled:
        price = next((p for _, p in parts if p), None)
    final = statuses <= FINAL or bool(ordered and filled is not None and filled >= ordered)
    return OrderState("/".join(sorted(statuses)), final, filled, price)


class EtradeBroker:
    """quote / place / status / cancel for one job. `send(preview_id, check)` places a preview."""

    def __init__(self, client, account: dict, job: Job, send=None):
        self.client, self.account, self.job, self.send = client, account, job, send

    def quote(self) -> Quote:
        spec = self.job.spec
        key = spec.symbol
        if spec.type == "OPTN":
            e = spec.expiry
            key = f"{spec.symbol}:{e.year}:{e.month}:{e.day}:{spec.right}:{float(spec.strike):g}"
        rows = api.quotes(self.client, [key]).data["quotes"]
        if not rows:
            return Quote(None, None)
        row = rows[0]
        block = row.get("All") or {}
        try:
            age = clock.now().timestamp() - float(row.get("dateTimeUTC"))
        except (TypeError, ValueError):
            age = None
        status = "DELAYED" if row.get("delayed") else row.get("quoteStatus")
        return Quote(_decimal(block.get("bid")), _decimal(block.get("ask")), status, age)

    def preview(self, limit: Decimal, qty: int) -> dict:
        spec = replace(self.job.spec, limit=limit, qty=qty)
        # the contract was checked once at the start: no chain read on each re-price
        return orders.preview(self.client, self.account, spec, verify_contract=False).data

    def place(self, limit: Decimal, qty: int):
        preview_id = self.preview(limit, qty)["previewId"]
        try:
            result = self.send(preview_id, lambda _pid, request: check_step(self.job, request))
        except Exception as error:
            extra = getattr(error, "extra", {})
            if extra.get("orderId"):
                raise PlacedWrong(extra["orderId"], str(error)) from None
            record = previews.get(preview_id)
            if record and record.status in (previews.PLACING, previews.UNKNOWN):
                raise PlaceUnknown(getattr(error, "reason", type(error).__name__)) from None
            raise
        return result.data["orderId"]

    def status(self, order_id) -> OrderState | None:
        today = clock.now().astimezone(tokens.NY).date()
        rows = orders.list_orders(
            self.client, self.account, None, today, today, self.job.spec.symbol
        ).data["orders"]
        return read_state([r for r in rows if str(r.get("orderId")) == str(order_id)])

    def cancel(self, order_id) -> None:
        orders.cancel_order(self.client, self.account, int(order_id))


# ---- the work loop --------------------------------------------------------


@dataclass
class _Resting:
    order_id: object
    qty: int
    limit: Decimal
    filled: int = 0
    price: float | None = None


def _clock_text() -> str:
    return clock.now().astimezone(output.CT).strftime("%H:%M:%S")


def _num(value):
    return None if value is None else float(value)


class Runner:
    def __init__(self, broker, job: Job, interval: float = INTERVAL):
        self.broker, self.job, self.interval = broker, job, interval
        self.steps: list[dict] = []
        self.order_ids: list = []
        self.fills: list[dict] = []
        self.own: dict[Decimal, Decimal] = {}  # our limit -> the market's bid (ask) when we sent it
        self.resting: _Resting | None = None
        self.start = clock.monotonic()
        self.reason: str | None = None

    # -- records

    def note(self, event: str, **more) -> None:
        row = {"time": _clock_text(), "sec": round(clock.monotonic() - self.start, 1), "event": event}
        row.update({k: float(v) if isinstance(v, Decimal) else v for k, v in more.items() if v is not None})
        self.steps.append(row)

    @property
    def settled_qty(self) -> int:
        return sum(f["qty"] for f in self.fills)

    @property
    def remaining(self) -> int:
        return self.job.spec.qty - self.settled_qty

    def _close(self, state: OrderState) -> None:
        """Book the resting order as final."""
        order = self.resting
        if state.filled is None:
            raise Unsettled(f"order {order.order_id} is {state.status} but the filled quantity is missing")
        filled = max(state.filled, order.filled)
        if filled:
            self.fills.append(
                {"orderId": order.order_id, "qty": filled, "price": state.price, "limit": float(order.limit),
                 "time": _clock_text()}
            )
        self.note("final", orderId=order.order_id, status=state.status, filled=filled, fillPrice=state.price)
        self.resting = None

    # -- E*TRADE reads that may fail once

    def _state(self) -> OrderState | None:
        try:
            state = self.broker.status(self.resting.order_id)
        except _TRANSIENT as error:
            self.note("status_failed", orderId=self.resting.order_id, note=error.reason)
            return None
        if state and state.filled is not None:
            if state.filled > self.resting.filled:
                self.note("fill", orderId=self.resting.order_id, filled=state.filled, fillPrice=state.price)
            self.resting.filled = max(self.resting.filled, state.filled)
            self.resting.price = state.price or self.resting.price
        return state

    def _quote(self) -> tuple[Quote | None, str | None]:
        try:
            quote = self.broker.quote()
        except _TRANSIENT as error:
            return None, "quote read failed: " + error.reason
        return quote, quote_problem(quote, max_age=_max_age(self.job.spec.type))

    def _without_our_orders(self, quote: Quote) -> tuple[Decimal, Decimal]:
        """Bid and ask as they stood without our own order (see the module text)."""
        if self.job.side == BUY:
            return min(quote.bid, self.own.get(quote.bid, quote.bid)), quote.ask
        return quote.bid, max(quote.ask, self.own.get(quote.ask, quote.ask))

    # -- cancel

    def cancel_resting(self, why: str) -> None:
        """Cancel, then wait for a final status. A fill during the cancel is booked here."""
        order = self.resting
        self.note("cancel", orderId=order.order_id, limit=order.limit, note=why)
        try:
            self.broker.cancel(order.order_id)
        except ETradeError as error:  # often: it filled first. The status read below decides.
            self.note("cancel_reply", orderId=order.order_id, note=error.reason)
        for attempt in range(SETTLE_TRIES):
            state = self._state()
            if state and state.final:
                self._close(state)
                return
            if attempt + 1 < SETTLE_TRIES:
                clock.sleep(SETTLE_WAIT)
        raise Unsettled(f"cancel of order {order.order_id} is not confirmed")

    # -- the loop

    def _loop(self) -> None:
        job, spec = self.job, self.job.spec
        under_until = job.max_seconds * UNDER_MID_SHARE
        misses = 0
        while True:
            if self.resting:
                state = self._state()
                if state and state.final:
                    self._close(state)
                    if self.remaining and state.status != "EXECUTED":
                        # someone or something else ended it: never send it again
                        self.reason = "order_" + state.status.lower()
                        return
            if self.remaining <= 0:
                self.reason = "filled"
                return
            elapsed = clock.monotonic() - self.start
            if elapsed >= job.max_seconds:
                self.reason = "time"
                return

            quote, problem = self._quote()
            if problem:
                misses += 1
                self.note("no_quote", bid=quote and quote.bid, ask=quote and quote.ask, note=problem)
                if self.resting and misses >= MISSES_BEFORE_CANCEL:
                    self.cancel_resting("no usable quote: the limit cannot be checked")
                self._wait()
                continue
            misses = 0
            bid, ask = self._without_our_orders(quote)
            ours = None
            if (bid, ask) != (quote.bid, quote.ask):
                ours = f"our own order is shown: priced from {bid} / {ask}"
            self.note("quote", bid=quote.bid, ask=quote.ask, mid=(bid + ask) / 2, note=ours)
            if past_bound(job.side, quote.bid, quote.ask, job.bound):
                self.reason = "max_price" if job.side == BUY else "min_price"
                self.note(self.reason, limit=job.bound, note="the market is past the owner's price")
                return

            price = limit_price(job.side, bid, ask, job.bound, spec.type, elapsed < under_until)
            if self.resting and self.resting.limit != price:
                self.cancel_resting(f"new limit {price}")
                continue  # read the quote again, then place at once
            if not self.resting:
                qty = self.remaining
                order_id = self.broker.place(price, qty)
                self.order_ids.append(order_id)
                self.resting = _Resting(order_id, qty, price)
                before = bid if job.side == BUY else ask
                keep = min if job.side == BUY else max
                self.own[price] = keep(before, self.own.get(price, before))
                self.note("place", orderId=order_id, qty=qty, limit=price)
            self._wait()

    def _wait(self) -> None:
        left = self.job.max_seconds - (clock.monotonic() - self.start)
        clock.sleep(min(self.interval, max(left, 0)))

    def run(self) -> tuple[dict, Exception | None]:
        """Work the order. Returns (report, error). The report is complete in both cases."""
        error: Exception | None = None
        unknown: str | None = None
        try:
            self._loop()
            if self.resting and not (self.job.leave_open and self.reason in ("time", "max_price", "min_price")):
                self.cancel_resting("end of work: " + str(self.reason))
        except PlaceUnknown as problem:
            unknown, self.reason = f"place result unknown ({problem})", "unknown"
        except Unsettled as problem:
            unknown, self.reason = str(problem), "unknown"
        except PlacedWrong as problem:
            error, self.reason = ApiError(str(problem)), "echo_mismatch"
            self.order_ids.append(problem.order_id)
            self.resting = _Resting(problem.order_id, self.remaining, Decimal(0))
            unknown = self._cancel_after_error()
        except BaseException as problem:  # also Ctrl+C: never leave an order resting unnoticed
            error, self.reason = problem, "error"
            if self.resting:
                unknown = self._cancel_after_error()
            if not isinstance(problem, Exception):
                raise
        if unknown:
            self.note("unknown", note=unknown)
            error = ApiError(
                f"order state unknown: {unknown}. Nothing more was sent. "
                "Run `woden-etrade orders` before any new order."
            )
        return self.report(unknown is not None), error

    def _cancel_after_error(self) -> str | None:
        try:
            self.cancel_resting("cancel after an error")
        except Exception as problem:  # the state is not known: say so
            return str(problem) if isinstance(problem, Unsettled) else f"cancel failed ({type(problem).__name__})"
        return None

    def report(self, unknown: bool) -> dict:
        spec, job = self.job.spec, self.job
        resting = self.resting
        filled = self.settled_qty + (resting.filled if resting else 0)
        priced = [(f["qty"], f["price"]) for f in self.fills if f["price"]]
        if resting and resting.filled and resting.price:
            priced.append((resting.filled, resting.price))
        shares = sum(q for q, _ in priced)
        average = round(sum(q * p for q, p in priced) / shares, 4) if shares and shares == filled else None
        if unknown:
            state = "unknown"
        elif filled >= spec.qty:
            state = "filled"
        elif resting:
            state = "left_open"
        else:
            state = "partial" if filled else "not_filled"
        open_order = None
        if resting:
            open_order = {"orderId": resting.order_id, "qty": resting.qty, "filled": resting.filled,
                          "limit": float(resting.limit)}
        return {
            **_order_block(job),
            "state": state,
            "stopReason": self.reason,
            "filledQty": filled,
            "remainingQty": spec.qty - filled,
            "avgPrice": average,
            "fills": self.fills,
            "orderIds": self.order_ids,
            "openOrder": open_order,
            "seconds": round(clock.monotonic() - self.start, 1),
            "steps": self.steps,
        }


def _order_block(job: Job) -> dict:
    spec = job.spec
    return {
        "symbol": spec.symbol,
        "type": spec.type,
        "side": job.side,
        "action": spec.action,
        "qty": spec.qty,
        "right": spec.right,
        "strike": _num(spec.strike),
        "expiry": spec.expiry.isoformat() if spec.expiry else None,
        "term": spec.term,
        "maxPrice" if job.side == BUY else "minPrice": float(job.bound),
        "maxSeconds": job.max_seconds,
        "leaveOpen": job.leave_open,
        "source": orders.SOURCE,
    }


# ---- entry points ---------------------------------------------------------


def run(client, account: dict, job: Job, send) -> api.Result:
    """The live run. The caller has verified and claimed the gate token."""
    if job.spec.type == "OPTN":
        orders.verify_option_exists(client, job.spec)
    report, error = Runner(EtradeBroker(client, account, job, send), job).run()
    report["account"] = output.mask_id(account.get("accountId"))
    report["dryRun"] = False
    if error is not None:
        if not isinstance(error, ETradeError):
            error = ApiError(f"work-order failed: unexpected {type(error).__name__}")
        error.extra = {"report": report}
        raise error
    warnings = []
    if report["openOrder"]:
        warnings.append(
            f"order {report['openOrder']['orderId']} is LEFT OPEN; it is not re-priced any more"
        )
    return api.Result(report, warnings)


def dry_run(client, account: dict, job: Job) -> api.Result:
    """Live quote, the limit plan and a preview of each planned price. It places nothing."""
    spec = job.spec
    if spec.type == "OPTN":
        orders.verify_option_exists(client, spec)
    broker = EtradeBroker(client, account, job)
    quote = broker.quote()
    read_at = _clock_text()
    problem = quote_problem(quote, live=False)
    live_problem = quote_problem(quote, max_age=_max_age(spec.type))
    warnings, plan, past = [], [], False
    block = {"time": read_at, "bid": _num(quote.bid), "ask": _num(quote.ask), "quoteStatus": quote.status,
             "ageSec": None if quote.age is None else int(quote.age), "usableForALiveOrder": live_problem is None}
    if problem:
        warnings.append(f"no plan: {problem}")
    else:
        if live_problem:
            warnings.append(f"a live run would not place on this quote: {live_problem}")
        mid = (quote.bid + quote.ask) / 2
        block.update(mid=float(mid), tick=float(tick_for(spec.type, quote.bid, quote.ask)))
        past = past_bound(job.side, quote.bid, quote.ask, job.bound)
        if past:
            warnings.append("the market is past your price: a live run would place nothing")
        seen: dict[Decimal, dict] = {}
        switch = round(job.max_seconds * UNDER_MID_SHARE, 1)
        for second, under, rule in ((0.0, True, "better than mid"), (switch, False, "at mid")):
            price = limit_price(job.side, quote.bid, quote.ask, job.bound, spec.type, under)
            if price in seen:
                continue
            rounding = ROUND_FLOOR if job.side == BUY else ROUND_CEILING
            if price == _on_grid(job.bound, tick_for(spec.type, quote.bid, quote.ask), rounding):
                rule = "at your price"
            elif price == (quote.bid if job.side == BUY else quote.ask):
                rule = "at the bid" if job.side == BUY else "at the ask"
            step = {"fromSecond": second, "limit": float(price), "rule": rule}
            try:
                data = broker.preview(price, spec.qty)
                step.update(previewId=data["previewId"], estimate=data["estimate"], messages=data["messages"])
            except ETradeError as error:
                step["previewError"] = error.reason
                warnings.append(f"preview at {price} failed: {error.reason}")
            seen[price] = step
            plan.append(step)
    out = {
        **_order_block(job),
        "dryRun": True,
        "account": output.mask_id(account.get("accountId")),
        "quote": block,
        "plan": plan,
        "reCheckSeconds": INTERVAL,
        "end": "after maxSeconds, or when the market passes your price; the resting order is "
        + ("left open" if job.leave_open else "cancelled"),
        "placed": False,
    }
    return api.Result(out, warnings)
