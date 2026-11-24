"""HTTP client: allowlist, error classes, retries, pacing, deadline, watchdog."""

import json
import threading
import time

import pytest
import requests

from woden_etrade import tokens
from woden_etrade.deadline import Deadline, Watchdog
from woden_etrade.errors import (
    ApiError,
    LoginNeeded,
    NetworkError,
    RateLimited,
    Unavailable,
)
from woden_etrade.http import Client

from conftest import (
    FAKE_TOKEN,
    NO_CONTENT,
    R,
    err_json,
    html,
    ok,
    put_token,
    stored_token_json,
    text,
)

LIST = r"/v1/accounts/list$"


def test_allowlist_rejects_other_methods_and_unlisted_paths(etrade, store):
    put_token(store)
    client = Client(Deadline(60))
    bad = [
        ("POST", "/v1/accounts/list"),
        ("PUT", "/v1/accounts/list"),
        ("DELETE", "/v1/accounts/list"),
        ("POST", "/v1/accounts/KEY1/balance"),
        ("PUT", "/v1/accounts/KEY1/portfolio"),
        ("POST", "/v1/accounts/KEY1/transactions"),
        ("POST", "/v1/market/quote/AAPL"),
        ("POST", "/v1/market/optionchains"),
        ("PUT", "/oauth/renew_access_token"),
        ("GET", "/v1/accounts/KEY1/orders/preview"),  # preview is POST only
        ("GET", "/v1/accounts/KEY1/orders/cancel"),
        ("PUT", "/v1/accounts/KEY1/orders"),
        ("POST", "/v1/accounts/KEY1/orders"),
        ("DELETE", "/v1/accounts/KEY1/orders/cancel"),
        ("PUT", "/v1/accounts/KEY1/orders/preview"),
        ("POST", "/v1/accounts/KEY1/orders/cancel"),
        ("GET", "/v1/accounts/KEY1/orders/123/change/preview"),  # no change endpoint
        ("PUT", "/v1/accounts/KEY1/orders/123/change/place"),
        ("GET", "/v1/accounts/KEY1/portfolio/extra"),
        ("GET", "/v1/accounts/KEY1/transactions/123"),
        ("DELETE", "/v1/user/alerts/7"),  # v2-L1: alerts are read only
        ("POST", "/v1/market/lookup/AAPL"),
        ("GET", "/oauth/revoke_access_token"),
        ("GET", "/v1/accounts/list/../x"),
    ]
    for method, path in bad:
        with pytest.raises(ApiError):
            client._request(method, path)
    assert etrade.calls == []  # nothing left the process
    from woden_etrade.http import check_allowed

    for path in (
        "/v1/accounts/list",
        "/v1/accounts/KEY_1-x/balance",
        "/v1/market/quote/AAPL,MSFT",
        "/v1/market/quote/AAPL:2026:10:16:CALL:230",
        "/v1/market/optionchains",
        "/oauth/renew_access_token",
        "/v1/accounts/KEY1/orders",
        "/v1/user/alerts",
        "/v1/user/alerts/7",
        "/v1/market/lookup/AAPL",
    ):
        check_allowed("GET", path)


def test_error_100_backs_off_three_times_then_fails(run, live, fake_clock):
    live.routes.clear()
    live.add(LIST, err_json(500, "err_100.json"))
    code, out, err = run("accounts")
    assert (code, out, err["error"]) == (5, None, "etrade_unavailable")
    assert live.count(LIST) == 4  # first try + 3 retries
    assert fake_clock.sleeps == [1.0, 2.0, 4.0]  # exponential


def test_error_100_recovers_on_retry(run, live):
    live.routes.clear()
    live.add(LIST, err_json(500, "err_100.json"), ok("accounts.json"))
    code, out, _ = run("accounts")
    assert code == 0 and len(out["data"]) == 2 and live.count(LIST) == 2


def test_error_670_maintenance_retries_twice(run, live):
    live.routes.clear()
    live.add(LIST, err_json(500, "err_670.json"))
    code, out, err = run("accounts")
    assert (code, out, err["error"]) == (5, None, "etrade_unavailable")
    assert "maintenance" in err["reason"] and live.count(LIST) == 3


def test_html_400_rate_limit_retries_twice_then_exit_4(run, live):
    live.routes.clear()
    live.add(LIST, html(400, "rate_limit.html"))
    code, out, err = run("accounts")
    assert (code, out, err["error"]) == (4, None, "rate_limited")
    assert live.count(LIST) == 3


def test_html_400_oauth_problem_does_not_retry(run, live):
    live.routes.clear()
    live.add(LIST, html(400, "oauth_token_expired.html"))
    code, _, err = run("accounts")
    assert (code, err["error"], live.count(LIST)) == (3, "login_needed", 1)
    live.calls.clear()
    live.routes.clear()
    live.add(LIST, html(400, "oauth_callback_rejected.html"))
    code, _, err = run("accounts")
    assert (code, err["error"], live.count(LIST)) == (6, "api_error", 1)
    assert "callback_rejected" in err["reason"]


