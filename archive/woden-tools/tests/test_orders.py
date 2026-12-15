"""preview, place, orders, cancel end to end through cli.main with hand-built replies.

No test here talks to E*TRADE. The fixtures in tests/fixtures/orders are hand-built from
the E*TRADE public docs shapes (see the README in that folder).
"""

import json
import re
from datetime import datetime, timedelta

import pytest
import requests

from woden_etrade import cli, config, orders, previews, signing
from woden_etrade.deadline import Deadline
from woden_etrade.errors import UsageError
from woden_etrade.http import Client

from conftest import FAKE_CONSUMER_KEY, R, err_json, html, ok, put_token

PREVIEW = r"/v1/accounts/FAKEKEY_ONE/orders/preview$"
PLACE = r"/v1/accounts/FAKEKEY_ONE/orders/place$"
LISTING = r"/v1/accounts/FAKEKEY_ONE/orders$"
CANCEL = r"/v1/accounts/FAKEKEY_ONE/orders/cancel$"

OPTION = [
    "preview", "--account", "6789", "--symbol", "CVX", "--type", "OPTN", "--right", "CALL",
    "--strike", "220", "--expiry", "2026-10-23", "--action", "BUY_OPEN", "--qty", "1",
    "--limit", "0.05", "--term", "DAY",
]
EQUITY = [
    "preview", "--account", "6789", "--symbol", "AAPL", "--type", "EQ", "--action", "BUY",
    "--qty", "2", "--limit", "150.25", "--term", "DAY",
]
UNKNOWN_NOTE = "place state unknown: run `woden-etrade orders` before any new preview"


def route(adapter, pattern, *replies):
    """Replace the scripted replies of one route."""
    adapter.routes[:] = [(p, r) for p, r in adapter.routes if p.pattern != pattern]
    adapter.add(pattern, *replies)


def clean(*parts):
    text = json.dumps(parts)
    for secret in ("accountIdKey", "FAKEKEY", "123456789", "AT_FAKE", "TS_FAKE"):
        assert secret not in text
    return text


@pytest.fixture
def world(live):
    live.add(r"/optionexpiredate$", ok("orders/expirations_cvx.json"))
    live.add(r"/optionchains$", ok("orders/chain_cvx.json"))
    live.add(PREVIEW, ok("orders/preview_option.json"))
    return live


def preview_id(run):
    code, out, err = run(*OPTION)
    assert code == 0, err
    return str(out["data"]["previewId"])


def posts(adapter, pattern):
    return [c for c in adapter.calls if re.search(pattern, c["path"])]


# ---- HTTP layer -------------------------------------------------------------


def test_json_body_is_not_part_of_the_signature(live, monkeypatch):
    monkeypatch.setattr("oauthlib.oauth1.rfc5849.generate_nonce", lambda: "fixednonce")
    monkeypatch.setattr("oauthlib.oauth1.rfc5849.generate_timestamp", lambda: "1791813600")
    route(live, PREVIEW, ok("orders/preview_eq.json"))
    client = Client(Deadline(60))
    path = "/v1/accounts/FAKEKEY_ONE/orders/preview"
    client.send_json("POST", path, {"PreviewOrderRequest": {"a": 1}}, retry=True)
    client.send_json("POST", path, {"PreviewOrderRequest": {"a": 2, "b": ["x" * 50]}}, retry=True)
    first, second = live.calls[-2:]
    assert first["headers"]["Authorization"] == second["headers"]["Authorization"]
    expected = signing.sign_headers(
        "https://api.etrade.com" + path,
        consumer_key=FAKE_CONSUMER_KEY,
        consumer_secret="CS_FAKE_consumer_secret_0001",
        token="AT_FAKE_access_token_0001",
        token_secret="TS_FAKE_token_secret_0001",
        nonce="fixednonce",
        timestamp="1791813600",
        method="POST",
    )
    assert first["headers"]["Authorization"] == expected["Authorization"]
    assert first["method"] == "POST" and first["headers"]["Content-Type"] == "application/json"
    assert json.loads(first["body"]) == {"PreviewOrderRequest": {"a": 1}}
    # the method is signed: the same URL signed as GET gives another signature
    as_get = signing.sign_headers(
        "https://api.etrade.com" + path,
        consumer_key=FAKE_CONSUMER_KEY,
        consumer_secret="CS_FAKE_consumer_secret_0001",
        token="AT_FAKE_access_token_0001",
        token_secret="TS_FAKE_token_secret_0001",
        nonce="fixednonce",
        timestamp="1791813600",
    )
    assert as_get["Authorization"] != expected["Authorization"]


