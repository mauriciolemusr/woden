"""The gate: tests that keep the real-money rules true.

Each test names one hard rule of the order tool. If one fails, do not change the test to
make it pass: the code broke a rule.
"""

import ast
import itertools
import pathlib
import re

import pytest
import requests

from woden_etrade import cli, http, orders, previews
from woden_etrade.errors import UsageError

from conftest import err_json, html, ok
from test_orders import (
    OPTION,
    PLACE,
    UNKNOWN_NOTE,
    posts,
    preview_id,
    route,
    world,  # noqa: F401 - fixture
)

SRC = pathlib.Path(__file__).parents[1] / "src" / "woden_etrade"
FILES = sorted(SRC.glob("*.py"))
TREES = {path.name: ast.parse(path.read_text(encoding="utf-8")) for path in FILES}


class _Calls(ast.NodeVisitor):
    def __init__(self, name):
        self.name, self.stack, self.found = name, ["<module>"], []

    def visit_FunctionDef(self, node):
        self.stack.append(node.name)
        self.generic_visit(node)
        self.stack.pop()

    def visit_Call(self, node):
        f = node.func
        called = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else None
        if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name):
            called = (called, f"{f.value.id}.{f.attr}")
        if called == self.name or (isinstance(called, tuple) and self.name in called):
            self.found.append((self.file, node.lineno, self.stack[-1], node))
        self.generic_visit(node)


def calls_to(name: str, with_nodes: bool = False):
    """(file, line, enclosing function) of every call to a function or method called `name`."""
    found = []
    for file, tree in TREES.items():
        visitor = _Calls(name)
        visitor.file = file
        visitor.visit(tree)
        found += visitor.found
    return found if with_nodes else sorted((f, n, owner) for f, n, owner, _ in found)


# ---- 1. one way to the place endpoint ---------------------------------------


def test_the_place_path_text_appears_once_inside_the_place_function():
    hits = [
        (path.name, n)
        for path in FILES
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if "/orders/place" in line
    ]
    assert len(hits) == 1 and hits[0][0] == "orders.py"
    func = next(
        n for n in ast.walk(TREES["orders.py"])
        if isinstance(n, ast.FunctionDef) and n.name == "place_stored_preview"
    )
    assert func.lineno <= hits[0][1] <= func.end_lineno


def test_the_place_function_is_called_from_exactly_one_place_the_cli_handler():
    callers = calls_to("place_stored_preview")
    assert [(f, owner) for f, _, owner in callers] == [("cli.py", "_place")]
    # and the handler is wired to the `place` command only
    assert cli.HANDLERS["place"] is cli._place  # noqa: SLF001
    assert [k for k, v in cli.HANDLERS.items() if v is cli._place] == ["place"]  # noqa: SLF001


def test_only_the_order_module_sends_json_bodies_and_only_save_stores_a_preview():
    assert {f for f, _, _ in calls_to("send_json")} == {"orders.py"}
    # outside http.py, `_request` is only the OAuth GET calls
    for file, _, _, node in calls_to("_request", with_nodes=True):
        if file != "http.py":
            assert isinstance(node.args[0], ast.Constant) and node.args[0].value == "GET", file
    assert [(f, owner) for f, _, owner in calls_to("previews.save")] == [("orders.py", "preview")]
    assert [(f, owner) for f, _, owner in calls_to("previews.claim")] == [("orders.py", "place_stored_preview")]


def test_no_env_var_or_flag_can_skip_the_stored_preview():
    for name in ("orders.py", "cli.py"):
        text = (SRC / name).read_text(encoding="utf-8")
        assert "environ" not in text and "getenv" not in text
    assert "PREVIEW_DB_ENV" in (SRC / "previews.py").read_text(encoding="utf-8")  # a path only


def test_the_place_command_takes_only_a_preview_id_a_gate_token_and_a_timeout():
    parser = cli.build_parser()
    sub = next(a for a in parser._actions if a.choices and "place" in a.choices)  # noqa: SLF001
    place = sub.choices["place"]
    options = {s for a in place._actions for s in a.option_strings}  # noqa: SLF001
    assert options == {"-h", "--help", "--timeout", "--preview-id", "--gate-token"}  # lane fB: token added


# ---- 2. the allowlist --------------------------------------------------------

