"""v2 lane L6: market read. Offline: pure math, the SQLite rows and their score, the command with fake inputs."""

import json
from argparse import Namespace
from datetime import date, datetime, timezone
from types import SimpleNamespace

import pytest

from woden_data import bardata
from woden_data.commands import market_read
from woden_data.errors import UsageError
from woden_data.read import build, calc, store

# Monday 2026-11-23 23:00 UTC = 17:00 New York: the session of 11/23 has ended.
NOW = datetime(2026, 11, 23, 23, 0, tzinfo=timezone.utc)


def bars(start_close: float, days: list[str], step: float = 1.0) -> list[dict]:
    return [{"date": d, "close": start_close + i * step, "open": 1, "high": 1, "low": 1, "adjClose": 1, "volume": 1} for i, d in enumerate(days)]


DAYS = ["2026-11-16", "2026-11-17", "2026-11-18", "2026-11-19", "2026-11-20", "2026-11-23", "2026-11-24", "2026-11-25", "2026-11-27", "2026-11-30", "2026-12-01", "2026-12-02"]


# ---- pure math -------------------------------------------------------------------------------

def test_today_line_matches_the_design_sentence():
    got = calc.today_line(722.29, 689.81, date(2026, 11, 23), date(2026, 11, 20), date(2026, 11, 23))
    assert got["line"] == "SPY UP 4.7% vs Friday 11/20 close" and got["pct"] == 4.71


def test_today_line_names_the_session_when_the_market_is_closed_and_handles_down_flat_missing():
    sat = calc.today_line(100, 101, date(2026, 11, 20), date(2026, 11, 19), date(2026, 11, 21))
    assert sat["line"] == "SPY DOWN 1.0% vs Thursday 11/19 close (last session Fri 11/20; market closed)"
    assert calc.today_line(100.01, 100, date(2026, 11, 23), date(2026, 11, 20), date(2026, 11, 23))["word"] == "FLAT"
    assert calc.today_line(None, 100, date(2026, 11, 23), date(2026, 11, 20), date(2026, 11, 23))["line"] == "MISSING"


def test_sector_rank_orders_by_today_and_keeps_missing_as_missing_not_zero():
    today = {s: float(i) for i, s in enumerate(calc.SECTORS)}
    today["XLE"] = None
    spy = [100.0] * 10 + [110.0]
    closes = {"XLK": [100.0] * 10 + [105.0]}
    out = calc.sector_rank(today, closes, spy)
    assert out["missing"] == ["XLE"] and out["rows"][-1]["symbol"] == "XLE" and out["rows"][-1]["rank"] is None
    assert [r["rank"] for r in out["rows"][:-1]] == list(range(1, 11))
    assert out["leaders"][0] == "XLC" and out["laggards"][0] == "XLK"  # XLC has the highest index, XLK the lowest
    xlk = next(r for r in out["rows"] if r["symbol"] == "XLK")
    assert xlk["ret5"] == 5.0 and xlk["vsSpy5"] == -5.0 and xlk["ret20"] is None and xlk["vsSpy20"] is None


def test_direction_inputs_sum_signals_and_a_missing_input_counts_zero_but_is_marked():
    sectors = {"rows": [{"symbol": s, "vsSpy5": 1.0} for s in calc.OFFENSIVE] + [{"symbol": s, "vsSpy5": -1.0} for s in calc.DEFENSIVE]}
    up = [100.0 + i for i in range(60)]
    got = calc.direction_inputs(
        spy_closes=up, today_pct=1.0, rsp_closes=up, breadth={"advancing": 800, "declining": 200, "aboveSma50Pct": 70},
        vix=15.0, vix3m=20.0, sectors=sectors,
    )
    assert got["score"] == 8 and got["lean"] == "up" and got["checked"] == 9  # equal-weight gap is 0: lean 0
    none = calc.direction_inputs(spy_closes=[], today_pct=None, rsp_closes=[], breadth=None, vix=None, vix3m=None, sectors={})
    assert none["checked"] == 0 and none["score"] == 0 and none["lean"] == "sideways"
    assert all(s["value"] == "MISSING" for s in none["signals"])


@pytest.mark.parametrize(
    "called,move,sessions,expected",
    [("up", 0.8, 5, True), ("up", 0.75, 5, False), ("down", -0.8, 5, True), ("down", 0.2, 5, False),
     ("sideways", 0.75, 5, True), ("sideways", -0.76, 5, False), ("up", None, 5, None), ("up", 0.31, 1, True)],
)
def test_hit_rule(called, move, sessions, expected):
    assert calc.hit(called, move, sessions) is expected


