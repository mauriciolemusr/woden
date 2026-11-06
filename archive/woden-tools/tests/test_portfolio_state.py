"""`portfolio-state` (80/20 tracker): the pure math, then the command with scripted E*TRADE replies. Read only."""

import json
from datetime import datetime, timezone

import pytest

from woden_etrade import cli
from woden_etrade import portfolio_state as ps
from woden_etrade.errors import ApiError, UsageError

from conftest import ok

NOW = datetime(2026, 11, 6, 18, 0, tzinfo=timezone.utc)
BALANCE = r"/v1/accounts/FAKEKEY_ONE/balance$"
PORTFOLIO = r"/v1/accounts/FAKEKEY_ONE/portfolio$"
PLAN = {"options_cap_pct": 20, "cash_cushion": 250, "slots": [
    {"name": "GME", "kind": "core", "symbols": ["GME"], "target_usd": 500},
    {"name": "ENERGY", "kind": "core", "symbols": ["XOM", "CVX"], "target_usd": 350},
    {"name": "RESERVE", "kind": "reserve", "symbols": ["SGOV"], "target_pct": 16}]}


def bal(total=2500.0, cash=285.0):
    return {"accountId": "123456789", "totalAccountValue": total, "cashBalance": cash, "cashAvailableForInvestment": cash}


def pos(sym, mv, option=False, qty=1, kind=None):
    p = {"quantity": qty, "marketValue": mv, "positionType": kind or "LONG",
         "Product": {"symbol": sym, "securityType": "OPTN" if option else "EQ"}}
    if option:
        p["symbolDescription"] = sym + " Dec 18 2026 $25 Call"
    return p


def state(positions, plan=PLAN, **kw):
    return ps.compute(bal(**kw), {"positions": positions}, plan, NOW)


def test_options_over_the_cap_means_no_new_options():
    s, w = state([pos("GME", 525.0, option=True, qty=6), pos("GME", 480.0, qty=20), pos("SGOV", 402.0, qty=4)])
    o = s["options"]
    assert (o["marketValue"], o["pct"], o["headroomUsd"], o["newOptionsAllowed"]) == (525.0, 21.0, -25.0, False)
    assert s["newOptionsAllowed"] is False and o["byUnderlying"] == {"GME": 525.0}
    assert s["stock"]["pct"] == 35.28 and s["stock"]["marketValue"] == 882.0
    assert s["asOf"].startswith("2026-11-06T13:00:00-05:00") and s["accountId"] == "****6789"


def test_under_the_cap_has_headroom_and_allows_new_options():
    s, _ = state([pos("GME", 300.0, option=True, qty=3), pos("XOM", 345.0, qty=3)])
    assert s["options"]["headroomUsd"] == 200.0 and s["newOptionsAllowed"] is True and s["options"]["pct"] == 12.0


def test_exactly_at_the_cap_has_no_room_for_premium():
    s, _ = state([pos("GME", 500.0, option=True)])
    assert s["options"]["headroomUsd"] == 0.0 and s["newOptionsAllowed"] is False


def test_cash_against_the_cushion():
    low, _ = state([pos("XOM", 345.0)], cash=200.0)
    fine, _ = state([pos("XOM", 345.0)], cash=285.0)
    assert (low["cash"]["cushionOk"], low["cash"]["aboveCushionUsd"]) == (False, -50.0)
    assert (fine["cash"]["cushionOk"], fine["cash"]["aboveCushionUsd"], fine["cash"]["pct"]) == (True, 35.0, 11.4)


def test_slot_weights_gaps_and_unslotted_names():
    s, w = state([pos("GME", 480.0, qty=20), pos("XOM", 345.0, qty=3), pos("SGOV", 402.0, qty=4), pos("KO", 165.0, qty=2)])
    by = {x["name"]: x for x in s["slots"]}
    assert by["GME"]["weightPct"] == 19.2 and by["GME"]["targetPct"] == 20.0 and by["GME"]["gapUsd"] == 20.0 and by["GME"]["status"] == "on_plan"
    assert by["ENERGY"]["gapUsd"] == 5.0 and by["RESERVE"]["targetUsd"] == 400.0 and by["RESERVE"]["status"] == "on_plan"
    assert [r["symbol"] for r in s["unslotted"]] == ["KO"] and any("outside every plan slot: KO" in x for x in w)


def test_slot_status_under_and_over():
    s, _ = state([pos("GME", 100.0, qty=4), pos("XOM", 900.0, qty=9)])
    by = {x["name"]: x["status"] for x in s["slots"]}
    assert by["GME"] == "under" and by["ENERGY"] == "over" and by["RESERVE"] == "under"


def test_no_plan_gives_null_slots():
    s, _ = state([pos("XOM", 345.0)], plan=None)
    assert s["slots"] is None and s["unslotted"] is None and "slots: no plan file" in s["lines"][3]