OLD_GET_PATHS = [
    "/oauth/request_token", "/oauth/access_token", "/oauth/renew_access_token",
    "/v1/accounts/list", "/v1/accounts/K1/balance", "/v1/accounts/K1/portfolio",
    "/v1/accounts/K1/transactions", "/v1/market/quote/AAPL", "/v1/market/optionchains",
    "/v1/market/optionexpiredate",
    "/v1/user/alerts", "/v1/user/alerts/7", "/v1/market/lookup/gamestop",  # read-only paths added by v2-L1
]
NEW_PAIRS = {
    ("GET", "/v1/accounts/K1/orders"),
    ("POST", "/v1/accounts/K1/orders/preview"),
    ("POST", "/v1/accounts/K1/orders/place"),
    ("PUT", "/v1/accounts/K1/orders/cancel"),
}
OTHER_PATHS = [
    "/v1/accounts/K1/orders/preview", "/v1/accounts/K1/orders/place", "/v1/accounts/K1/orders/cancel",
    "/v1/accounts/K1/orders", "/v1/accounts/K1/orders/9/change/preview",
    "/v1/accounts/K1/orders/9/change/place", "/v1/accounts/K1/orders/9",
    "/v1/accounts/K1/orders/place/extra", "/v1/accounts/K1/orders/../x",
]


def test_the_allowlist_is_the_old_get_pairs_plus_exactly_four_new_pairs():
    methods = ("GET", "POST", "PUT", "DELETE", "PATCH", "HEAD")
    allowed = set()
    for method, path in itertools.product(methods, OLD_GET_PATHS + OTHER_PATHS):
        try:
            http.check_allowed(method, path)
            allowed.add((method, path))
        except Exception:
            pass
    assert allowed == {("GET", p) for p in OLD_GET_PATHS} | NEW_PAIRS
    assert len(http.ALLOWED) == 5 + 4 + 2  # + alerts and lookup (v2-L1)


@pytest.mark.parametrize("path", OLD_GET_PATHS)
@pytest.mark.parametrize("method", ["POST", "PUT", "DELETE", "PATCH"])
def test_a_write_to_an_old_read_path_raises_before_a_socket_opens(etrade, store, method, path):
    from conftest import put_token
    from woden_etrade.deadline import Deadline
    from woden_etrade.errors import ApiError

    put_token(store)
    with pytest.raises(ApiError):
        http.Client(Deadline(5))._request(method, path, body={"x": 1})  # noqa: SLF001
    assert etrade.calls == []


# ---- 3. no market path -------------------------------------------------------

FORBIDDEN_OPTION_WORDS = re.compile(
    r"MARKET|STOP|PRICE_?TYPE|AON|ALL_?OR_?NONE|SPREAD|BUTTERFLY|CONDOR|IRON|BUY_WRITES|SHORT|COVER",
    re.I,
)


def all_subparsers():
    parser = cli.build_parser()
    top = next(a for a in parser._actions if a.choices and "place" in a.choices)  # noqa: SLF001
    return dict(top.choices)


def test_no_option_name_or_choice_names_a_market_stop_or_spread_path():
    seen = 0
    for command, sub in all_subparsers().items():
        for action in sub._actions:  # noqa: SLF001
            words = list(action.option_strings) + [action.dest] + [str(c) for c in action.choices or []]
            for word in words:
                seen += 1
                assert not FORBIDDEN_OPTION_WORDS.search(word), f"{command}: {word}"
    assert seen > 50


def choices_of(command: str, option: str) -> list[str]:
    sub = all_subparsers()[command]
    action = next(a for a in sub._actions if option in a.option_strings)  # noqa: SLF001
    return list(action.choices)


def test_every_payload_that_the_choices_can_build_is_a_limit_order():
    types = choices_of("preview", "--type")
    actions = choices_of("preview", "--action")
    rights = choices_of("preview", "--right") + [None]
    terms = choices_of("preview", "--term")
    built, refused = 0, 0
    for type_, action, right, term in itertools.product(types, actions, rights, terms):
        extra = {"right": right, "strike": "220", "expiry": orders.date(2026, 10, 23)} if right else {}
        kwargs = dict(symbol="CVX", type=type_, action=action, qty=1, limit="1.25", term=term, **extra)
        valid = (type_ == "EQ" and right is None and action in orders.ACTIONS["EQ"]) or (
            type_ == "OPTN" and right is not None and action in orders.ACTIONS["OPTN"]
        )
        if not valid:
            with pytest.raises(UsageError):
                orders.make_spec(**kwargs)
            refused += 1
            continue
        request = orders.build_order_request(orders.make_spec(**kwargs), "ABC123")
        (order,) = request["Order"]
        assert order["priceType"] == "LIMIT" and order["limitPrice"] == 1.25
        assert len(order["Instrument"]) == 1 and request["orderType"] == type_
        assert order["marketSession"] == "REGULAR" and order["allOrNone"] is False
        built += 1
    assert (built, refused) == (4 + 8, len(types) * len(actions) * len(rights) * len(terms) - 12)


def test_the_limit_price_type_is_written_once_and_no_other_price_type_exists_in_the_source():
    text = (SRC / "orders.py").read_text(encoding="utf-8")
    assert text.count('"LIMIT"') == 1
    for path in FILES:
        source = path.read_text(encoding="utf-8")
        assert not re.search(r"""["'](MARKET|STOP|STOP_LIMIT|TRAILING\w*)["']""", source), path.name


