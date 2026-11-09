"""Lane fB: `place` works only for a preview that gate_order.py authorised (src/woden_etrade/gate.py).

Fakes only: a scripted E*TRADE, a temp gate log, no real order, no network.
"""

import json
import os

import pytest

from woden_etrade import cli, clock, gate, orders, previews

from conftest import authorize_preview, ok
from test_orders import PLACE, posts, preview_id, route, world  # noqa: F401 - fixture


@pytest.fixture
def stored(run, world):  # noqa: F811
    pid = preview_id(run)
    route(world, PLACE, ok("orders/place_option.json"))
    world.calls.clear()
    return pid


def test_direct_place_without_a_gate_record_is_refused_and_sends_nothing(run, world, stored):
    code, out, err = run.raw("place", "--preview-id", stored, "--gate-token", "GUESS")
    assert (code, out, err["error"]) == (2, None, "usage")
    assert "no gate_order record" in err["reason"] and "gate_order.py" in err["reason"]
    assert world.calls == []
    assert previews.get(stored).status == "unused"  # the preview is not burned


def test_place_without_any_token_is_refused(run, world, stored):
    code, _, err = run.raw("place", "--preview-id", stored)
    assert code == 2 and "no gate token" in err["reason"]
    assert world.calls == [] and posts(world, PLACE) == []


def test_place_with_a_gate_record_goes_through_once(run, world, stored):
    token = authorize_preview(stored)
    code, out, err = run.raw("place", "--preview-id", stored, "--gate-token", token)
    assert code == 0, err
    assert out["data"]["orderId"] and len(posts(world, PLACE)) == 1
    again = run.raw("place", "--preview-id", stored, "--gate-token", token)  # one preview, one place
    assert again[0] == 2 and len(posts(world, PLACE)) == 1


def test_a_token_for_another_preview_is_refused(run, world, stored):
    authorize_preview(stored, token="OTHER", previewId="777")  # the record names another preview id
    code, _, err = run.raw("place", "--preview-id", stored, "--gate-token", "OTHER")
    assert code == 2 and "no gate_order record" in err["reason"] and world.calls == []


def test_a_gate_record_for_a_different_order_is_refused(run, world, stored):
    authorize_preview(stored, order={"symbol": "MNST", "type": "EQ", "action": "BUY", "qty": "1", "limit": 1.0})
    code, _, err = run.raw("place", "--preview-id", stored, "--gate-token", "TESTTOKEN0001")
    assert code == 2 and "different order" in err["reason"] and world.calls == []


def test_a_stale_gate_record_is_refused(run, world, stored):
    authorize_preview(stored, epoch=clock.now().timestamp() - 3600)
    code, _, err = run.raw("place", "--preview-id", stored, "--gate-token", "TESTTOKEN0001")
    assert code == 2 and "old" in err["reason"] and world.calls == []


def test_only_a_place_authorized_gate_order_record_counts(run, world, stored):
    authorize_preview(stored, result="DRY_RUN_PREVIEWED")
    authorize_preview(stored, token="T2", gate="pitch")
    for token in ("TESTTOKEN0001", "T2"):
        code, _, err = run.raw("place", "--preview-id", stored, "--gate-token", token)
        assert code == 2 and world.calls == []


def test_a_missing_gate_log_refuses(run, world, stored):
    code, _, err = run.raw("place", "--preview-id", stored, "--gate-token", "X")
    assert code == 2 and not os.path.exists(os.environ["WODEN_GATE_LOG"]) and world.calls == []


def test_the_place_function_has_no_default_for_the_token():
    import inspect

    sig = inspect.signature(orders.place_stored_preview)
    assert sig.parameters["gate_token"].default is inspect.Parameter.empty
    assert gate.AUTHORIZED == "PLACE_AUTHORIZED"
    assert cli.build_parser().parse_args(["place", "--preview-id", "1"]).gate_token is None
