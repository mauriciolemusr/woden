"""v2 lane L10: the call builder end to end (inputs replaced), "not checked", dry run, the position plan, no order endpoint.

Offline. `woden_data.call.inputs` readers are replaced by plain functions. The fake clock is a fixed moment.
"""

import argparse
import datetime as dt
import json
import pathlib
import types

import pytest

from woden_data.call import build, inputs, plan, render
from woden_data.call import options as opt
from woden_data.commands import call_build
from woden_data.errors import UsageError

NOW = dt.datetime(2026, 11, 24, 15, 0, tzinfo=dt.timezone.utc)  # Tuesday 09:00 CT
TODAY = dt.date(2026, 11, 24)


def bars(n=300):
    out, day, price = [], dt.date(2025, 6, 1), 20.0
    for i in range(n):
        price += 0.1 if i % 6 else -0.2
        out.append({"date": (day + dt.timedelta(days=i)).isoformat(), "open": price, "high": price + 0.5, "low": price - 0.5, "close": price, "volume": 1})
    return out


def chart():
    rows = bars()
    return {"rows": rows, "closes": [r["close"] for r in rows], "warnings": [], "tech": {
        "symbol": "GME", "source": "yahoo_chart", "asOf": "2026-11-23", "close": 27.0, "atr14": 1.0, "rsi14": 60.0,
        "sma": {"20": 26.0, "50": 25.0, "200": 22.0}, "trend": {"label": "uptrend"}, "volume": {"ratio": 1.2},
        "lastPrice": {"value": 27.0, "time": 1}, "range52w": {"high": 28.0, "low": 17.0},
        "levels": {"support": [{"price": 25.5}, {"price": 24.0}], "resistance": [{"price": 29.0}, {"price": 31.0}]}}}


QUOTE = {"symbol": "GME", "name": "GameStop", "price": 27.0, "bid": 26.98, "ask": 27.02, "quoteStatus": "REALTIME", "session": "regular",
         "asOf": "2026-11-24T09:00:00-06:00", "nextEarningDate": dt.date(2026, 12, 8), "source": "E*TRADE quotes"}
ACCOUNT = {"accountValue": 5000.0, "settledCash": 3800.0, "optionLevel": "LEVEL_2", "optionRoom": 400.0, "optionPct": 10.0,
           "asOf": "2026-11-24T09:00:01-06:00", "source": "E*TRADE balance + portfolio-state"}


def chain_rows(right="CALL"):
    def leg(strike, bid, ask, delta):
        return {"strikePrice": strike, "bid": bid, "ask": ask, "openInterest": 300, "OptionGreeks": {"delta": delta, "iv": 0.6}}

    pairs = [{"Call": leg(k, b, a, d), "Put": leg(k, b, a, -d)} for k, b, a, d in [(25.0, 3.0, 3.2, 0.7), (27.5, 1.4, 1.6, 0.46), (30.0, 0.4, 0.5, 0.2)]]
    return opt.rows_of([{"date": "2026-12-24", "quoteType": "REALTIME", "timeStamp": 1795467601, "pairs": pairs}], right, TODAY)


@pytest.fixture
def live(monkeypatch, tmp_path):
    """All readers answer. Returns a dict the test can edit before the build."""
    state = {"quote": (QUOTE, None), "chart": (chart(), None), "account": (ACCOUNT, None), "events": ([], None)}
    monkeypatch.setattr(inputs, "read_quote", lambda *a: state["quote"])
    monkeypatch.setattr(inputs, "read_chart", lambda *a: state["chart"])
    monkeypatch.setattr(inputs, "read_account", lambda *a: state["account"])
    monkeypatch.setattr(inputs, "read_account_file", lambda *a: (None, "no stored file"))
    monkeypatch.setattr(inputs, "read_chain", lambda sym, right, *a: (chain_rows(right), None))
    monkeypatch.setattr(inputs, "read_events", lambda *a: state["events"])
    monkeypatch.setattr(inputs, "read_report_date", lambda *a: (None, "no stored calendar"))
    # v2 fix 4-7 readers: offline answers (the v2fix tests give them real values)
    monkeypatch.setattr(inputs, "read_history", lambda ctx, sym, rows: (rows, None))
    monkeypatch.setattr(inputs, "read_bucket_tags", lambda *a: {})
    monkeypatch.setattr(inputs, "read_nasdaq_day", lambda *a: (None, "offline"))
    monkeypatch.setattr(inputs, "estimate_report_date", lambda *a: (None, "offline"))
    monkeypatch.setattr(inputs, "read_report_moves", lambda *a: (None, "offline"))
    monkeypatch.setattr(inputs, "read_straddle", lambda *a: (None, "offline"))
    monkeypatch.setenv("WODEN_CALL_DB", str(tmp_path / "call.sqlite"))
    monkeypatch.setenv("WODEN_CALL_PLAN_DIR", str(tmp_path / "plans"))
    return state