# ---- 4. no multi-leg words ---------------------------------------------------


def test_no_multi_leg_order_word_exists_anywhere_in_the_etrade_source():
    pattern = re.compile(r"\bSPREADS?\b|BUTTERFLY|CONDOR|BUY_WRITES|\bIRON_|\bMF\b|\bMMF\b", re.I)
    hits = [
        f"{path.name}:{n}"
        for path in FILES
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if pattern.search(line)
    ]
    assert hits == []


# ---- 5. place refusals and no retry ------------------------------------------


@pytest.fixture
def stored(run, world):  # noqa: F811
    pid = preview_id(run)
    route(world, PLACE, ok("orders/place_option.json"))
    world.calls.clear()
    return pid


def refused(run, world, pid, reason):  # noqa: F811
    code, out, err = run("place", "--preview-id", pid)
    assert (code, out, err["error"]) == (2, None, "usage")
    assert reason in err["reason"]
    assert world.calls == []  # not one request left the process


def test_place_refuses_an_unknown_id(run, world, stored):
    refused(run, world, "99999", "unknown preview id (preview first)")


@pytest.mark.parametrize("status", ["placed", "placed_mismatch", "failed"])
def test_place_refuses_a_used_id(run, world, stored, status):
    previews.set_status(stored, status)
    refused(run, world, stored, "preview already used")


@pytest.mark.parametrize("status", ["placing", "unknown"])
def test_place_refuses_a_placing_or_unknown_id(run, world, stored, status):
    previews.set_status(stored, status)
    refused(run, world, stored, UNKNOWN_NOTE)


def test_place_refuses_an_expired_id_without_a_requote(run, world, stored, fake_clock):
    fake_clock.t += 171
    refused(run, world, stored, "preview expired, re-preview")
    assert previews.get(stored).status == "expired"
    # the same id stays refused
    refused(run, world, stored, "preview expired, re-preview")


def test_place_does_not_retry_a_busy_5xx_reply(run, world, stored):
    route(world, PLACE, err_json(500, "err_100.json"), ok("orders/place_option.json"))
    code, out, err = run("place", "--preview-id", stored)
    assert (code, out) == (5, None) and UNKNOWN_NOTE in err["reason"]
    assert len(posts(world, PLACE)) == 1 and previews.get(stored).status == "unknown"
    refused_again = run("place", "--preview-id", stored)
    assert refused_again[0] == 2 and len(posts(world, PLACE)) == 1


def test_place_does_not_retry_a_5xx_with_an_unknown_error_code(run, world, stored):
    route(world, PLACE, err_json(500, "orders/err_500_other.json"), ok("orders/place_option.json"))
    code, _, err = run("place", "--preview-id", stored)
    assert code == 6 and UNKNOWN_NOTE in err["reason"]
    assert len(posts(world, PLACE)) == 1 and previews.get(stored).status == "unknown"


def test_place_does_not_retry_maintenance(run, world, stored):
    route(world, PLACE, err_json(500, "err_670.json"), ok("orders/place_option.json"))
    code, _, err = run("place", "--preview-id", stored)
    assert code == 5 and len(posts(world, PLACE)) == 1 and previews.get(stored).status == "unknown"


def test_place_does_not_retry_an_html_rate_limit_reply(run, world, stored):
    route(world, PLACE, html(400, "rate_limit.html"), ok("orders/place_option.json"))
    code, _, err = run("place", "--preview-id", stored)
    assert (code, err["error"]) == (4, "rate_limited")
    assert len(posts(world, PLACE)) == 1


@pytest.mark.parametrize(
    "failure",
    [requests.ReadTimeout("slow"), requests.ConnectTimeout("slow"), requests.ConnectionError("down")],
)
def test_place_timeout_or_network_error_exits_7_marks_unknown_and_never_retries(run, world, stored, failure):
    route(world, PLACE, failure, ok("orders/place_option.json"))
    code, out, err = run("place", "--preview-id", stored)
    assert (code, out, err["error"]) == (7, None, "network")
    assert err["reason"].startswith(UNKNOWN_NOTE)
    assert len(posts(world, PLACE)) == 1
    assert previews.get(stored).status == "unknown"  # never `unused`
    world.calls.clear()
    refused(run, world, stored, UNKNOWN_NOTE)


def test_place_200_with_a_body_that_is_not_json_is_unknown_not_retried(run, world, stored):
    route(world, PLACE, requests_text("<html>maintenance</html>"))
    code, _, err = run("place", "--preview-id", stored)
    assert code == 6 and UNKNOWN_NOTE in err["reason"]
    assert len(posts(world, PLACE)) == 1 and previews.get(stored).status == "unknown"


