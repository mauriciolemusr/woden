"""fA: NO-SIGNAL is the neutral bottom state. SELLING only on its own entry signs. Offline fixtures."""
import datetime as dt
import importlib.util
import json

import pytest

from _woden_scripts import SCRIPTS, need

NOW = dt.datetime(2026, 11, 9, 11, 56, tzinfo=dt.timezone(dt.timedelta(hours=-6)))
PROMPT = SCRIPTS / "prompts" / "bottom-watch.md"
SCHEMA = SCRIPTS.parent / "workspace" / "schemas" / "woden-reports.v1.json"


def _load(name, file):
    spec = importlib.util.spec_from_file_location(name, need(file))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.fixture(scope="module")
def bs():
    return _load("bottom_state_fA", "bottom_state.py")


def quote(sym, px, pct=1.0):
    return {"symbol": sym, "price": px, "pctToday": pct, "stale": False, "asOf": "2026-11-09T11:56:00-06:00"}


def pack(spy=752.5, qqq=677.4, spy_pct=0.9, adv=60.0, broken=()):
    drivers = [{"symbol": s, "price": 1.0, "stale": False, "support": {"belowLow20Close": s in broken}}
               for s in ("NVDA", "MSFT", "AAPL", "AMZN", "GOOGL", "META", "AVGO")]
    pcs = [{"symbol": s, "status": "ok", "stale": False, "expiries": [{"dte": 0, "putCallVolume": 1.05}]}
           for s in ("SPY", "QQQ")]  # B9 not met
    return {"asOf": "2026-11-09T11:56:49-06:00", "indexes": [quote("SPY", spy, spy_pct), quote("QQQ", qqq, spy_pct)],
            "drivers": drivers, "putCall": pcs, "volumePace": [{"symbol": "SPY", "pace": 0.9, "stale": False}],
            "crossAsset": [quote("HYG", 77, 0.2), quote("LQD", 104, 0.1), quote("^TNX", 4.8, 0.4)],
            "breadth": {"market": {"advancingPct": adv}}, "missing_signals": [], "partial_signal_set": True}


def macro(vix=20.0, vix3m=21.0, vix_prev=20.5, vix3m_prev=21.5):
    def q(c, p):
        return {"close": c, "previousClose": p, "asOf": "2026-11-09T11:41:00-06:00"}
    return {"vix": q(vix, vix_prev), "vix3m": q(vix3m, vix3m_prev), "vix9d": q(19.0, 20.0)}


def test_up_day_with_no_rule_met_is_no_signal(bs):
    r = bs.evaluate(pack(), macro(), {"bottom_state": "SELLING"}, NOW)
    assert r["state"] == "NO-SIGNAL" and "NO-SIGNAL" in bs.STATES
    assert r["changed"] and r["changed_from"] == "SELLING"
    assert any("no state's entry rule is met" in x and "override" in x for x in r["reasons"])
    assert not any("selling signs" in x for x in r["reasons"])


@pytest.mark.parametrize("kw, mac, sign", [
    (dict(adv=22.0), macro(), "breadth < 30% up"),
    (dict(broken=("NVDA", "MSFT", "AAPL", "AMZN")), macro(), "4+ drivers broken"),
    (dict(), macro(vix=22.0, vix3m=21.0, vix_prev=21.5, vix3m_prev=21.0), "B6 backwardation"),
    (dict(spy=725.0, qqq=640.0, spy_pct=-0.5), macro(vix=21.0, vix3m=22.0, vix_prev=22.0), "B7 below a level"),
])
def test_selling_signs_give_selling_and_name_the_sign(bs, kw, mac, sign):
    r = bs.evaluate(pack(**kw), mac, {"bottom_state": "NO-SIGNAL"}, NOW)
    assert r["state"] == "SELLING"
    assert any(x.startswith("selling signs:") and sign in x for x in r["reasons"]), r["reasons"]


def test_no_signal_to_selling_is_a_state_change(bs):
    r = bs.evaluate(pack(adv=22.0), macro(), {"bottom_state": "NO-SIGNAL"}, NOW)
    assert r["state"] == "SELLING" and r["changed"] and r["changed_from"] == "NO-SIGNAL"


def test_schema_accepts_no_signal_in_bottom_state():
    if not SCHEMA.exists():
        pytest.skip("schema not found")
    vr = _load("validate_report_fA", "validate_report.py")
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    mb = schema["$defs"]["market-bottom"]["allOf"][1]["properties"]["bottom_state"]
    assert "NO-SIGNAL" in mb["enum"] and "type" not in mb
    for st in ("NO-SIGNAL", "SELLING", "BREAK-CONFIRMED"):
        assert vr.Checker(schema).errors(st, mb) == []
    assert vr.Checker(schema).errors("MAYBE", mb) != []


def test_prompt_defines_no_signal_and_its_alert_rule():
    t = PROMPT.read_text(encoding="utf-8") if PROMPT.exists() else pytest.skip("prompt not found")
    assert "NO-SIGNAL | SELLING | CAPITULATION" in t
    assert "- NO-SIGNAL: no state's entry rule" in t and "No buys beyond the normal plan" in t
    assert "override it with a written reason" in t
    assert "Entering NO-SIGNAL does NOT alert" in t and "exactly [SILENT]" in t
    assert "Leaving NO-SIGNAL for a real state" in t and "alerts as usual" in t
    assert "- SELLING: only when its own entry rule has signs met" in t


def test_watch_reader_ranks_no_signal_below_every_real_state():
    wr = _load("watch_reader_fA", "watch_reader.py")
    assert wr.STATE_ORDER[0] == "NO-SIGNAL" and wr.STATE_ORDER.index("SELLING") == 1
