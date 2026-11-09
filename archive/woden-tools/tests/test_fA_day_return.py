"""fA: the day return comes from the broker's day gain, never from two saved account values. Offline."""
from datetime import datetime, timezone

import pytest

from woden_etrade import portfolio_state as ps

NOW = datetime(2026, 11, 9, 23, 0, tzinfo=timezone.utc)


def bal(total):
    return {"accountId": "123456789", "totalAccountValue": total, "cashBalance": total, "cashAvailableForInvestment": total}


def stock(sym, mv, day):
    return {"quantity": 10, "marketValue": mv, "daysGain": day, "positionType": "LONG",
            "Product": {"symbol": sym, "securityType": "EQ"}}


def day(positions, total, totals=None):
    port = {"positions": positions}
    if totals is not None:
        port["totals"] = totals
    s, w = ps.compute(bal(total), port, None, NOW)
    return s["day"], s, w


def test_all_cash_account_day_return_is_zero():
    d, s, _ = day([], 2892.11)
    assert (d["gainUsd"], d["returnPct"], d["startValueUsd"]) == (0.0, 0.0, 2892.11)
    assert "today +0.00%" in s["lines"][0]


def test_money_market_sweep_is_not_return():
    b = {**bal(2892.11), "Cash": {"moneyMktBalance": 900.00}, "cashBalance": 1094.9}
    s, _ = ps.compute(b, {"positions": [], "totals": {"todaysGainLoss": 0}}, None, NOW)
    assert s["day"]["returnPct"] == 0.0


def test_positions_day_gain_gives_the_expected_percent():
    d, _, _ = day([stock("XOM", 600.0, 12.0), stock("CVX", 400.0, -2.0)], 2010.0)
    assert d["gainUsd"] == 10.0 and d["startValueUsd"] == 2000.0 and d["returnPct"] == 0.5
    assert d["source"] == "position daysGain"


def test_deposit_is_not_return():
    base, _, _ = day([stock("XOM", 1000.0, 20.0)], 2020.0)  # start value 2000
    with_dep, _, _ = day([stock("XOM", 1000.0, 20.0)], 2320.0)  # +300 deposit, same broker day gain
    assert base["gainUsd"] == with_dep["gainUsd"] == 20.0  # the dollar return does not move
    assert with_dep["returnPct"] == round(20.0 / 2300.0 * 100, 2)  # deposit only enlarges the start value
    cash_only, _, _ = day([], 2300.0)  # deposit alone on an all-cash account: 0.00%
    assert cash_only["returnPct"] == 0.0


def test_missing_position_gain_falls_back_to_totals_then_null():
    pos = {"quantity": 1, "marketValue": 500.0, "Product": {"symbol": "XOM", "securityType": "EQ"}}
    d, _, w = day([pos], 1010.0, totals={"todaysGainLoss": 10.0})
    assert d["source"] == "totals.todaysGainLoss" and d["returnPct"] == 1.0 and w
    d, _, w = day([pos], 1010.0)
    assert d["returnPct"] is None and d["gainUsd"] is None and w


# ---- scorekeeper (Woden scripts, not in git; skipped when missing)
import argparse
import importlib.util
import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "scripts"))
from _woden_scripts import need  # noqa: E402


def _sk():
    spec = importlib.util.spec_from_file_location("scorekeeper_fA", need("scorekeeper.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_scorekeeper_today_is_live_not_a_mark_difference(tmp_path, monkeypatch):
    """11/09 bug: the 11/06 mark was saved mid-session (2778.21); the close was 2892.12. Mark difference = +4.1%. Live = 0.00%."""
    sk = _sk()
    path = tmp_path / "woden.db"
    con = sqlite3.connect(path)
    sk.ensure_marks_table(con)
    con.executemany("INSERT INTO account_marks VALUES(?,?,?,?,?,?,?,?)", [
        ("2026-11-05", 2667.21, 0.0, 1, "t", "a", "a", None), ("2026-11-06", 2778.21, 0.0, 1, "t", "a", "a", None)])
    con.commit()
    con.close()
    monkeypatch.setattr(sk, "DB", str(path))
    monkeypatch.setattr(sk, "EOD_JSON", str(tmp_path / "none.json"))
    bars = [{"date": d, "close": 100.0, "adjClose": 100.0} for d in ("2026-11-05", "2026-11-06", "2026-11-09")]
    monkeypatch.setattr(sk, "_BARS", {"SPY": bars, "QQQ": bars})
    monkeypatch.setattr(sk, "now_ct", lambda: datetime(2026, 11, 9, 17, 0, tzinfo=sk.CT))
    calls = []

    def fake(exe, args, timeout=90):
        calls.append(args[0])
        if args[0] == "balance":
            return {"totalAccountValue": 2892.11}
        if args[0] == "transactions":
            return {"transactions": [], "truncated": False}
        if args[0] == "portfolio-state":  # old build: no `day` block -> fallback to portfolio totals
            return {"accountValue": 2892.11}
        if args[0] == "portfolio":
            return {"positions": [], "totals": {"todaysGainLoss": 0}}
        raise AssertionError(args)

    monkeypatch.setattr(sk, "tool_json", fake)
    r = sk.mode_account(argparse.Namespace(date=None))
    mark_diff = (2892.11 - 2778.21) / 2778.21
    assert mark_diff == pytest.approx(0.041, abs=1e-3)  # what was printed before the fix
    assert r["rows"][-1]["day_ret"] == 0.0 and r["today_live"]["returnPct"] == 0.0
    assert "TODAY (live broker pull): +0.00%" in sk.render(r)
    # live pull fails -> no day number, never the mark difference
    monkeypatch.setattr(sk, "tool_json", lambda exe, args, timeout=90: (_ for _ in ()).throw(RuntimeError("login needed"))
                        if args[0] in ("portfolio-state", "portfolio") else fake(exe, args, timeout))
    r = sk.mode_account(argparse.Namespace(date=None))
    assert r["rows"][-1]["day_ret"] is None and any("live return unavailable" in w for w in r["warnings"])


def test_scorekeeper_fallback_math():
    sk = _sk()
    d = sk.day_from_portfolio(2010.0, {"positions": [{"x": 1}], "totals": {"todaysGainLoss": 10.0}})
    assert d["returnPct"] == 0.5
    assert sk.day_from_portfolio(2892.11, {"positions": [], "totals": {}})["returnPct"] == 0.0
