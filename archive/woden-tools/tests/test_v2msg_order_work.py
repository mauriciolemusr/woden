"""v2msg item 13: one step that reads the live quote, places, and re-prices while the order rests.

No live order, ever. The engine runs on a fake broker and the fake clock of conftest. The
command-line tests run on the scripted E*TRADE of conftest (sockets are blocked).
"""

import json
import os
import random
from decimal import Decimal as D

import pytest

from woden_etrade import clock, work_order
from woden_etrade.errors import ApiError, NetworkError

from conftest import R
from test_orders import CANCEL, LISTING, PLACE, PREVIEW, posts, world  # noqa: F401 - fixture

QUOTE = r"/v1/market/quote/"


# ---- the fake broker --------------------------------------------------------


class Broker:
    """`quotes`: one (bid, ask) per read, the last one repeats. Orders fill only when a test says so."""

    def __init__(self, *quotes):
        self.quotes = list(quotes)
        self.orders = {}
        self.log = []  # every place and cancel, in order
        self.fill_on_cancel = 0  # shares that fill while the cancel travels
        self.cancel_works = True
        self.on_status = None  # called with (broker, order) before a status read

    def quote(self):
        item = self.quotes.pop(0) if len(self.quotes) > 1 else self.quotes[0]
        if isinstance(item, Exception):
            raise item
        self.last = item
        return work_order.Quote(D(item[0]), D(item[1]), "REALTIME", 1.0)

    def place(self, limit, qty):
        # never a second resting order, never more than asked
        assert not [o for o in self.orders.values() if not o["final"]]
        order_id = 900 + len(self.orders) + 1
        self.orders[order_id] = {"id": order_id, "qty": qty, "limit": limit, "filled": 0, "final": False, "status": "OPEN"}
        self.log.append(("place", order_id, qty, str(limit), self.last))
        return order_id

    def fill(self, order, qty):
        order["filled"] = min(order["qty"], order["filled"] + qty)
        if order["filled"] == order["qty"]:
            order.update(final=True, status="EXECUTED")

    def status(self, order_id):
        order = self.orders[order_id]
        if self.on_status:
            self.on_status(self, order)
        price = float(order["limit"]) if order["filled"] else None
        return work_order.OrderState(order["status"], order["final"], order["filled"], price)

    def cancel(self, order_id):
        order = self.orders[order_id]
        self.log.append(("cancel", order_id))
        if self.fill_on_cancel:
            self.fill(order, self.fill_on_cancel)
            self.fill_on_cancel = 0
        if order["final"]:
            raise ApiError("order is already executed")
        if self.cancel_works:
            order.update(final=True, status="CANCELLED")

    @property
    def placed(self):
        return [(row[3], row[2]) for row in self.log if row[0] == "place"]


def work(broker, side="BUY", qty=10, bound=None, type_="EQ", **kw):
    price = {"max_price": bound or "999"} if side == "BUY" else {"min_price": bound or "1"}
    job = work_order.make_job(symbol="TEST", type=type_, side=side, qty=qty, **price, **kw)
    return work_order.Runner(broker, job).run()


# ---- prices -----------------------------------------------------------------


def test_the_limit_is_never_past_the_mid_the_far_side_or_the_owners_price():
    rng = random.Random(13)
    for _ in range(4000):
        type_ = rng.choice(("EQ", "OPTN"))
        grid = D("0.05") if type_ == "OPTN" and rng.random() < 0.3 else D("0.01")
        bid = grid * rng.randint(1, 3000)
        ask = bid + grid * rng.randint(1, 60)
        mid = (bid + ask) / 2
        bound = D("0.01") * rng.randint(1, 20000)
        for under in (True, False):
            buy = work_order.limit_price("BUY", bid, ask, bound, type_, under)
            assert buy <= mid and buy < ask and buy <= bound, (type_, bid, ask, bound, under, buy)
            sell = work_order.limit_price("SELL", bid, ask, bound, type_, under)
            assert sell >= mid and sell > bid and sell >= bound, (type_, bid, ask, bound, under, sell)


@pytest.mark.parametrize("side,bid,ask,type_,under,want", [
    ("BUY", "10.00", "10.10", "EQ", True, "10.04"),    # one tick under the mid
    ("BUY", "10.00", "10.10", "EQ", False, "10.05"),   # then the mid
    ("BUY", "46.51", "46.52", "EQ", False, "46.51"),   # one cent apart: the bid
    ("SELL", "46.51", "46.52", "EQ", False, "46.52"),  # one cent apart: the ask
    ("SELL", "10.00", "10.10", "EQ", True, "10.06"),   # one tick above the mid
    ("BUY", "5.00", "5.40", "OPTN", False, "5.20"),    # option on a dime grid
    ("BUY", "1.80", "1.87", "OPTN", False, "1.83"),    # mid 1.835: down, never up
])
def test_limit_examples(side, bid, ask, type_, under, want):
    bound = D("999") if side == "BUY" else D("0.01")
    assert work_order.limit_price(side, D(bid), D(ask), bound, type_, under) == D(want)