def test_get_requests_carry_no_body_and_no_content_type(live):
    Client(Deadline(60)).get_data("/v1/accounts/list")
    call = live.calls[-1]
    assert call["method"] == "GET" and call["body"] is None
    assert "Content-Type" not in call["headers"]


# ---- preview ----------------------------------------------------------------


def test_option_preview_returns_the_full_envelope_and_stores_it(run, world):
    code, out, err = run(*OPTION)
    assert code == 0 and err is None and out["command"] == "preview"
    data = out["data"]
    assert data["previewId"] == "3429001"
    assert data["account"] == "****6789"
    assert data["order"] == {
        "symbol": "CVX", "type": "OPTN", "right": "CALL", "strike": 220.0, "expiry": "2026-10-23",
        "action": "BUY_OPEN", "quantity": 1, "limitPrice": 0.05, "priceType": "LIMIT", "term": "DAY",
    }
    est = data["estimate"]
    assert est["total"]["value"] == 5.65 and est["commission"]["value"] == 0.65
    assert est["totalOrderValue"]["value"] == 5.0 and est["totalCommission"]["value"] == 0.65
    for block in est.values():
        assert block["source"] == "etrade" and block["asOf"].endswith("-04:00")
    assert "gate_order.py" in data["placeCommand"] and "gate token" in data["placeCommand"]  # lane fB
    assert len(data["messages"]) == 3  # two warnings in the order, one info in the list
    assert {m["code"] for m in data["messages"]} == {1042, 5001, 9001}
    assert any("concentrated" in m["description"] for m in data["messages"])
    assert sum("WARNING" in w for w in out["warnings"]) == 2
    created = datetime.fromisoformat(data["previewCreatedAt"])
    assert datetime.fromisoformat(data["expiresAt"]) - created == timedelta(seconds=170)
    clean(out)
    record = previews.get("3429001")
    assert record.status == "unused" and record.account_key == "FAKEKEY_ONE"
    assert record.client_order_id == data["clientOrderId"]
    assert "PreviewIds" not in record.request


def test_option_preview_checks_expiry_and_strike_then_posts_one_json_body(run, world):
    code, _, _ = run(*OPTION)
    assert code == 0
    assert [c["method"] + " " + c["path"].rsplit("/", 1)[-1] for c in world.calls] == [
        "GET list", "GET optionexpiredate", "GET optionchains", "POST preview",
    ]
    chain = [c for c in world.calls if c["path"].endswith("optionchains")][0]
    assert chain["query"]["strikePriceNear"] == "220" and chain["query"]["chainType"] == "CALL"
    body = json.loads(world.calls[-1]["body"])
    request = body["PreviewOrderRequest"]
    assert set(body) == {"PreviewOrderRequest"} and "PreviewIds" not in request
    assert request["orderType"] == "OPTN" and re.fullmatch(r"[A-Za-z0-9]{1,20}", request["clientOrderId"])
    (order,) = request["Order"]
    assert order["priceType"] == "LIMIT" and order["limitPrice"] == 0.05
    assert order["orderTerm"] == "GOOD_FOR_DAY" and order["marketSession"] == "REGULAR"
    assert order["allOrNone"] is False
    (leg,) = order["Instrument"]
    assert leg == {
        "Product": {"securityType": "OPTN", "symbol": "CVX", "callPut": "CALL", "expiryYear": 2026,
                    "expiryMonth": 10, "expiryDay": 23, "strikePrice": 220.0},
        "orderAction": "BUY_OPEN", "quantityType": "QUANTITY", "quantity": 1,
    }


def test_equity_preview_needs_no_option_lookup(run, live):
    live.add(PREVIEW, ok("orders/preview_eq.json"))
    code, out, err = run(*EQUITY)
    assert code == 0, err
    assert out["data"]["order"]["type"] == "EQ" and out["data"]["order"]["right"] is None
    assert out["data"]["estimate"]["total"]["value"] == 300.5
    assert [c["path"].rsplit("/", 1)[-1] for c in live.calls] == ["list", "preview"]
    assert json.loads(live.calls[-1]["body"])["PreviewOrderRequest"]["orderType"] == "EQ"