# ---- the rows and their score ----------------------------------------------------------------

def save(conn, day, base_date, base_close, direction="up", today="up", **extra):
    return store.save_read(
        conn, read_date=day, made_at="2026-11-23T17:00:00-06:00", direction_today=today, direction=direction, why=extra.get("why"),
        changes=None, lean=None, today_line="SPY UP 1.0% vs Friday 11/20 close", mech_lean="up", mech_score=4,
        base_date=base_date, base_close=base_close, base_source="yahoo_chart", inputs={"x": 1},
    )


def test_one_row_per_day_a_second_read_replaces_it_and_keeps_the_old_one_in_history(tmp_path):
    conn = store.connect(tmp_path / "reads.sqlite")
    first = save(conn, "2026-11-23", "2026-11-23", 100.0, why="first")
    second = save(conn, "2026-11-23", "2026-11-23", 100.0, direction="down", why="second")
    assert first["revision"] == 1 and second["revision"] == 2 and second["direction"] == "down"
    assert conn.execute("SELECT COUNT(*) FROM reads").fetchone()[0] == 1
    old = json.loads(conn.execute("SELECT row_json FROM reads_history").fetchone()[0])
    assert old["why"] == "first" and old["revision"] == 1


def test_results_fill_at_1_5_10_sessions_only_when_those_sessions_are_final(tmp_path):
    conn = store.connect(tmp_path / "reads.sqlite")
    save(conn, "2026-11-23", "2026-11-23", 100.0, direction="up", today="up")
    spy = bars(100.0, DAYS[5:])  # 11/23 base 100, then 101, 102, ...
    # now = 11/23 17:00 NY: no later session exists yet
    assert store.fill_results(conn, spy, NOW, "t0") == []
    # the day before the 5th session ends (11/30 17:00 NY): only session 1 (11/24) is final
    assert [f["sessions"] for f in store.fill_results(conn, spy, datetime(2026, 11, 30, 23, 0, tzinfo=timezone.utc), "t1")] == [1]
    # 12/01 17:00 NY: session 5 (12/01) is final; session 10 is not in the bars
    later = datetime(2026, 12, 1, 23, 0, tzinfo=timezone.utc)
    filled = store.fill_results(conn, spy, later, "t1")
    assert [(f["sessions"], f["date"], f["pct"], f["hit"]) for f in filled] == [(5, "2026-12-01", 5.0, True)]
    # a second run changes nothing
    assert store.fill_results(conn, spy, later, "t2") == []


def test_a_bar_that_is_not_final_is_not_scored_and_score_counts_hits_and_pending(tmp_path):
    conn = store.connect(tmp_path / "reads.sqlite")
    save(conn, "2026-11-16", "2026-11-16", 100.0, direction="up", today="down")  # up wins at 5/10, down loses at 1
    save(conn, "2026-11-23", "2026-11-23", 100.0, direction="sideways", today="sideways")
    spy = bars(100.0, DAYS, step=0.5)
    during = datetime(2026, 12, 2, 16, 0, tzinfo=timezone.utc)  # 11:00 New York: the 12/02 bar is partial
    filled = store.fill_results(conn, spy, during, "t")
    by = {(f["read_date"], f["sessions"]): f for f in filled}
    assert ("2026-11-16", 10) in by and ("2026-11-23", 5) in by and ("2026-11-23", 10) not in by  # 11/23 + 10 sessions is not in the bars
    assert by[("2026-11-16", 1)]["hit"] is False  # called down, SPY +0.5%
    s = store.score(conn)
    assert s["1s"]["scored"] == 2 and s["1s"]["pending"] == 0
    assert s["10s"]["pending"] == 1 and s["10s"]["byDirection"]["up"] == {"n": 1, "hits": 1}


def test_a_base_date_that_is_not_in_the_bars_is_not_scored_and_does_not_crash(tmp_path):
    conn = store.connect(tmp_path / "reads.sqlite")
    save(conn, "2025-01-02", "2025-01-02", 100.0)
    assert store.fill_results(conn, bars(100.0, DAYS), NOW, "t") == []


# ---- build and the command -------------------------------------------------------------------

