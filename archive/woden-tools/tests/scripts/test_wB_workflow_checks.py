"""Lane wB: workflow check scripts (trade, position-check, handoff, weekly-signal-review). Offline fixtures only.

Each check: PASS on a good sample, FAIL on a shallow one. The scripts live outside git (Woden profile scripts).
"""
import datetime as dt
import importlib.util
import json
import os
import subprocess
import sys

import pytest

from _woden_scripts import SCRIPTS, need


def load(name):
    p = need(name + ".py")
    spec = importlib.util.spec_from_file_location(name, p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def run_cli(name, *args, env=None):
    need(name + ".py")
    e = dict(os.environ, **(env or {}))
    e.pop("PYTHONPATH", None)
    return subprocess.run([sys.executable, "-I", str(SCRIPTS / (name + ".py")), *args], capture_output=True, text=True, env=e, timeout=60)


# ------------------------------------------------------------------ wf_check_trade
SPREAD = "bid 1.7500 / ask 1.8900 / mid 1.8200 / spread 7.69% / spread_cost_usd 14.00 / limit 1.8200"
START = "[  0.0s] START     buy GME OPTN x1 CALL 25 2026-12-18 (owner trade) | Mon 2026-11-09 08:41 | DRY-RUN"
QUOTE = "[  0.6s] QUOTE     GME bid 1.75 / ask 1.89 -> limit 1.82 (mid 1.820 -> nearest tick inside the spread)"
START_CT = START.replace("08:41 |", "08:41 CT |")
DRY = "\n".join([
    START_CT, QUOTE,
    "[  3.2s] GATE      GATE_ORDER SPREAD OK: " + SPREAD,
    "[  3.2s] GATE      GATE_ORDER DRY-RUN BUY_OPEN GME previewId=503805780200 (gates passed, NOT placed). Estimate: {}",
    "[  3.2s] STOP      dry-run complete: gates passed, preview shown, NOTHING placed (use --place only with Mauricio's go)",
])
FULL = "\n".join([
    START_CT.replace("DRY-RUN", "PLACE"), QUOTE,
    "[  3.2s] GATE      GATE_ORDER SPREAD OK: " + SPREAD,
    "[  4.0s] GATE      GATE_ORDER PLACED BUY_OPEN GME x1 @ 1.82 orderId=7001",
    "[  4.9s] STATUS    order 7001 OPEN",
    "[  7.0s] STATUS    order 7001 EXECUTED qty 1",
    "[  7.0s] FINAL     order 7001 EXECUTED",
])


def test_trade_full_chain_passes():
    t = load("wf_check_trade")
    assert t.check(FULL) == (True, [])


def test_trade_dry_run_passes_only_with_flag():
    t = load("wf_check_trade")
    assert t.check(DRY, dry_run_ok=True) == (True, [])
    ok, why = t.check(DRY)
    assert not ok and any("step 3 missing" in w for w in why)


def test_trade_shallow_place_without_spread_or_gate_fails():
    t = load("wf_check_trade")
    shallow = "[  0.0s] START buy GME x1\n[  4.0s] GATE      GATE_ORDER PLACED BUY GME x1 @ 1.82 orderId=7001\n[  7.0s] FINAL     order 7001 EXECUTED"
    ok, why = t.check(shallow)
    text = "\n".join(why)
    assert not ok
    assert "step 1 missing" in text and "no asOf CT" in text and "step 4 missing" in text


def test_trade_out_of_order_names_the_step():
    t = load("wf_check_trade")
    lines = FULL.splitlines()
    swapped = "\n".join(lines[:2] + [lines[3], lines[2]] + lines[4:])  # PLACED before the SPREAD OK line
    ok, why = t.check(swapped)
    assert not ok and any(w.startswith("order:") and "place" in w for w in why)


def test_trade_refused_gate_and_bad_math_fail():
    t = load("wf_check_trade")
    refused = FULL.replace("GATE_ORDER SPREAD OK:", "GATE_ORDER REFUSED BUY GME -- nothing sent to E*TRADE: SPREAD:")
    assert any("gate refused" in w for w in t.check(refused)[1])
    crooked = FULL.replace("mid 1.8200", "mid 1.9500")
    assert any("mid 1.95 is not" in w for w in t.check(crooked)[1])


def test_trade_filled_claim_needs_executed():
    t = load("wf_check_trade")
    open_final = FULL.replace("FINAL     order 7001 EXECUTED", "FINAL     order 7001 OPEN")
    assert t.check(open_final, message="Order filled at 1.82.")[0] is False
    assert t.check(open_final, message="Order placed, still open.")[0] is True


def test_trade_cli_exit_codes(tmp_path):
    need("wf_check_trade.py")
    good, bad = tmp_path / "good.txt", tmp_path / "bad.txt"
    good.write_text(FULL, encoding="utf-8")
    bad.write_text("[  0.0s] STOP nothing", encoding="utf-8")
    r = run_cli("wf_check_trade", "--file", str(good), "--no-stamp")
    assert r.returncode == 0 and r.stdout.startswith("PASS trade")
    r = run_cli("wf_check_trade", "--file", str(bad), "--no-stamp")
    assert r.returncode == 1 and r.stdout.startswith("FAIL trade") and "- step 1 missing" in r.stdout


# ------------------------------------------------------------------ wf_check_position_check
NOW = dt.datetime(2026, 11, 9, 12, 40, tzinfo=dt.timezone(dt.timedelta(hours=-6)))
PULL = "LIVE PULL woden-etrade portfolio 2026-11-09T12:35:00-06:00"
ANSWER = "**Positions**\n- NVDA: 10 shares, cost $1,200, P&L +$85.50 (+7.1%)\n- Options share 14% of the account (cap 20%). Account ****1744.\n"


def test_position_stamped_answer_passes():
    p = load("wf_check_position_check")
    assert p.check(PULL + "\n" + ANSWER, NOW) == (True, [])


def test_position_numbers_without_stamp_fail():
    p = load("wf_check_position_check")
    ok, why = p.check(ANSWER, NOW)
    assert not ok and "no live pull stamp" in why[0] and "position number line" in why[1]
    assert p.check("Nothing to report. The market is open.\n", NOW)[0] is True  # no position number, no stamp needed


@pytest.mark.parametrize("stamp,needle", [
    ("LIVE PULL woden-etrade portfolio 2026-11-09T11:50:00-06:00", "50 min old"),
    ("LIVE PULL woden-etrade portfolio from portfolio_state.json 2026-11-09T12:39:00-06:00", "cached or old source"),
    ("LIVE PULL woden-etrade portfolio", "no time CT"),
    ("LIVE PULL woden-etrade portfolio 2026-11-09 12:39 CT", None),   # CT form is accepted
])
def test_position_stamp_age_source_time(stamp, needle):
    p = load("wf_check_position_check")
    ok, why = p.check(stamp + "\n" + ANSWER, NOW)
    if needle is None:
        assert ok
    else:
        assert not ok and needle in why[0]


def test_position_account_id_must_be_masked():
    p = load("wf_check_position_check")
    ok, why = p.check(PULL + "\nAccount 12345678 holds NVDA 10 shares.\n", NOW)
    assert not ok and any("not masked" in w for w in why)
    assert p.check(PULL + "\nAccount x1744 holds NVDA 10 shares.\n", NOW)[0] is True


# ------------------------------------------------------------------ wf_check_handoff
AGENTS = [{"id": "a29bc2d7", "sessionId": "a29bc2d7-c827-4118-a954-a5ba2db2a1f6", "name": "pb main", "state": "stopped"}]


@pytest.fixture
def env(tmp_path):
    notes = tmp_path / "fleet" / "notes"
    notes.mkdir(parents=True)
    (notes / "geass.md").write_text("- 2026-11-09 12:25 CT | WORKFLOW-CHECKS started in lane wB\n", encoding="utf-8")
    spec = tmp_path / "fleet" / "pending" / "spec.md"
    spec.parent.mkdir(parents=True)
    spec.write_text("spec", encoding="utf-8")
    return dict(roots=[str(tmp_path)], notes_dir=str(notes), spec=str(spec).replace("\\", "/"))


def test_handoff_claims_with_evidence_pass(env):
    h = load("wf_check_handoff")
    text = (f"- Started: the build, agent a29bc2d7 running.\n"
            f"- Done: the spec is written. {env['spec']}\n"
            f"  Notes: WORKFLOW-CHECKS started in lane wB\n")
    ok, why = h.check(text, AGENTS, env["roots"], env["notes_dir"])
    assert (ok, why) == (True, [])


def test_handoff_claims_without_evidence_each_listed(env):
    h = load("wf_check_handoff")
    text = ("- Started: the fix is underway.\n"
            "- Done: the tool is shipped.\n"
            "- Started: second job, agent deadbeef01 is on it.\n"
            "- Done: spec at fleet/pending/missing.md\n"
            "Done when the suite is green.\n")  # 'done when' is not a claim
    ok, why = h.check(text, AGENTS, env["roots"], env["notes_dir"])
    assert not ok and len(why) == 4
    assert "started needs a valid agent id" in why[0]
    assert "done needs an existing file path" in why[1] and "notes line" in why[1]
    assert "deadbeef01 is not in the agents list" in why[2]
    assert "file path does not exist" in why[3]


def test_handoff_agent_lookup_is_injectable(env):
    h = load("wf_check_handoff")
    calls = []
    ok, _ = h.check("- Started: agent a29bc2d7\n", lambda: calls.append(1) or AGENTS, env["roots"], env["notes_dir"])
    assert ok and calls == [1]
    ok, why = h.check("- Started: agent a29bc2d7\n", lambda: None, env["roots"], env["notes_dir"])
    assert not ok and "cannot read" in why[0]


# ------------------------------------------------------------------ wf_check_weekly_signal_review
GRID = ("| Signal type | Short (1-5d) | Medium | Long | n |\n|---|---|---|---|---|\n"
        "| Bottom-watch | 3/5 hit | 2/4 | n/a: no data yet | 9 |\n| Scout ARMED | 4/6 | 1/3 | 0/1 | 10 |\n")


def test_weekly_grid_passes_and_prints_partial(tmp_path):
    w = load("wf_check_weekly_signal_review")
    assert w.check(GRID) == (True, [])
    f = tmp_path / "w.md"
    f.write_text(GRID, encoding="utf-8")
    r = run_cli("wf_check_weekly_signal_review", "--file", str(f), "--no-stamp")
    assert r.returncode == 0 and "PARTIAL: grid shape only" in r.stdout


def test_weekly_shallow_grids_fail():
    w = load("wf_check_weekly_signal_review")
    ok, why = w.check(GRID.replace("| 2/4 |", "|  |").replace("0/1", "n/a"))
    assert not ok and len(why) == 2 and "no medium cell" in why[0] and "no long cell" in why[1]
    ok, why = w.check("| Signal type | Short | Long |\n|---|---|---|\n| X | a | b |\n")
    assert not ok and "no medium horizon column" in why[0]
    assert w.check("No table here, just prose.")[0] is False


# ------------------------------------------------------------------ stamp
def test_checks_write_a_stamp_when_the_lib_exists(tmp_path):
    need("workflow_stamp.py")
    good = tmp_path / "w.md"
    good.write_text(GRID, encoding="utf-8")
    r = run_cli("wf_check_weekly_signal_review", "--file", str(good), env={"WODEN_STAMP_DIR": str(tmp_path / "stamps")})
    assert r.returncode == 0 and "STAMP weekly-signal-review" in r.stdout
    files = list((tmp_path / "stamps").glob("weekly-signal-review-*.json"))
    assert len(files) == 1 and json.loads(files[0].read_text(encoding="utf-8"))["result"] == "PASS"