def test_client_order_ids_are_short_alphanumeric_and_unique():
    ids = {orders.new_client_order_id() for _ in range(10_000)}
    assert len(ids) == 10_000
    assert all(re.fullmatch(r"[A-Za-z0-9]{1,20}", i) for i in ids)


@pytest.mark.parametrize(
    "fixture, field",
    [
        ("orders/preview_option_market_echo.json", "priceType"),
        ("orders/preview_option_qty_echo.json", "quantity"),
    ],
)
def test_echo_that_differs_is_refused_and_not_stored(run, world, fixture, field):
    route(world, PREVIEW, ok(fixture))
    code, out, err = run(*OPTION)
    assert code == 6 and out is None and err["error"] == "api_error"
    assert "preview echo does not match the request" in err["reason"] and field in err["reason"]
    assert previews.get("3429002") is None and previews.get("3429003") is None


def test_echo_with_a_missing_field_is_refused(run, world):
    reply = json.loads((world.routes[-1][1][0]).body)
    del reply["PreviewOrderResponse"]["Order"][0]["limitPrice"]
    route(world, PREVIEW, R(200, json.dumps(reply)))
    code, _, err = run(*OPTION)
    assert code == 6 and "limitPrice" in err["reason"] and previews.get("3429001") is None


def test_preview_reply_without_a_preview_id_is_refused(run, world):
    reply = json.loads((world.routes[-1][1][0]).body)
    del reply["PreviewOrderResponse"]["PreviewIds"]
    route(world, PREVIEW, R(200, json.dumps(reply)))
    code, _, err = run(*OPTION)
    assert code == 6 and "no previewId" in err["reason"]


def swap(argv, **changes):
    """argv with options replaced; a value of None removes the option and its value."""
    out, i = [], 0
    while i < len(argv):
        name = argv[i].lstrip("-").replace("-", "_")
        if argv[i].startswith("--") and name in changes:
            if changes[name] is not None:
                out += [argv[i], str(changes[name])]
            i += 2
            continue
        out.append(argv[i])
        i += 1
    return out


BAD_ORDERS = {
    "eq action on option": swap(OPTION, action="BUY"),
    "option action on equity": swap(EQUITY, action="BUY_OPEN"),
    "short sale": swap(EQUITY, action="SELL_SHORT"),
    "sell open": swap(OPTION, action="SELL_OPEN"),
    "equity with option fields": EQUITY + ["--right", "CALL"],
    "equity with a strike": EQUITY + ["--strike", "10"],
    "option without strike": swap(OPTION, strike=None),
    "option without expiry": swap(OPTION, expiry=None),
    "option without right": swap(OPTION, right=None),
    "zero quantity": swap(OPTION, qty=0),
    "option quantity over the cap": swap(OPTION, qty=11),
    "equity quantity over the cap": swap(EQUITY, qty=1001),
    "zero limit": swap(OPTION, limit=0),
    "negative limit": swap(OPTION, limit="-1"),
    "limit with a letter": swap(OPTION, limit="abc"),
    "limit in exponent form": swap(OPTION, limit="1e-2"),
    "limit with too many decimals (option)": swap(OPTION, limit="0.055"),
    "limit with too many decimals (equity)": swap(EQUITY, limit="1.23456"),
    "term other than DAY or GTC": swap(OPTION, term="IOC"),
    "spread type": swap(OPTION, type="SPREADS"),
    "mutual fund type": swap(EQUITY, type="MF"),
    "price type option": OPTION + ["--price-type", "MARKET"],
    "market flag": OPTION + ["--market"],
    "bad right": swap(OPTION, right="STRADDLE"),
    "symbol with a colon": swap(OPTION, symbol="CVX:2026"),
    "strike with too many decimals": swap(OPTION, strike="220.1234"),
}


@pytest.mark.parametrize("name", sorted(BAD_ORDERS))
def test_every_rule_break_exits_2_before_any_network_call(run, world, name):
    code, out, err = run(*BAD_ORDERS[name])
    assert (code, out) == (2, None) and err["error"] == "usage"
    assert world.calls == []


