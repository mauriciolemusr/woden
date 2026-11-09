"""scorekeeper.py: account TWR, per-source, vehicles, calibration, NO accuracy, weekly. Offline (scratch DB, stub tools)."""
import argparse
import datetime as dt
import importlib.util
import json
import sqlite3
from zoneinfo import ZoneInfo

import pytest

from _woden_scripts import need


def _load(name):
    spec = importlib.util.spec_from_file_location(name, need(f"{name}.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


sk = _load("scorekeeper")
fc = _load("format_check")
CT = ZoneInfo("America/Chicago")


def ms(date, hour=2):
    return int(dt.datetime.fromisoformat(f"{date}T{hour:02d}:00:00").replace(tzinfo=CT).timestamp() * 1000)


def bars(series):
    return [{"date": d, "close": c, "adjClose": c} for d, c in series]


SPY = bars([("2026-11-05", 100.0), ("2026-11-06", 101.0), ("2026-11-09", 102.0), ("2026-11-10", 103.0),
            ("2026-11-12", 104.0)])
QQQ = bars([("2026-11-05", 200.0), ("2026-11-06", 202.0), ("2026-11-09", 204.0)])


@pytest.fixture
def db(tmp_path, monkeypatch):
    path = tmp_path / "woden.db"
    con = sqlite3.connect(path)
    con.executescript("""
    CREATE TABLE picks(id INTEGER PRIMARY KEY, scan_id TEXT, scan_time TEXT, symbol TEXT, side TEXT, tags TEXT);
    CREATE TABLE pick_outcomes(pick_id INT, horizon INT, target_date TEXT, stock_ret_pct REAL, opt_ret_pct REAL,
                               as_of TEXT, PRIMARY KEY(pick_id, horizon));
    CREATE TABLE pick_marks(pick_id INT, date TEXT, stock_high REAL, stock_low REAL, PRIMARY KEY(pick_id, date));
    CREATE TABLE research_log(id INTEGER PRIMARY KEY, symbol TEXT, verdict TEXT, researched_at TEXT, note TEXT);
    CREATE TABLE trades(id INTEGER PRIMARY KEY, sym TEXT, side TEXT, qty INT, entry_px REAL, pnl REAL, pnl_pct REAL,
                        status TEXT, qty_shares REAL, cost_basis REAL);
    """)
    con.commit()
    con.close()
    monkeypatch.setattr(sk, "DB", str(path))
    monkeypatch.setattr(sk, "_BARS", {"SPY": SPY, "QQQ": QQQ})
    return path


def run(db, sql, rows):
    con = sqlite3.connect(db)
    con.executemany(sql, rows)
    con.commit()
    con.close()


# ---- pure math
def test_dietz_removes_deposit():
    assert sk.modified_dietz(1000, 1300, 300) == 0.0
    assert sk.modified_dietz(1000, 1100, 0) == pytest.approx(0.10)
    assert sk.modified_dietz(0, 100, 0) is None


def test_chain_twr_compounds_and_ignores_flows():
    rows = sk.chain_twr([{"date": "a", "value": 1000}, {"date": "b", "value": 1100, "net_flow": 0},
                         {"date": "c", "value": 1550, "net_flow": 300}])
    assert rows[1]["twr_cum"] == pytest.approx(0.10)
    assert rows[2]["day_ret"] == pytest.approx((1550 - 1100 - 300) / 1400)
    assert rows[2]["twr_cum"] == pytest.approx(1.1 * (1 + 150 / 1400) - 1)


def test_ach_flows_only_transfers_by_ct_date():
    tx = [{"transactionType": "Online Transfer", "description": "ACH DEPOSIT REFID:1;", "amount": 300, "transactionDate": ms("2026-11-06")},
          {"transactionType": "Online Transfer", "description": "ACH WITHDRAWL REFID:2;", "amount": -50, "transactionDate": ms("2026-11-06")},
          {"transactionType": "Bought To Open", "description": "CALL GME", "amount": -969, "transactionDate": ms("2026-11-06")},
          {"transactionType": "Interest Income", "description": "MORGAN STANLEY", "amount": 0.01, "transactionDate": ms("2026-11-06")}]
    assert sk.ach_flows(tx) == {"2026-11-06": 250.0}
    assert sk.flow_between({"2026-11-05": 300, "2026-11-06": 100}, "2026-11-05", "2026-11-06") == 100


def test_source_tag_and_buckets():
    assert sk.pick_source('["sector-leading XLU", "src:s6"]') == "S6"
    assert sk.pick_source('["src:BOGUS"]') == "legacy"
    assert sk.pick_source(None) == "legacy" and sk.pick_source("not json") == "legacy"
    assert sk.parse_prob("WATCH; prob 42% here") == 42 and sk.parse_prob("no number") is None
    assert [sk.bucket_of(p) for p in (39, 40, 49, 50, 69, 70)] == ["<40", "40-49", "40-49", "50-59", "60-69", "70+"]
    assert sk.brier([(0.8, 1), (0.2, 0)]) == pytest.approx(0.04)


def test_no_verdict_rules():
    path = [{"stock_high": 101, "stock_low": 99}, {"stock_high": 111, "stock_low": 100}]
    assert sk.no_verdict(1, 110, 95, path) == "wrong"          # target first
    assert sk.no_verdict(1, 110, 99, path) == "right"          # stop first
    assert sk.no_verdict(1, 120, 90, path) == "open"
    assert sk.no_verdict(1, 110, 100, [{"stock_high": 111, "stock_low": 99}]) == "right"  # same day: stop first
    assert sk.no_verdict(-1, 90, 105, [{"stock_high": 101, "stock_low": 89}]) == "wrong"   # put: target below
    assert sk.parse_target_stop("target 120, stop below 95.5") == (120.0, 95.5)


# ---- modes on a scratch db
def test_sources_side_flip_legacy_tag_flag_and_gap(db):
    picks, outs = [], []
    for i in range(1, 22):  # 21 legacy CALL picks that lose 2% at +5
        picks.append((i, "s", "2026-11-05T09:00:00-06:00", "AAA", "CALL", None))
        outs.append((i, 5, "2026-11-09", -2.0, -10.0, "x"))
    picks.append((100, "s", "2026-11-05T09:00:00-06:00", "BBB", "PUT", '["src:S6"]'))
    outs.append((100, 3, "2026-11-06", -4.0, 30.0, "x"))  # PUT, stock -4% => +4% for us
    run(db, "INSERT INTO picks VALUES(?,?,?,?,?,?)", picks)
    run(db, "INSERT INTO pick_outcomes VALUES(?,?,?,?,?,?)", outs)
    r = sk.mode_sources(argparse.Namespace())
    leg = r["sources"]["legacy"]["+5"]
    assert leg["n"] == 21 and leg["hit_rate_pct"] == 0.0 and leg["avg_ret_pct"] == -2.0
    assert leg["avg_vs_spy_pct"] == pytest.approx(-2.0 - 2.0)  # SPY 100 -> 102
    s6 = r["sources"]["S6"]["+3"]
    assert s6["n"] == 1 and s6["avg_ret_pct"] == 4.0 and s6["avg_vs_spy_pct"] == pytest.approx(4.0 + 1.0)
    assert [(f["source"], f["horizon"], f["n"]) for f in r["flags"]] == [("legacy", "+5", 21)]
    assert r["sources"]["S1"]["+20"]["n"] == 0
    assert any("1 of 22 picks tagged" in g for g in r["gaps"])


def test_vehicles_shares_call_put_and_risk(db):
    run(db, "INSERT INTO trades VALUES(?,?,?,?,?,?,?,?,?,?)", [
        (1, "A", "CALL", 2, 1.5, 100.0, 33.0, "closed", None, None),
        (2, "B", "CALL", 1, 2.0, -200.0, -100.0, "closed", None, None),
        (3, "C", "PUT", 1, 3.0, None, None, "open", None, None),
        (4, "D", "BUY", 1, 50.0, 10.0, 2.0, "closed", 4.0, None)])
    v = sk.mode_vehicles(argparse.Namespace())["vehicles"]
    assert v["call"]["n"] == 2 and v["call"]["avg_ret_pct"] == -33.5 and v["call"]["at_risk_total"] == 500.0
    assert v["put"]["n_closed"] == 0 and v["put"]["avg_ret_pct"] is None and v["put"]["at_risk_total"] == 300.0
    assert v["shares"]["at_risk_total"] == 200.0


def test_calibration_buckets_brier_and_skips(db):
    run(db, "INSERT INTO picks VALUES(?,?,?,?,?,?)", [
        (1, "s", "2026-11-02T09:00:00", "AAA", "CALL", None), (2, "s", "2026-11-02T09:00:00", "BBB", "PUT", None),
        (3, "s", "2026-11-02T09:00:00", "CCC", "CALL", None), (4, "s", "2026-11-02T09:00:00", "CCC", "PUT", None)])
    run(db, "INSERT INTO pick_outcomes VALUES(?,?,?,?,?,?)", [
        (1, 1, "d", 3.0, None, "x"), (1, 5, "d", 5.0, None, "x"), (2, 1, "d", 2.0, None, "x")])
    run(db, "INSERT INTO research_log(symbol,verdict,researched_at,note) VALUES(?,?,?,?)", [
        ("AAA", "WATCH", "2026-11-02T10:00:00", "prob 65%"),            # CALL +5% => hit at +5 (longest)
        ("BBB", "WATCH", "2026-11-02T10:00:00", "prob 45%"),            # PUT, stock +2% => miss
        ("CCC", "WATCH", "2026-11-02T10:00:00", "prob 55% both sides"),  # ambiguous
        ("ZZZ", "WATCH", "2026-11-02T10:00:00", "prob 55%"),            # no pick that day
        ("AAA", "WATCH", "2026-11-02T10:00:00", "no number")])
    r = sk.mode_calibration(argparse.Namespace())
    assert r["n"] == 2 and r["n_rated_rows"] == 4
    assert r["buckets"]["60-69"] == {"n": 1, "hit_rate_pct": 100.0}
    assert r["buckets"]["40-49"] == {"n": 1, "hit_rate_pct": 0.0}
    assert r["brier"] == pytest.approx(((0.65 - 1) ** 2 + (0.45 - 0) ** 2) / 2, abs=1e-4)
    assert r["skipped"] == {"no_pick_that_day": 1, "side_ambiguous": 1, "no_outcome_yet": 0}
    assert r["horizons_used"] == {"+1": 1, "+5": 1}


def test_no_accuracy_only_rows_with_target_and_stop(db):
    run(db, "INSERT INTO picks VALUES(?,?,?,?,?,?)", [
        (1, "s", "2026-11-02T09:00:00", "AAA", "CALL", None), (2, "s", "2026-11-02T09:00:00", "BBB", "CALL", None)])
    run(db, "INSERT INTO pick_marks VALUES(?,?,?,?)", [
        (1, "2026-11-02", 101, 99), (1, "2026-11-03", 100, 94),   # AAA stop 95 hit first => NO was right
        (2, "2026-11-02", 111, 100)])                              # BBB target 110 hit => NO was wrong
    run(db, "INSERT INTO research_log(symbol,verdict,researched_at,note) VALUES(?,?,?,?)", [
        ("AAA", "DROP", "2026-11-02T10:00:00", "NO call, target 110, stop 95"),
        ("BBB", "DROP", "2026-11-02T10:00:00", "NO call, target 110, stop 95"),
        ("CCC", "DROP", "2026-11-02T10:00:00", "NO, no levels"),
        ("AAA", "WATCH", "2026-11-02T10:00:00", "target 110, stop 95")])
    r = sk.mode_no_accuracy(argparse.Namespace())
    assert (r["n"], r["right"], r["wrong"], r["right_pct"]) == (2, 1, 1, 50.0)
    assert r["n_no_rows"] == 3 and r["n_with_target_and_stop"] == 2


# ---- account mode with stub tools
def stub_tools(monkeypatch, value, tx=(), fail_tx=False):
    def fake(exe, args, timeout=90):
        if args[0] == "balance":
            return {"totalAccountValue": value}
        if args[0] == "portfolio-state":  # live day return (fA): all-cash day = 0
            return {"accountValue": value, "day": {"gainUsd": 0.0, "startValueUsd": value, "returnPct": 0.0, "source": "no positions"}}
        if args[0] == "transactions":
            if fail_tx:
                raise RuntimeError("login needed")
            return {"transactions": list(tx), "truncated": False}
        raise AssertionError(args)
    monkeypatch.setattr(sk, "tool_json", fake)


def test_account_seed_rerun_deposit_and_flow_unknown(db, monkeypatch, tmp_path):
    eod = tmp_path / "eod.json"
    eod.write_text(json.dumps({"history": {"2026-11-04": 2880.0, "2026-11-05": 1000.0}}))
    monkeypatch.setattr(sk, "EOD_JSON", str(eod))
    ns = argparse.Namespace(date="2026-11-06")
    stub_tools(monkeypatch, 1100.0)
    r = sk.mode_account(ns)  # seeds 11/05 = 1000
    assert r["base"] == "2026-11-05" and r["n_days"] == 1 and r["twr_pct"] == 10.0
    assert r["spy_pct"] == 1.0 and r["qqq_pct"] == 1.0
    stub_tools(monkeypatch, 1150.0)
    r = sk.mode_account(ns)  # same day again: updates, no second row
    assert r["n_marks"] == 2 and r["twr_pct"] == 15.0
    dep = [{"transactionType": "Online Transfer", "description": "ACH DEPOSIT", "amount": 300, "transactionDate": ms("2026-11-09")}]
    stub_tools(monkeypatch, 1450.0, tx=dep)  # +300 deposit on 11/09: value 1450 = no gain
    r = sk.mode_account(argparse.Namespace(date="2026-11-09"))
    last = r["rows"][-1]
    assert last["net_flow"] == 300.0 and last["day_ret"] == pytest.approx(0.0, abs=1e-9)
    assert r["deposits_removed"] == 300.0
    stub_tools(monkeypatch, 1450.0, fail_tx=True)
    r = sk.mode_account(argparse.Namespace(date="2026-11-10"))
    assert r["rows"][-1]["flow_known"] == 0 and r["rows"][-1]["net_flow"] is None
    assert any("flow unknown" in w for w in r["warnings"])


# ---- weekly
def test_weekly_passes_format_check_and_fits(db, monkeypatch):
    run(db, "INSERT INTO picks VALUES(?,?,?,?,?,?)", [(1, "s", "2026-11-05T09:00:00", "AAA", "CALL", None)])
    run(db, "INSERT INTO pick_outcomes VALUES(?,?,?,?,?,?)", [(1, 1, "2026-11-06", 1.0, 5.0, "x")])
    con = sqlite3.connect(db)
    sk.ensure_marks_table(con)
    con.executemany("INSERT INTO account_marks VALUES(?,?,?,?,?,?,?,?)", [
        ("2026-11-05", 1000.0, 0.0, 1, "t", "a", "a", None), ("2026-11-06", 1100.0, 0.0, 1, "t", "a", "a", None)])
    con.commit()
    con.close()
    text = sk.mode_weekly(argparse.Namespace())["text"]
    res = fc.check(text)
    assert res["ok"], res["failures"]
    assert res["stats"]["bullets"] <= 10 and "TWR +10.00%" in text


def test_cli_needs_exactly_one_mode(capsys):
    with pytest.raises(SystemExit):
        sk.main([])
    with pytest.raises(SystemExit):
        sk.main(["--sources", "--weekly"])