def requests_text(body):
    from conftest import R

    return R(200, body, "text/html")


# ---- 6. a tampered stored preview is never sent --------------------------------


def tamper(pid, change):
    """Edit the stored request JSON in the SQLite file, as a bug or another process could."""
    import json
    import sqlite3
    from contextlib import closing

    with closing(sqlite3.connect(previews.db_path())) as conn:
        request = json.loads(conn.execute("SELECT request_json FROM previews WHERE preview_id = ?", (pid,)).fetchone()[0])
        change(request)
        with conn:
            conn.execute("UPDATE previews SET request_json = ? WHERE preview_id = ?", (json.dumps(request), pid))


def _set_price_type(r):
    r["Order"][0]["priceType"] = "MARKET"


def _two_legs(r):
    r["Order"][0]["Instrument"].append(dict(r["Order"][0]["Instrument"][0]))


def _qty(r):
    r["Order"][0]["Instrument"][0]["quantity"] = 999


def _limit(r):
    r["Order"][0]["limitPrice"] = 0.5  # passes every rule: only the hash can catch it


def _extra_top_key(r):
    r["tradeAll"] = True


def _preview_ids(r):
    r["PreviewIds"] = [{"previewId": 1}]


def _action(r):
    r["Order"][0]["Instrument"][0]["orderAction"] = "SELL_OPEN"


def _all_or_none(r):
    r["Order"][0]["allOrNone"] = True


def _session(r):
    r["Order"][0]["marketSession"] = "EXTENDED"


def _order_type(r):
    r["orderType"] = "SPREADS"


def _bad_client_id(r):
    r["clientOrderId"] = "bad id!"


def _two_orders(r):
    r["Order"].append(dict(r["Order"][0]))


TAMPERS = {
    "priceType MARKET": _set_price_type,
    "two legs": _two_legs,
    "quantity 999": _qty,
    "changed limit price (hash)": _limit,
    "extra top key": _extra_top_key,
    "injected PreviewIds": _preview_ids,
    "action SELL_OPEN": _action,
    "all or none on": _all_or_none,
    "extended session": _session,
    "multi-leg order type": _order_type,
    "client order id changed": _bad_client_id,
    "two orders": _two_orders,
}


@pytest.mark.parametrize("name", sorted(TAMPERS))
def test_place_refuses_a_tampered_stored_request_with_zero_requests(run, world, stored, name):
    tamper(stored, TAMPERS[name])
    code, out, err = run("place", "--preview-id", stored)
    assert (code, out, err["error"]) == (6, None, "api_error")
    assert err["reason"] == "stored preview failed validation; re-preview"
    assert world.calls == [] and previews.get(stored).status == "failed"


def test_place_refuses_a_stored_row_with_no_hash(run, world, stored):
    import sqlite3
    from contextlib import closing

    with closing(sqlite3.connect(previews.db_path())) as conn, conn:
        conn.execute("UPDATE previews SET request_sha256 = NULL")
    code, _, err = run("place", "--preview-id", stored)
    assert code == 6 and "failed validation" in err["reason"] and world.calls == []


def test_tamper_between_the_check_and_the_claim_is_caught_before_the_send(run, world, stored, monkeypatch):
    real_check = previews.check

    def check_then_tamper(pid):
        record = real_check(pid)  # looks fine
        tamper(pid, _set_price_type)  # then the file changes
        return record

    monkeypatch.setattr(previews, "check", check_then_tamper)
    code, _, err = run("place", "--preview-id", stored)
    assert code == 6 and "failed validation" in err["reason"]
    assert world.calls == [] and previews.get(stored).status == "failed"


def test_the_hash_is_stable_and_made_at_preview_time(run, world):
    pid = preview_id(run)
    record = previews.get(pid)
    assert record.request_sha256 == previews.request_hash(record.request)
    assert previews.request_hash({"b": 1, "a": 2}) == previews.request_hash({"a": 2, "b": 1})
    assert previews.request_hash({"a": 1}) != previews.request_hash({"a": 2})


def test_an_old_store_file_without_the_hash_column_is_upgraded(tmp_path, monkeypatch):
    import sqlite3
    from contextlib import closing

    old = tmp_path / "old.sqlite"
    with closing(sqlite3.connect(old)) as conn, conn:
        conn.execute(previews.SCHEMA.replace(",\n    request_sha256 TEXT", ""))
    monkeypatch.setenv("WODEN_ETRADE_PREVIEW_DB", str(old))
    assert previews.get("1") is None  # opening upgrades the file
    with closing(sqlite3.connect(old)) as conn:
        assert "request_sha256" in {r[1] for r in conn.execute("PRAGMA table_info(previews)")}