def test_missing_account_value_fails_closed():
    with pytest.raises(ApiError):
        ps.compute({"accountId": "1", "cashBalance": 5}, {"positions": []}, None, NOW)
    with pytest.raises(ApiError):
        ps.compute(bal(total=0), {"positions": []}, None, NOW)


def test_short_options_and_missing_values_warn():
    s, w = state([pos("GME", -100.0, option=True, qty=-1, kind="SHORT"), {"quantity": 1, "Product": {"symbol": "ZZZ", "securityType": "EQ"}}])
    assert s["options"]["marketValue"] == 100.0
    assert any("short option" in x for x in w) and any("ZZZ has no marketValue" in x for x in w)


def test_text_is_five_lines():
    s, _ = state([pos("GME", 525.0, option=True, qty=6), pos("XOM", 345.0, qty=3)])
    assert len(s["lines"]) == 5
    assert s["lines"][4] == "Options headroom $-25.00 | New options allowed: NO"


def test_plan_file_errors(tmp_path):
    with pytest.raises(UsageError):
        ps.load_plan(str(tmp_path / "missing.json"), explicit=True)
    plan, warn = ps.load_plan(str(tmp_path / "missing.json"), explicit=False)
    assert plan is None and "no plan file" in warn
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    with pytest.raises(UsageError):
        ps.load_plan(str(bad), explicit=True)
    noslots = tmp_path / "noslots.json"
    noslots.write_text("{}", encoding="utf-8")
    with pytest.raises(UsageError):
        ps.load_plan(str(noslots), explicit=True)


def test_the_sample_plan_loads():
    from pathlib import Path
    plan, warn = ps.load_plan(str(Path(__file__).parents[1] / "docs" / "portfolio-plan.sample.json"), explicit=True)
    assert warn is None and [s["name"] for s in plan["slots"]][0] == "GME" and plan["options_cap_pct"] == 20


# ---- the command, with scripted E*TRADE replies (GET only: any other route raises) ----
@pytest.fixture
def scripted(live, tmp_path):
    live.add(BALANCE, ok("ps_balance.json"))
    live.add(PORTFOLIO, ok("ps_portfolio.json"))
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps(PLAN), encoding="utf-8")
    return live, plan, tmp_path / "state.json"


def test_command_json_writes_the_state_file_and_masks_the_account(scripted, run):
    live, plan, out = scripted
    code, body, err = run("portfolio-state", "--account", "6789", "--plan", str(plan), "--out", str(out))
    assert code == 0 and err is None and body["command"] == "portfolio-state"
    d = body["data"]
    assert d["accountId"] == "****6789" and d["accountValue"] == 2500.0
    assert (d["options"]["marketValue"], d["options"]["pct"], d["options"]["headroomUsd"]) == (525.0, 21.0, -25.0)
    assert d["stock"]["marketValue"] == 1690.0 and d["stock"]["pct"] == 67.6
    assert d["cash"]["balance"] == 285.0 and d["cash"]["cushionOk"] is True and d["newOptionsAllowed"] is False
    assert [x["name"] for x in d["slots"]] == ["GME", "ENERGY", "RESERVE"] and [r["symbol"] for r in d["unslotted"]] == ["MNST", "AMZN", "KO"]
    assert abs(d["reconcileDiffUsd"]) < 0.01 and d["writtenTo"] == str(out)
    written = json.loads(out.read_text(encoding="utf-8"))
    assert written["options"]["pct"] == 21.0 and written["accountId"] == "****6789" and "123456789" not in out.read_text(encoding="utf-8")
    assert {c["method"] for c in live.calls} == {"GET"}  # read only
    assert not any("order" in p for p in live.paths())


def test_command_no_write_leaves_no_file(scripted, run):
    _, plan, out = scripted
    code, body, _ = run("portfolio-state", "--account", "6789", "--plan", str(plan), "--out", str(out), "--no-write")
    assert code == 0 and "writtenTo" not in body["data"] and not out.exists()


def test_command_text_mode_prints_five_lines(scripted, capsys):
    _, plan, out = scripted
    assert cli.main(["portfolio-state", "--account", "6789", "--plan", str(plan), "--out", str(out), "--text"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 5 and lines[1].startswith("Options 21.0% ($525.00") and lines[4].endswith("New options allowed: NO")
    assert out.exists()


def test_command_without_a_plan_warns_and_still_works(scripted, run, monkeypatch):
    _, _, out = scripted
    monkeypatch.setenv(ps.PLAN_ENV, str(out.parent / "nope.json"))
    code, body, _ = run("portfolio-state", "--account", "6789", "--out", str(out))
    assert code == 0 and body["data"]["slots"] is None and any("no plan file" in w for w in body["warnings"])


def test_command_bad_plan_is_a_usage_error(scripted, run):
    _, _, out = scripted
    code, body, err = run("portfolio-state", "--account", "6789", "--plan", str(out.parent / "nope.json"), "--out", str(out))
    assert (code, body, err["error"]) == (2, None, "usage")
