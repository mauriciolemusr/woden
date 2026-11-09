"""Lane sA (2026-11-09): option spread is DATA ONLY. No refusal on spread %, no threshold in code. Live bid/ask stays mandatory.

Source: fleet/decisions.md 2026-11-09 05:55 (Mauricio 10/29 "No made up rules bro", 11/03 + 11/06 "check spread in real time").
Offline: chain rows, quotes and headroom are injected. The scripts live outside this repo (hermes profile).
"""
import datetime as dt
import importlib.util
import json
import sys
import time

import pytest

import fxc_helpers as x
import gate_helpers as h

pytestmark = pytest.mark.skipif(not h.available(), reason="Woden gate scripts not on this machine")
SCRIPTS = h.SCRIPTS
sys.path.insert(0, str(SCRIPTS))
MCHP = dict(bid=1.40, ask=3.03)   # MCHP Dec18 55P: 1.63 wide on mid 2.215 = 73.6%


def _load(name, file):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / file)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.fixture(scope="module")
def gp():
    return h.load("gate_pitch")


def test_mchp_73_pct_spread_passes_gate_pitch_liquidity_with_the_data_line(gp, tmp_path, monkeypatch):
    lines, refs, facts = x.run_option_bar(gp, tmp_path, monkeypatch, x.contract(**MCHP))
    t = lines["liquidity"]["text"]
    assert lines["liquidity"]["result"] == "PASS" and not any("[liquidity]" in r for r in refs)
    assert "spread 73.6% of mid, $163.00" in t and "strike OI" in t
    assert not any(w in t for w in ("max_spread", "flag", "over the"))


def test_spread_cost_scales_with_qty_and_is_logged_in_facts(gp, tmp_path, monkeypatch):
    _lines, _refs, facts = x.run_option_bar(gp, tmp_path, monkeypatch, x.contract(**MCHP), vehicle=dict(x.OPT, qty=3))
    assert facts["spread"]["spread_pct"] == pytest.approx(73.58, abs=0.05)
    assert facts["spread"]["spread_cost_usd"] == pytest.approx(489.0) and facts["spread"]["qty"] == 3


def test_oi_and_missing_quote_still_refuse(gp, tmp_path, monkeypatch):
    lines, _, _ = x.run_option_bar(gp, tmp_path / "a", monkeypatch, x.contract(oi=99, **MCHP))
    assert lines["liquidity"]["result"] == "REFUSE" and "strike OI 99" in lines["liquidity"]["text"]
    assert "spread 73.6% of mid" in lines["liquidity"]["text"]          # still printed next to the OI refusal
    lines, _, _ = x.run_option_bar(gp, tmp_path / "b", monkeypatch, x.contract(bid=0.0, ask=0.0))
    assert lines["liquidity"]["result"] == "REFUSE" and "no valid bid/ask" in lines["liquidity"]["text"]


def test_vehicle_check_armed_ok_when_only_the_spread_is_wide(tmp_path, monkeypatch):
    vc = _load("vehicle_check_sA", "vehicle_check.py")
    c = dict(x.contract(oi=344, **MCHP), iv=0.68)
    monkeypatch.setattr(vc.gp, "option_contract", lambda *a, **k: (c, None))
    monkeypatch.setattr(vc.gp, "options_headroom", lambda p: (578.42, "t", True, None))
    monkeypatch.setattr(vc.g, "stock_quote", lambda s: ({"All": {"bid": 58.34, "ask": 58.36}}, 1.0, None))
    root = x.scratch(tmp_path, x.REAL_PITCH)
    now = dt.datetime(2026, 11, 9, 9, 0, tzinfo=dt.timezone(dt.timedelta(hours=-6)))
    r = vc.check("MCHP", "PUT", 55.0, "2026-12-18", 1, 66.75, vc.g.root_paths(str(root)), now)
    assert r["armed_ok"] is True and r["reasons"] == []
    assert r["spread_pct_mid"] == pytest.approx(73.58, abs=0.05) and r["spread_pct_entry"] > 100
    assert r["spread_cost_usd"] == pytest.approx(163.0) and "max_spread_pct" not in r