def gathered() -> dict:
    spy_days = DAYS[:6]
    quotes = {
        "SPY": {"symbol": "SPY", "price": 105.0, "previousClose": 104.0, "priceTime": "2026-11-23T21:00:00+00:00", "source": "yahoo_quote", "asOf": "2026-11-23T17:00:00-06:00"},
        "RSP": {"symbol": "RSP", "price": 50.0, "previousClose": 50.0, "priceTime": "2026-11-23T21:00:00+00:00"},
    }
    return {
        "quotes": quotes, "bars": {"SPY": bars(100.0, spy_days)}, "closes": {"SPY": [100.0 + i for i in range(6)], "RSP": [50.0] * 6},
        "breadth": None, "risk": None, "news": None, "calendar": None, "warnings": ["w1"], "missing": [{"item": "breadth (Finviz)", "reason": "down"}],
    }


def test_build_marks_each_failed_block_missing_and_writes_the_code_line():
    data, warnings = build.build(gathered(), NOW)
    assert data["todayLine"]["line"].startswith("SPY UP 1.0% vs Friday 11/20 close") and "(last session" not in data["todayLine"]["line"]
    assert data["breadth"] == "MISSING" and data["risk"] == "MISSING" and data["news"] == "MISSING" and data["calendar"] == "MISSING"
    assert data["indexes"]["QQQ"] == "MISSING" and data["drivers"]["CL=F"]["price"] == "MISSING"
    assert warnings == ["w1"] and data["directionInputs"]["of"] == 9


def test_base_bar_is_the_last_finished_session_or_the_named_one():
    rows = bars(100.0, DAYS[:7])
    assert build.base_bar(rows, NOW)["date"] == "2026-11-23"  # 11/24 has not started
    assert build.base_bar(rows, NOW, "2026-11-19")["date"] == "2026-11-19"
    assert build.base_bar(rows, NOW, "2026-11-24") is None  # not finished


@pytest.fixture
def cmd(monkeypatch, tmp_path):
    monkeypatch.setenv("WODEN_DATA_READS_DB", str(tmp_path / "reads.sqlite"))
    monkeypatch.setattr(market_read.collect, "gather", lambda ctx: gathered())
    spy = SimpleNamespace(rows=bars(100.0, DAYS[:6]), source="yahoo_chart", warnings=[], last_date=DAYS[5])
    monkeypatch.setattr(bardata, "load", lambda ctx, sym: spy)
    ctx = SimpleNamespace(now=lambda: NOW)

    def run(action, **kw):
        base = dict(action=action, direction=None, today_direction=None, why=None, changes=None, lean=None, date=None, base_date=None, inputs_file=None, rows=10)
        return market_read.run(Namespace(**{**base, **kw}), ctx)

    return run


def test_inputs_command_returns_missing_items_so_the_cli_exits_10(cmd):
    got = cmd("inputs")
    assert got.missing == [{"item": "breadth (Finviz)", "reason": "down"}] and got.data["todayLine"]["pct"] == 0.96


def test_record_stores_the_read_with_its_base_close_and_needs_a_direction(cmd, tmp_path):
    with pytest.raises(UsageError):
        cmd("record")
    got = cmd("record", direction="sideways", today_direction="up", why="breadth thin", lean="mixed")
    row = got.data["stored"]
    assert (row["read_date"], row["direction"], row["direction_today"], row["base_date"], row["base_close"]) == ("2026-11-23", "sideways", "up", "2026-11-23", 105.0)
    assert row["mech_lean"] in calc.DIRECTIONS and got.data["inputsMissing"] and got.missing == []  # a stored read is a success
    again = cmd("record", direction="down")
    assert again.data["revision"] == 2 and again.data["stored"]["direction_today"] == "down"


def test_record_rejects_a_bad_date_and_a_foreign_inputs_file(cmd, tmp_path):
    with pytest.raises(UsageError):
        cmd("record", direction="up", date="11/23")
    bad = tmp_path / "x.json"
    bad.write_text('{"data": {}}', encoding="utf-8")
    with pytest.raises(UsageError):
        cmd("record", direction="up", inputs_file=str(bad))


def test_record_reads_an_inputs_file_and_score_prints_rows(cmd, tmp_path):
    data, _ = build.build(gathered(), NOW)
    f = tmp_path / "in.json"
    f.write_text(json.dumps({"ok": True, "data": data}), encoding="utf-8")
    cmd("record", direction="up", inputs_file=str(f), base_date="2026-11-17", date="2026-11-17")
    got = cmd("score")
    assert got.data["score"]["5s"]["scored"] == 0 and got.data["rows"][0]["read_date"] == "2026-11-17"
    assert got.data["filledNow"][0]["sessions"] == 1 and "inputs_json" not in got.data["rows"][0]