def test_equity_limit_with_four_decimals_and_option_with_two_pass_the_rules():
    ok_spec = orders.make_spec(symbol="aapl", type="EQ", action="BUY", qty=1000, limit="0.9999", term="GTC")
    assert ok_spec.symbol == "AAPL" and ok_spec.limit == orders.Decimal("0.9999")
    orders.make_spec(symbol="CVX", type="OPTN", action="SELL_CLOSE", qty=10, limit="1.50", term="DAY",
                     right="PUT", strike="220.5", expiry=datetime(2026, 10, 23).date())
    with pytest.raises(UsageError):
        orders.make_spec(symbol="CVX", type="OPTN", action="BUY_OPEN", qty=1, limit="1", term="DAY",
                         right="PUT", strike="220", expiry="2026-10-23")  # a date object is required


def test_option_expiry_that_does_not_exist_is_a_usage_error(run, world):
    code, out, err = run(*swap(OPTION, expiry="2026-10-30"))
    assert (code, out, err["error"]) == (2, None, "usage")
    assert "no option expiry on 2026-10-30" in err["reason"]
    assert posts(world, PREVIEW) == []


def test_option_strike_that_is_not_in_the_chain_is_a_usage_error(run, world):
    code, out, err = run(*swap(OPTION, strike="221"))
    assert (code, out, err["error"]) == (2, None, "usage")
    assert "221" in err["reason"] and "215, 220, 225" in err["reason"]
    assert posts(world, PREVIEW) == []


def test_unknown_account_is_a_usage_error_with_no_order_call(run, world):
    code, _, err = run(*swap(OPTION, account="0000"))
    assert code == 2 and "no account ends with" in err["reason"] and posts(world, PREVIEW) == []


def test_preview_may_retry_a_busy_reply(run, world):
    route(world, PREVIEW, err_json(500, "err_100.json"), ok("orders/preview_option.json"))
    code, out, _ = run(*OPTION)
    assert code == 0 and len(posts(world, PREVIEW)) == 2
    assert previews.get(out["data"]["previewId"]).status == "unused"


# ---- place ------------------------------------------------------------------


def test_place_sends_the_stored_request_plus_the_preview_id(run, world):
    pid = preview_id(run)
    stored = previews.get(pid)
    route(world, PLACE, ok("orders/place_option.json"))
    world.calls.clear()
    code, out, err = run("place", "--preview-id", pid)
    assert code == 0, err
    (call,) = world.calls  # one request: no account list, no quote, no chain
    assert call["method"] == "POST" and call["path"] == "/v1/accounts/FAKEKEY_ONE/orders/place"
    body = json.loads(call["body"])
    assert body == {"PlaceOrderRequest": {**stored.request, "PreviewIds": [{"previewId": 3429001}]}}
    assert body["PlaceOrderRequest"]["clientOrderId"] == stored.client_order_id
    data = out["data"]
    assert data["orderId"] == 778899 and data["previewId"] == pid and data["account"] == "****6789"
    assert data["order"]["priceType"] == "LIMIT" and data["order"]["strike"] == 220.0
    assert data["placedTime"].endswith("-04:00")
    assert [m["code"] for m in data["messages"]] == [1027]
    clean(out)
    assert previews.get(pid).status == "placed" and previews.get(pid).order_id == "778899"


def test_a_placed_preview_cannot_be_placed_again(run, world):
    pid = preview_id(run)
    route(world, PLACE, ok("orders/place_option.json"))
    assert run("place", "--preview-id", pid)[0] == 0
    world.calls.clear()
    code, out, err = run("place", "--preview-id", pid)
    assert (code, out, err["error"]) == (2, None, "usage")
    assert err["reason"] == "preview already used" and world.calls == []


def test_place_maps_an_expired_preview_reply_to_exit_2(run, world):
    pid = preview_id(run)
    route(world, PLACE, err_json(400, "orders/err_preview_expired.json"))
    world.calls.clear()
    code, out, err = run("place", "--preview-id", pid)
    assert (code, out, err["error"]) == (2, None, "usage")
    assert err["reason"] == "preview expired, re-preview"
    assert len(world.calls) == 1 and previews.get(pid).status == "expired"


def test_place_other_api_error_is_exit_6_and_the_record_is_failed(run, world):
    pid = preview_id(run)
    route(world, PLACE, err_json(400, "orders/err_order_rejected.json"))
    code, out, err = run("place", "--preview-id", pid)
    assert (code, out, err["error"]) == (6, None, "api_error")
    assert "1021" in err["reason"] and previews.get(pid).status == "failed"