# ---- the loop ---------------------------------------------------------------


def test_the_mid_moves_up_and_down_and_each_new_order_follows_it_after_a_cancel():
    up, down, tight = ("10.05", "10.15"), ("9.90", "10.00"), ("9.90", "9.91")
    broker = Broker(("10.00", "10.10"), up, up, down, down, tight)  # one more read after each cancel
    report, error = work(broker)
    assert error is None and report["state"] == "not_filled" and report["stopReason"] == "time"
    assert broker.placed[:4] == [("10.04", 10), ("10.09", 10), ("9.94", 10), ("9.90", 10)]  # one cent apart: the bid
    for row in broker.log:
        if row[0] == "place":
            bid, ask = D(row[4][0]), D(row[4][1])
            assert D(row[3]) <= (bid + ask) / 2
    kinds = [row[0] for row in broker.log]
    assert kinds == ["place", "cancel"] * (len(kinds) // 2)  # every order is cancelled before the next and at the end
    assert report["openOrder"] is None and report["orderIds"] == [row[1] for row in broker.log if row[0] == "place"]
    assert {"quote", "place", "cancel", "final"} <= {s["event"] for s in report["steps"]}
    assert all(s["time"] and "sec" in s for s in report["steps"])


def test_sixty_seconds_then_cancel_with_one_step_from_under_the_mid_to_the_mid():
    broker = Broker(("10.00", "10.10"))
    report, error = work(broker)
    assert error is None and 60 <= clock.monotonic() <= 63
    assert broker.placed == [("10.04", 10), ("10.05", 10)]
    second = next(s for s in report["steps"] if s["event"] == "place" and s["limit"] == 10.05)
    assert 20 <= second["sec"] <= 23
    assert broker.log[-1][0] == "cancel" and report["state"] == "not_filled" and report["filledQty"] == 0


def test_leave_open_keeps_the_resting_order():
    broker = Broker(("10.00", "10.10"))
    report, error = work(broker, max_seconds=9, leave_open=True)
    assert error is None and report["state"] == "left_open"
    assert report["openOrder"]["limit"] == 10.05 and broker.log[-1][0] == "place"


def test_a_fill_in_the_middle_ends_the_work():
    broker = Broker(("10.00", "10.10"))
    broker.on_status = lambda b, o: b.fill(o, 10) if clock.monotonic() >= 5 and not o["final"] else None
    report, error = work(broker)
    assert error is None and report["state"] == "filled" and report["stopReason"] == "filled"
    assert report["filledQty"] == 10 and report["avgPrice"] == 10.04 and len(broker.placed) == 1
    assert clock.monotonic() < 10 and not [row for row in broker.log if row[0] == "cancel"]


@pytest.mark.parametrize("shares,state,placed", [(4, "partial", [10, 6]), (10, "filled", [10])])
def test_a_fill_during_the_cancel_never_buys_more_than_asked(shares, state, placed):
    broker = Broker(("10.00", "10.10"), ("10.20", "10.30"))
    broker.fill_on_cancel = shares
    report, error = work(broker)
    assert error is None and report["state"] == state and report["filledQty"] == shares
    assert [qty for _, qty in broker.placed][: len(placed)] == placed
    assert all(qty == 10 - shares for _, qty in broker.placed[1:])
    assert sum(o["filled"] for o in broker.orders.values()) <= 10


def test_an_unconfirmed_cancel_stops_everything():
    broker = Broker(("10.00", "10.10"), ("10.20", "10.30"))
    broker.cancel_works = False
    report, error = work(broker)
    assert isinstance(error, ApiError) and "order state unknown" in error.reason
    assert report["state"] == "unknown" and len(broker.placed) == 1 and report["openOrder"]["orderId"] == 901


def test_the_market_passing_the_owners_price_ends_the_work():
    broker = Broker(("10.00", "10.10"), ("10.20", "10.30"), ("10.20", "10.30"), ("10.60", "10.70"))
    report, error = work(broker, bound="10.22")
    assert error is None and report["stopReason"] == "max_price" and report["state"] == "not_filled"
    assert broker.placed == [("10.04", 10), ("10.22", 10)]  # capped at the owner's price, never above
    assert broker.log[-1][0] == "cancel" and clock.monotonic() < 30


def test_a_sell_mirrors_the_buy_and_never_goes_under_the_owners_price():
    broker = Broker(("10.00", "10.10"), ("9.80", "9.90"), ("9.80", "9.90"), ("9.40", "9.50"))
    report, error = work(broker, side="SELL", bound="9.88")
    assert error is None and report["stopReason"] == "min_price" and report["action"] == "SELL"
    assert broker.placed == [("10.06", 10), ("9.88", 10)]


def test_no_usable_quote_cancels_the_resting_order_and_places_nothing_new():
    broker = Broker(("10.00", "10.10"), NetworkError("network error"))
    report, error = work(broker, max_seconds=15)
    assert error is None and len(broker.placed) == 1 and broker.log[-1][0] == "cancel"
    assert report["state"] == "not_filled" and report["openOrder"] is None


# ---- the command ------------------------------------------------------------


def _echo(wrapper, **reply):
    ids = iter(range(5501, 5999))  # E*TRADE gives each preview its own id

    def answer(call):
        sent = json.loads(call["body"])[wrapper]
        extra = reply or {"PreviewIds": [{"previewId": next(ids)}]}
        return R(200, json.dumps({wrapper.replace("Request", "Response"): {"Order": sent["Order"], **extra}}))

    return answer


@pytest.fixture
def shop(world):  # noqa: F811
    """A scripted E*TRADE that quotes AAPL 150.00 / 150.10, previews, places #901 and fills it."""

    def quote(call):
        row = {"dateTimeUTC": int(clock.now().timestamp()), "quoteStatus": "REALTIME",
               "Product": {"symbol": "AAPL", "securityType": "EQ"}, "All": {"bid": 150.0, "ask": 150.1}}
        return R(200, json.dumps({"QuoteResponse": {"QuoteData": [row]}}))

    leg = {"orderedQuantity": 2, "filledQuantity": 2, "averageExecutionPrice": 150.04,
           "Product": {"symbol": "AAPL", "securityType": "EQ"}, "orderAction": "BUY"}
    listing = {"OrdersResponse": {"Order": [{"orderId": 901, "OrderDetail": [{"status": "EXECUTED", "Instrument": [leg]}]}]}}
    world.routes[:] = [(p, r) for p, r in world.routes if p.pattern not in (PREVIEW, PLACE, LISTING, CANCEL)]
    world.add(QUOTE, quote)
    world.add(PREVIEW, _echo("PreviewOrderRequest"))
    world.add(PLACE, _echo("PlaceOrderRequest", OrderIds=[{"orderId": 901}]))
    world.add(LISTING, R(200, json.dumps(listing)))
    return world


WORK = ["work-order", "--account", "6789", "--symbol", "AAPL", "--side", "BUY", "--qty", "2", "--max-price", "151"]


def authorize(token="WORKTOKEN01", **over):
    order = {"account": "6789", "symbol": "AAPL", "type": "EQ", "action": "BUY", "qty": "2", "limit": 151.0, "term": "DAY"}
    row = {"gate": "order", "result": "WORK_AUTHORIZED", "work_token": token, "epoch": clock.now().timestamp(),
           "order": {**order, **over}}
    with open(os.environ["WODEN_GATE_LOG"], "a", encoding="utf-8") as handle:
        handle.write(json.dumps(row) + "\n")
    return token


def test_dry_run_shows_the_quote_and_the_plan_and_previews_only(run, shop):
    code, out, err = run(*WORK, "--dry-run")
    assert code == 0, err
    data = out["data"]
    assert (data["quote"]["bid"], data["quote"]["ask"], data["quote"]["mid"]) == (150.0, 150.1, 150.05)
    assert [(s["fromSecond"], s["limit"]) for s in data["plan"]] == [(0.0, 150.04), (20.0, 150.05)]
    assert data["placed"] is False and data["account"] == "****6789"
    assert len(posts(shop, PREVIEW)) == 2 and posts(shop, PLACE) == [] and posts(shop, CANCEL) == []


def test_a_live_run_without_the_gate_record_sends_nothing(run, shop):
    authorize("LOOSER", limit=150.0)  # the owner approved 150, the run asks 151
    authorize("OTHER", symbol="MSFT")
    for extra in ([], ["--gate-token", "GUESS"], ["--gate-token", "LOOSER"], ["--gate-token", "OTHER"]):
        code, out, err = run(*WORK, *extra)
        assert (code, out, err["error"]) == (2, None, "usage"), extra
    assert shop.calls == []


def test_a_live_run_places_once_through_the_place_handler_and_the_token_works_once(run, shop):
    token = authorize()
    code, out, err = run(*WORK, "--gate-token", token)
    assert code == 0, err
    data = out["data"]
    assert data["state"] == "filled" and data["orderIds"] == [901] and data["avgPrice"] == 150.04
    assert len(posts(shop, PLACE)) == 1
    sent = json.loads(posts(shop, PLACE)[0]["body"])["PlaceOrderRequest"]
    assert sent["Order"][0]["limitPrice"] == 150.04 and sent["PreviewIds"] == [{"previewId": 5501}]
    assert run(*WORK, "--gate-token", token)[0] == 2 and len(posts(shop, PLACE)) == 1
    # a work token is no key for the plain `place` command
    code, _, err = run.raw("place", "--preview-id", "5501", "--gate-token", token)
    assert code == 2 and len(posts(shop, PLACE)) == 1


def test_an_unknown_place_result_prints_the_report_and_sends_nothing_more(run, shop):
    shop.routes[:] = [(p, r) for p, r in shop.routes if p.pattern != PLACE]
    shop.add(PLACE, R(500, "{}"))
    code, out, err = run(*WORK, "--gate-token", authorize())
    assert code == 6 and out["ok"] is False and out["data"]["state"] == "unknown"
    assert "woden-etrade orders" in out["reason"] and len(posts(shop, PLACE)) == 1


def test_outside_the_regular_session_a_live_run_is_refused(run, shop, fake_clock):
    fake_clock.t += 7 * 3600  # 17:00 New York
    code, _, err = run(*WORK, "--gate-token", authorize())
    assert code == 2 and "regular session" in err["reason"] and shop.calls == []


# ---- gate_order: what it tells the caller about a run that did not go well ----


def test_gate_order_logs_every_order_id_and_says_when_the_state_is_not_known(tmp_path, monkeypatch, capsys):
    import gate_helpers as h

    if not h.available():
        pytest.skip("Woden gate scripts not on this machine")
    go = h.load("gate_order")
    root = tmp_path / "woden"
    (root / "workspace" / "governance").mkdir(parents=True)
    (root / "fleet").mkdir()
    (root / "fleet" / "decisions.md").write_text(
        '- %s 00:00 CT | MNST | Owner: "yes buy" | Meaning: buy 1 MNST\n' % go.g.now().date().isoformat(), encoding="utf-8")
    argv = ["--account", "1744", "--symbol", "MNST", "--type", "EQ", "--action", "BUY", "--qty", "1", "--max-price", "50",
            "--term", "DAY", "--reason", "handshake test run", "--owner-trade", "--root", str(root)]
    lost = {"ok": False, "error": "api_error", "reason": "order state unknown: run `woden-etrade orders`",
            "data": {"state": "unknown", "orderIds": [901, 902], "filledQty": 0, "steps": []}}
    refused = {"ok": False, "error": "unparseable", "raw": "",
               "stderr": '{"ok":false,"error":"usage","reason":"the market is not in its regular session"}'}
    silent = {"ok": False, "error": "unparseable", "stderr": "TimeoutExpired"}
    for reply, code, words in ((lost, 5, "WORK FAILED/UNKNOWN"), (refused, 4, "NOT PLACED"), (silent, 5, "UNKNOWN")):
        monkeypatch.setattr(go.g, "etrade", lambda args, timeout=90, reply=reply: dict(reply))
        assert go.main(argv) == code
        assert words in capsys.readouterr().out
    rows = h.log_lines(root)
    assert [r["orderId"] for r in rows if r["result"] == "PLACED"] == [901, 902]


class ShownBroker(Broker):
    """The quote shows our own resting order as the best bid (or ask), as a real book does."""

    side = "BUY"

    def quote(self):
        quote = super().quote()
        resting = [o for o in self.orders.values() if not o["final"]]
        if not resting:
            return quote
        limit = resting[0]["limit"]
        if self.side == "BUY":
            return work_order.Quote(max(quote.bid, limit), quote.ask, quote.status, quote.age)
        return work_order.Quote(quote.bid, min(quote.ask, limit), quote.status, quote.age)


@pytest.mark.parametrize("side,want", [("BUY", ["10.04", "10.05"]), ("SELL", ["10.06", "10.05"])])
def test_our_own_resting_order_never_walks_the_limit_toward_the_far_side(side, want):
    broker = ShownBroker(("10.00", "10.10"))
    broker.side = side
    report, error = work(broker, side=side)
    assert error is None and [limit for limit, _ in broker.placed] == want