def spec(direction="buy", **kw):
    base = dict(symbol="GME", direction=direction, horizon_days=20, reason="squeeze setup", kill_facts=["guidance cut"], confidence="high",
                confidence_reason="three signals agree", account="1744")
    return build.Spec(**{**base, **kw})


def test_share_call_has_every_line_and_the_size_math(live):
    call = build.build_call(None, spec(), NOW)
    text = "\n".join(render.lines(call))
    for label in ("The call:", "Entry:", "Target:", "Cut level:", "Size:", "Vehicle:", "Events:", "History (info):"):
        assert label in text
    # entry hi 27.0, cut = first support 1+ ATR... 25.5 (1.5 below), targets 29.0 and 31.0 (2+ ATR above)
    assert call["cut"]["price"] == 25.5 and [t["price"] for t in call["targets"]] == [29.0, 31.0]
    # growth: 1.5% of 5000 = 75; loss per share 27.0 - 25.5 = 1.5 -> 50 shares; cash cap (3800 - 250) / 27 = 131
    assert call["size"]["qty"] == 50 and call["size"]["lossAtCut"] == 75.0
    assert call["riskReward"] == 1.33 and call["ready"] and "GameStop (GME)" in text
    assert call["events"]["report"]["where"] == "inside the hold"
    assert call["price"]["source"] == "E*TRADE quotes" and call["price"]["asOf"]


def test_call_option_uses_the_chain_and_model(live):
    call = build.build_call(None, spec("call"), NOW)
    v = call["vehicle"]
    assert (v["strike"], v["expiry"], v["mid"]) == (27.5, "2026-12-24", 1.5)  # delta 0.46 is nearest 0.45
    assert call["size"]["contracts"] == 1 and call["size"]["premium"] == 150.0 and call["bucket"] == "options"
    assert v["modelValueAtTarget"] > 1.5 > v["modelValueAtCut"]
    assert "Vehicle: CALL 2026-12-24 strike 27.5" in "\n".join(render.lines(call))


def test_missing_inputs_still_build_and_say_not_checked(live):
    live["quote"] = (None, "E*TRADE token is not active")
    live["account"] = (None, "no --account given (last 4 digits)")
    live["events"] = (None, "economic calendar failed (ConfigError)")
    call = build.build_call(None, spec(), NOW)  # no raise
    text = "\n".join(render.lines(call))
    assert "Not checked: live quote: E*TRADE token is not active" in text
    assert "Not checked: account value and settled cash" in text
    assert "Not checked: economic calendar" in text
    assert call["price"]["source"] == "yahoo_chart lastPrice"  # the price falls back to the chart source and says so
    assert call["size"]["qty"] is None and not call["ready"] and "size" in call["missingForCall"]
    assert "Size: not checked: size" in text


def test_no_chart_and_no_chain_do_not_stop_the_put(live, monkeypatch):
    live["chart"] = (None, "daily bars failed (SourceError)")
    monkeypatch.setattr(inputs, "read_chain", lambda *a: (None, "no option chain"))
    call = build.build_call(None, spec("put"), NOW)
    text = "\n".join(render.lines(call))
    assert "Not checked: option chain: no option chain" in text and "Not checked: 2-year line" in text and "Chart: not checked" in text
    assert call["ready"] is False and "Vehicle: not checked: option contract" in text