def test_401_renews_once_then_retries_once(run, live, store):
    live.routes.clear()
    live.add(LIST, R(401, "", "text/html"), ok("accounts.json"))
    live.add(r"/oauth/renew_access_token$", text("renewed.txt"))
    code, out, _ = run("accounts")
    assert code == 0 and len(out["data"]) == 2
    assert live.paths() == ["/v1/accounts/list", "/oauth/renew_access_token", "/v1/accounts/list"]


def test_401_after_renew_means_login_needed(run, live, store):
    live.routes.clear()
    live.add(LIST, R(401, "", "text/html"))
    live.add(r"/oauth/renew_access_token$", text("renewed.txt"))
    code, out, err = run("accounts")
    assert (code, out, err["error"]) == (3, None, "login_needed")
    assert live.count("renew") == 1 and live.count(LIST) == 2  # one renew, one retry
    assert tokens.load().oauth_token == FAKE_TOKEN
    # a renew that itself fails leaves the stored token untouched
    saved = stored_token_json(store)
    live.routes.clear()
    live.calls.clear()
    live.add(LIST, R(401, "", "text/html"))
    live.add(r"/oauth/renew_access_token$", R(401, "", "text/html"))
    code, _, err = run("accounts")
    assert (code, err["error"]) == (3, "login_needed")
    assert stored_token_json(store) == saved


def test_no_stored_token_needs_login_without_network(run, etrade):
    code, out, err = run("accounts")
    assert (code, out, err["error"]) == (3, None, "login_needed")
    assert etrade.calls == []


def test_204_is_a_complete_empty_result(run, live):
    live.routes.clear()
    live.add(LIST, NO_CONTENT)
    code, out, _ = run("accounts")
    assert code == 0 and out["ok"] is True and out["data"] == []


def test_200_that_is_not_json_fails(run, live):
    live.routes.clear()
    live.add(LIST, R(200, "<html>maintenance page</html>", "text/html"))
    code, out, err = run("accounts")
    assert (code, out, err["error"]) == (6, None, "api_error")
    assert "maintenance page" not in err["reason"]
    live.routes.clear()
    live.add(LIST, R(200, "{not json", "application/json"))
    assert run("accounts")[0] == 6


def test_network_error_retries_once_then_exit_7(run, live):
    boom = requests.ConnectionError("boom CK_FAKE_consumer_key_0001")
    live.routes.clear()
    live.add(LIST, boom, ok("accounts.json"))
    assert run("accounts")[0] == 0 and live.count(LIST) == 2
    live.routes.clear()
    live.calls.clear()
    live.add(LIST, boom)
    code, out, err = run("accounts")
    assert (code, out, err["error"]) == (7, None, "network")
    assert live.count(LIST) == 2 and "boom" not in err["reason"]


def test_pacing_limits_rate_per_module(live, fake_clock):
    live.add(r"/v1/market/quote/", ok("quotes_two.json"))
    client = Client(Deadline(60))
    for _ in range(3):
        client.get_data("/v1/accounts/list")
    assert fake_clock.sleeps == [0.5, 0.5]  # 2 requests/s
    fake_clock.sleeps.clear()
    for _ in range(3):
        client.get_data("/v1/market/quote/AAPL")
    assert fake_clock.sleeps == [0.25, 0.25]  # 4 requests/s


def test_backoff_stays_inside_the_deadline(run, live):
    live.routes.clear()
    live.add(LIST, err_json(500, "err_100.json"))
    code, out, err = run("accounts", "--timeout", "3")
    assert (code, out, err["error"]) == (7, None, "timeout")
    assert live.count(LIST) == 2  # the 2 s backoff would pass the 3 s deadline


def test_watchdog_fires_once_and_leaves_no_thread(capsys):
    before = threading.active_count()
    codes: list[int] = []
    fired = threading.Event()
    dog = Watchdog(0.05, exit_fn=lambda c: (codes.append(c), fired.set()))
    dog.start()
    assert fired.wait(3)
    dog.stop()
    err = json.loads(capsys.readouterr().err)
    assert codes == [7] and err["error"] == "timeout"
    quiet = Watchdog(0.05, exit_fn=codes.append)
    quiet.start()
    quiet.disarm()
    time.sleep(0.2)
    quiet.stop()
    assert codes == [7]  # a disarmed watchdog never fires
    assert threading.active_count() == before


def test_error_text_never_holds_response_bodies_or_secrets(run, live):
    bodies = [
        R(400, f"<html>oauth_problem=signature_invalid {FAKE_TOKEN}</html>", "text/html"),
        R(500, f"<html>crash {FAKE_TOKEN}</html>", "text/html"),
        R(400, json.dumps({"Error": {"code": 77, "message": f"bad {FAKE_TOKEN}"}}), "application/json"),
        R(403, f"forbidden {FAKE_TOKEN}", "text/plain"),
    ]
    for body in bodies:
        live.routes.clear()
        live.add(LIST, body)
        code, out, err = run("accounts")  # run() also asserts no fake secret in output
        assert code == 6 and out is None and err["ok"] is False