def test_place_echo_mismatch_is_loud_and_keeps_the_order_id(run, world):
    pid = preview_id(run)
    route(world, PLACE, ok("orders/place_option_mismatch.json"))
    code, out, err = run("place", "--preview-id", pid)
    assert (code, out, err["error"]) == (6, None, "api_error")
    assert err["orderId"] == 778800 and "ORDER PLACED" in err["reason"] and "limitPrice" in err["reason"]
    assert previews.get(pid).status == "placed_mismatch" and previews.get(pid).order_id == "778800"
    clean(err)


def test_place_reply_without_an_order_id_leaves_the_state_unknown(run, world):
    pid = preview_id(run)
    route(world, PLACE, ok("orders/place_option_no_order_id.json"))
    code, _, err = run("place", "--preview-id", pid)
    assert code == 6 and UNKNOWN_NOTE in err["reason"] and previews.get(pid).status == "unknown"


def test_place_with_a_dead_token_does_not_burn_the_preview(run, world, store):
    pid = preview_id(run)
    store.pop(("woden-etrade", "ETRADE_ACCESS_TOKEN"))
    world.calls.clear()
    code, _, err = run("place", "--preview-id", pid)
    assert (code, err["error"]) == (3, "login_needed")
    assert world.calls == [] and previews.get(pid).status == "unused"


def test_a_401_on_place_is_not_renewed_or_retried(run, world):
    pid = preview_id(run)
    route(world, PLACE, R(401, "", "text/html"))
    world.calls.clear()
    code, _, err = run("place", "--preview-id", pid)
    assert (code, err["error"]) == (3, "login_needed")
    assert len(world.calls) == 1 and previews.get(pid).status == "failed"


def test_preview_is_valid_through_170_seconds_and_not_after(run, world, fake_clock):
    pid = preview_id(run)
    created = previews.get(pid).created_at
    route(world, PLACE, ok("orders/place_option.json"))
    fake_clock.t = (created - orders.clock.now()).total_seconds() + fake_clock.t + 170
    assert previews.check(pid).preview_id == pid
    fake_clock.t += 1
    with pytest.raises(UsageError, match="expired"):
        previews.check(pid)


def test_claim_is_atomic_one_winner(run, world):
    pid = preview_id(run)
    assert previews.claim(pid).status == "placing"
    with pytest.raises(UsageError, match="place state unknown"):
        previews.claim(pid)
    assert previews.get(pid).status == "placing"


# ---- orders list ------------------------------------------------------------


def test_orders_follow_the_marker_and_flatten_rows(run, live):
    live.add(LISTING, ok("orders/orders_p1.json"), ok("orders/orders_p2.json"))
    code, out, err = run("orders", "--account", "6789")
    assert code == 0, err
    data = out["data"]
    assert data["orderCount"] == 3 and data["pages"] == 2 and data["accountId"] == "****6789"
    first, second, third = data["orders"]
    assert (first["orderId"], first["status"], first["symbol"], first["type"]) == (101, "OPEN", "CVX", "OPTN")
    assert (first["right"], first["strike"], first["expiry"]) == ("CALL", 220.0, "2026-10-23")
    assert (first["action"], first["priceType"], first["term"]) == ("BUY_OPEN", "LIMIT", "GOOD_FOR_DAY")
    assert first["quantity"] == {"ordered": 1, "filled": 0} and first["limitPrice"] == 0.05
    assert first["placedTime"].endswith("-04:00") and first["executedTime"] is None
    assert second["status"] == "EXECUTED" and second["quantity"]["filled"] == 1
    assert second["averageExecutionPrice"] == 0.05 and second["executedTime"].endswith("-04:00")
    assert third["orderId"] == 103 and third["status"] == "CANCELLED"  # collapsed single order
    pages = posts(live, LISTING)
    assert pages[0]["query"] == {"count": "50"} and pages[1]["query"]["marker"] == "ORDMARK1"
    clean(out)


def test_orders_filters_are_sent_as_e_trade_expects(run, live):
    live.add(LISTING, ok("orders/orders_p2.json"))
    code, _, _ = run(
        "orders", "--account", "6789", "--status", "OPEN", "--from", "2026-10-01", "--to", "2026-10-12",
        "--symbol", "cvx",
    )
    assert code == 0
    assert posts(live, LISTING)[0]["query"] == {
        "count": "50", "status": "OPEN", "fromDate": "10012026", "toDate": "10122026", "symbol": "CVX",
    }