def test_prescreen_keeps_a_wide_spread_contract_with_oi_and_cost_ok():
    ps = _load("r2_prescreen_sA", "r2_prescreen.py")
    today = dt.date(2026, 11, 9)
    wide = [{"strikePrice": 55, "bid": 1.40, "ask": 3.03, "openInterest": 344}]
    st, txt = ps.check_put("MCHP", 58.35, {"min_strike_oi": 100}, 578.42, today,
                           lambda s: (["2026-12-18"], None), lambda s, e, px: (wide, None))
    assert st == "pass" and "spread 73.6% of mid, $163 per contract" in txt and "OI 344" in txt
    thin = [{"strikePrice": 55, "bid": 1.40, "ask": 3.03, "openInterest": 40}]       # OI still skips
    st, txt = ps.check_put("MCHP", 58.35, {"min_strike_oi": 100}, 578.42, today,
                           lambda s: (["2026-12-18"], None), lambda s, e, px: (thin, None))
    assert st == "fail" and "OI>=100" in txt and "spread is data" in txt
    assert "max_spread_pct_mid" not in ps.DEFAULTS


@pytest.fixture(scope="module")
def go():
    return _load("gate_order_sA", "gate_order.py")


def _order_root(tmp_path, go):
    root = tmp_path / "woden"
    (root / "workspace" / "governance").mkdir(parents=True)
    (root / "fleet").mkdir()
    (root / "workspace" / "governance" / "gate-log.jsonl").write_text(
        json.dumps({"gate": "pitch", "sym": "TEST", "result": "PASS", "epoch": time.time(), "token": "t",
                    "vehicle": {"type": "EQ", "qty": 100, "limit": 10.5}}) + "\n")
    (root / "fleet" / "decisions.md").write_text('- %s 09:00 | TEST | Owner: "yes buy it" | Meaning: approved\n' % go.g.now().date().isoformat())
    return root


def _run_order(go, root, monkeypatch, capsys, quote):
    monkeypatch.setattr(go.g, "stock_quote", lambda s: quote)
    rc = go.main(["--account", "1744", "--symbol", "TEST", "--type", "EQ", "--action", "BUY", "--qty", "100", "--limit", "10.5",
                  "--term", "DAY", "--reason", "sA spread data test run", "--dry-run", "--no-preview", "--root", str(root)])
    out = capsys.readouterr().out
    return rc, out, [json.loads(l) for l in (root / "workspace/governance/gate-log.jsonl").read_text().splitlines()]


def test_gate_order_record_and_line_carry_spread_pct_and_cost_and_a_wide_spread_does_not_refuse(go, tmp_path, monkeypatch, capsys):
    root = _order_root(tmp_path, go)
    rc, out, log = _run_order(go, root, monkeypatch, capsys, ({"All": {"bid": 8.0, "ask": 13.0}}, 1.0, None))   # 47.6% wide, limit at the mid
    assert rc == 0, out
    assert "spread 47.62% / spread_cost_usd 500.00" in out
    f = log[-1]["facts"]
    assert log[-1]["result"] == "DRY_RUN_OK" and f["spread_pct"] == pytest.approx(47.62, abs=0.01) and f["spread_cost_usd"] == 500.0
    r, prob = go.check_spread(1.40, 3.03, 2.215, "BUY", 1, 100)       # an option: x100 per contract
    assert prob is None and r["facts"]["spread_cost_usd"] == 163.0 and r["facts"]["spread_pct"] == pytest.approx(73.58, abs=0.05)


def test_stale_and_missing_quote_still_fail_closed(go, tmp_path, monkeypatch, capsys):
    root = _order_root(tmp_path, go)
    rc, out, _ = _run_order(go, root, monkeypatch, capsys, ({"All": {"bid": 10.0, "ask": 10.1}}, 900.0, None))
    assert rc == 3 and "stale" in out
    rc, out, _ = _run_order(go, root, monkeypatch, capsys, (None, None, "quote pull failed: boom"))
    assert rc == 3 and "fail closed" in out
    assert go.check_spread(None, 10.1, 10.05)[0] is None   # no bid/ask: no result, a problem