def test_a_cost_above_settled_cash_is_not_ready(live):
    live["account"] = ({**ACCOUNT, "settledCash": 100.0}, None)
    call = build.build_call(None, spec("call"), NOW)  # 1 contract = $150
    assert call["ready"] is False and any("cannot be paid" in p for p in call["levelProblems"])


def parse(argv):
    p = argparse.ArgumentParser()
    call_build.add_arguments(p)
    return p.parse_args(argv)


def ctx():
    return types.SimpleNamespace(now=lambda: NOW, deadline=types.SimpleNamespace(remaining=lambda: 90.0))


def test_dry_run_buy_and_put_send_nothing_and_store_nothing(live):
    buy = call_build.run(parse(["GME", "--direction", "buy", "--horizon-days", "20", "--reason", "r", "--kill", "k", "--dry-run"]), ctx())
    put = call_build.run(parse(["GME", "--direction", "put", "--horizon-days", "20", "--reason", "r", "--kill", "k", "--dry-run"]), ctx())
    t1, t2 = buy.data["ticket"], put.data["ticket"]
    assert (t1["type"], t1["action"], t1["qty"], t1["limit"]) == ("EQ", "BUY", 50, 27.0)
    assert (t2["type"], t2["right"], t2["strike"], t2["qty"]) == ("OPTN", "PUT", 27.5, 1)
    for t in (t1, t2):
        assert t["placed"] is False and t["sent"] is False
    assert buy.data["sentToBroker"] == put.data["sentToBroker"] == 0
    assert not pathlib.Path(plan.db_path()).exists()  # a dry run stores nothing


def test_call_is_stored_and_placed_writes_the_position_plan(live, tmp_path):
    res = call_build.run(parse(["GME", "--direction", "put", "--horizon-days", "20", "--reason", "thesis words", "--kill", "guidance raise", "--cut", "29"]), ctx())
    call_id = res.data["call"]["callId"]
    assert plan.count_calls() == 1 and plan.get_call(call_id)[1] == "made"
    placed = call_build.run(parse(["--placed", call_id, "--fill-price", "1.55", "--qty", "1"]), ctx())
    body = json.loads(pathlib.Path(placed.data["planPath"]).read_text())
    assert (body["cut"]["stockPrice"], body["fill"], body["premiumAlertPct"]) == (29.0, {"price": 1.55, "qty": 1.0, "unit": "contracts"}, -50.0)
    assert body["thesis"] == "thesis words" and body["killFacts"] == ["guidance raise"] and body["option"]["right"] == "PUT"
    assert plan.get_call(call_id)[1] == "placed" and placed.data["sentToBroker"] == 0
    with pytest.raises(UsageError, match="already placed"):
        call_build.run(parse(["--placed", call_id, "--fill-price", "1.55", "--qty", "1"]), ctx())
    with pytest.raises(UsageError, match="no stored call"):
        call_build.run(parse(["--placed", "nope", "--fill-price", "1", "--qty", "1"]), ctx())


def test_command_rejects_bad_input(live):
    for argv in (["GME", "--direction", "buy"], ["GME", "--direction", "buy", "--horizon-days", "5", "--bucket", "options"],
                 ["GME", "--direction", "put", "--horizon-days", "5", "--bucket", "safe"]):
        with pytest.raises(UsageError):
            call_build.run(parse(argv), ctx())
    with pytest.raises(UsageError):
        call_build.run(parse(["--placed", "x", "--fill-price", "0", "--qty", "1"]), ctx())


def test_no_module_of_the_lane_reaches_an_order_endpoint():
    """Static check on the code (not on the words in docstrings): no import of an order module, no call of an order function."""
    import ast

    root = pathlib.Path(call_build.__file__).parents[1]
    files = [*(root / "call").glob("*.py"), root / "commands" / "call_build.py"]
    banned = {"place", "preview", "previews", "orders", "cancel", "gate_order", "woden_etrade"}
    seen = set()
    for f in files:
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                seen |= {part for a in node.names for part in a.name.split(".")}
            elif isinstance(node, ast.ImportFrom):
                seen |= set((node.module or "").split(".")) | {a.name for a in node.names}
            elif isinstance(node, ast.Attribute):
                seen.add(node.attr)
            elif isinstance(node, ast.Name):
                seen.add(node.id)
    assert not (banned & seen), banned & seen