@pytest.mark.parametrize(
    "extra",
    [["--from", "2026-10-01"], ["--to", "2026-10-01"], ["--from", "2026-10-05", "--to", "2026-10-01"],
     ["--status", "FILLED"]],
)
def test_orders_usage_errors(run, live, extra):
    code, out, err = run("orders", "--account", "6789", *extra)
    assert (code, out, err["error"]) == (2, None, "usage")


def test_orders_204_is_an_empty_complete_result(run, live):
    live.add(LISTING, R(204, "", "application/json"))
    code, out, _ = run("orders", "--account", "6789")
    assert code == 0 and out["data"]["orders"] == [] and out["data"]["orderCount"] == 0


def test_orders_failed_second_page_prints_no_data(run, live):
    live.add(LISTING, ok("orders/orders_p1.json"), html(400, "oauth_callback_rejected.html"))
    code, out, _ = run("orders", "--account", "6789")
    assert code == 6 and out is None


# ---- cancel -----------------------------------------------------------------


def test_cancel_sends_one_put_with_the_order_id(run, live):
    live.add(CANCEL, ok("orders/cancel.json"))
    code, out, err = run("cancel", "--account", "6789", "--order-id", "778899")
    assert code == 0, err
    call = live.calls[-1]
    assert call["method"] == "PUT" and call["path"].endswith("/orders/cancel")
    assert json.loads(call["body"]) == {"CancelOrderRequest": {"orderId": 778899}}
    data = out["data"]
    assert data["orderId"] == 778899 and data["cancelTime"].endswith("-04:00")
    assert data["account"] == "****6789" and [m["code"] for m in data["messages"]] == [5011]
    clean(out)


def test_cancel_never_retries(run, live):
    live.add(CANCEL, err_json(500, "err_100.json"), ok("orders/cancel.json"))
    code, out, err = run("cancel", "--account", "6789", "--order-id", "778899")
    assert (code, out) == (5, None) and "cancel state unknown" in err["reason"]
    assert len(posts(live, CANCEL)) == 1
    route(live, CANCEL, requests.ReadTimeout("slow"), ok("orders/cancel.json"))
    live.calls.clear()
    code, _, err = run("cancel", "--account", "6789", "--order-id", "778899")
    assert code == 7 and "cancel state unknown" in err["reason"] and len(posts(live, CANCEL)) == 1


def test_cancel_reply_for_another_order_is_an_error(run, live):
    live.add(CANCEL, ok("orders/cancel.json"))
    code, _, err = run("cancel", "--account", "6789", "--order-id", "5")
    assert code == 6 and "different order" in err["reason"]


@pytest.mark.parametrize("value", ["0", "-3", "abc", "1.5"])
def test_cancel_order_id_must_be_a_positive_whole_number(run, live, value):
    code, _, err = run("cancel", "--account", "6789", "--order-id", value)
    assert code == 2 and err["error"] == "usage" and posts(live, CANCEL) == []


# ---- help and output --------------------------------------------------------


def test_help_for_the_order_commands_needs_no_secret(capsys, monkeypatch):
    import keyring

    monkeypatch.setattr(keyring, "get_password", lambda *a: pytest.fail("help read the keyring"))
    for command in ("preview", "place", "orders", "cancel"):
        assert cli.main([command, "--help"]) == 0
        assert command in capsys.readouterr().out


def test_every_order_output_is_free_of_keys_tokens_and_account_numbers(run, world):
    outputs = []
    pid = preview_id(run)
    route(world, PLACE, ok("orders/place_option.json"))
    route(world, LISTING, ok("orders/orders_p2.json"))
    route(world, CANCEL, ok("orders/cancel.json"))
    outputs.append(run("place", "--preview-id", pid)[1])
    outputs.append(run("orders", "--account", "6789")[1])
    outputs.append(run("cancel", "--account", "6789", "--order-id", "778899")[1])
    assert all(outputs)
    clean(outputs)


def test_the_preview_store_path_comes_from_the_test_override(tmp_path):
    assert previews.db_path() == tmp_path / "previews.sqlite"
    assert config.PREVIEW_DB == "var/etrade-previews.sqlite"
