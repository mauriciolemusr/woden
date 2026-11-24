"""v2-L7: chart engine. Offline: synthetic bars in a temp SQLite file."""

import json
from datetime import date, timedelta

import pytest

from woden_data import cli
from woden_data.cache import Cache
from woden_data.chart import analysis, levels_file
from woden_data.chart.weekly import weekly_bars


def bar(day, o, h, lo, c, v=1000.0):
    return {"date": day, "open": o, "high": h, "low": lo, "close": c, "volume": v}


def sessions(n, start=date(2026, 6, 1)):
    out, day = [], start
    while len(out) < n:
        if day.weekday() < 5:
            out.append(day.isoformat())
        day += timedelta(days=1)
    return out


def series(n, start_price, step, wiggle=0.8):
    """Rising (step > 0) or falling bars with a small zig-zag so pivots exist."""
    rows = []
    for i, day in enumerate(sessions(n)):
        c = start_price + step * i + (wiggle if i % 4 < 2 else -wiggle)
        rows.append(bar(day, c - 0.2, c + 1.0, c - 1.0, c, 1000.0 + i))
    return rows


def test_weekly_bars_group_by_iso_week_and_flag_partial_week():
    rows = [
        bar("2026-11-02", 10, 12, 9, 11, 100),
        bar("2026-11-03", 11, 13, 10, 12, 100),
        bar("2026-11-06", 12, 14, 11, 13, 100),  # Friday: week 1 is complete
        bar("2026-11-09", 13, 15, 12, 14, 50),
        bar("2026-11-10", 14, 16, 13, 15, 50),  # Tuesday: week 2 is to date
    ]
    weeks = weekly_bars(rows)
    assert [w["date"] for w in weeks] == ["2026-11-06", "2026-11-10"]
    first = weeks[0]
    assert (first["open"], first["high"], first["low"], first["close"], first["volume"]) == (10, 14, 9, 13, 300)
    assert first["sessions"] == 3 and first["complete"] is True
    assert weeks[1]["complete"] is False and weeks[1]["first"] == "2026-11-09"


def test_open_gaps_up_down_filled_and_small():
    rows = [
        bar("d0", 10, 11, 9, 10),
        bar("d1", 13, 14, 12, 13),  # gap up: zone 11 to 12
        bar("d2", 13, 14, 11.5, 13),  # trades into the zone: shrinks to 11 to 11.5
        bar("d3", 13, 14, 12.5, 13),
        bar("d4", 8, 9, 7, 8),  # gap down from low 12.5: zone 9 to 12.5, and crosses the old up gap: closes it
        bar("d5", 8, 8.5, 7.5, 8),
        bar("d6", 8.5, 9, 8.2, 8.6),  # high 9 reaches the down gap bottom: zone is 9 to 12.5 -> lo stays 9
    ]
    gaps = analysis.open_gaps(rows, atr=1.0, lookback=20, min_atr=0.25)
    assert [(g["side"], g["lo"], g["hi"]) for g in gaps] == [("down", 9, 12.5)]
    tiny = [bar("a", 10, 11, 9, 10), bar("b", 11.1, 12, 11.05, 11.5)]  # gap 0.05 ATR
    assert analysis.open_gaps(tiny, atr=1.0) == []


def test_open_gap_partial_fill_keeps_the_open_part():
    rows = [bar("d0", 10, 11, 9, 10), bar("d1", 13, 14, 12, 13), bar("d2", 13, 14, 11.5, 13)]
    (gap,) = analysis.open_gaps(rows, atr=1.0)
    assert (gap["lo"], gap["hi"], gap["side"]) == (11, 11.5, "up")


def test_trend_label_and_rank():
    assert analysis.trend_label(110, 100, 90, None) == "up"
    assert analysis.trend_label(80, 90, 100, None) == "down"
    assert analysis.trend_label(95, 100, 90, None) == "flat"
    assert analysis.trend_label(110, 100, None, 95) == "up"  # young symbol: SMA50 rises
    assert analysis.trend_label(90, 100, None, 105) == "down"
    assert analysis.trend_label(110, None, None, None) == "flat"
    assert analysis.rank_desc({"A": 5.0, "B": 9.0, "C": -1.0}) == {"B": 1, "A": 2, "C": 3}


def test_analyze_rising_series():
    rows = series(260, 50.0, 0.3)
    out = analysis.analyze(rows)
    assert out["trend"] == "up" and out["weekly_trend"] == "up"
    close = rows[-1]["close"]
    assert all(p < close for p in out["support"]) and all(p >= close for p in out["resistance"])
    assert out["support"] == sorted(out["support"], reverse=True)
    assert out["stretch"] == pytest.approx((close - out["ref"]["sma20"]) / out["atr"], abs=0.02)
    assert out["ref"]["prior_close"] == round(close, 4) and out["ref"]["high55"] != analysis.MISSING
    assert analysis.analyze(rows[:30]) is None  # too few bars


def test_analyze_missing_stays_missing_not_zero():
    out = analysis.analyze(series(70, 50.0, 0.3))
    assert out["ref"]["sma200"] == analysis.MISSING


def _db(tmp_path, specs):
    """specs: symbol -> (rows, fetched_at ISO UTC). Return the path."""
    path = tmp_path / "data.sqlite"
    cache = Cache(path)
    conn = cache.conn
    for symbol, (rows, fetched) in specs.items():
        for r in rows:
            conn.execute(
                "INSERT INTO bars VALUES (?,?,?,?,?,?,?,?)",
                (symbol, r["date"], r["open"], r["high"], r["low"], r["close"], r["close"], r["volume"]),
            )
        conn.execute("INSERT INTO bars_meta VALUES (?,?,?,?,0)", (symbol, "yahoo_chart", fetched, "{}"))
    cache.close()
    return path


@pytest.fixture
def world(tmp_path, monkeypatch):
    late = "2027-01-01T00:00:00+00:00"
    rows_up, rows_down, rows_spy = series(130, 40.0, 0.3), series(130, 90.0, -0.3), series(130, 100.0, 0.05)
    rows_old = [r for r in series(130, 50.0, 0.1)][:90]  # last bar far before the others
    db = _db(
        tmp_path,
        {"UP": (rows_up, late), "DOWN": (rows_down, late), "SPY": (rows_spy, late), "OLD": (rows_old, late)},
    )
    work = tmp_path / "ws"
    (work / "state").mkdir(parents=True)
    (work / "watchlist.txt").write_text("UP\n# comment\nDOWN\nSPY\n", encoding="utf-8")
    monkeypatch.setenv("WODEN_DATA_DB", str(db))
    monkeypatch.setenv("WODEN_WORKSPACE", str(work))
    monkeypatch.setenv(levels_file.ENV_FILE, str(work / "state" / "watch_levels.json"))
    return work, rows_up


def run(capsys, *argv):
    code = cli.main(["levels", *argv])
    text = capsys.readouterr().out
    return code, (json.loads(text) if text.strip() else None)


def test_command_writes_contract_file_with_ranks(world, capsys):
    work, _ = world
    code, body = run(capsys)
    assert code == 0
    doc = json.loads((work / "state" / "watch_levels.json").read_text(encoding="utf-8"))
    assert levels_file.validate(doc) == []
    assert set(doc["symbols"]) == {"UP", "DOWN", "SPY"}
    ranks = {s: e["strength_rank"] for s, e in doc["symbols"].items()}
    assert ranks["UP"] < ranks["SPY"] < ranks["DOWN"]  # best 63-day return first
    assert doc["symbols"]["UP"]["trend"] == "up" and doc["symbols"]["DOWN"]["trend"] == "down"
    assert doc["symbols"]["UP"]["rs63"] > 0 > doc["symbols"]["DOWN"]["rs63"]
    assert doc["universe"] == 3  # OLD is stale and not ranked
    assert body["data"]["written"].endswith("watch_levels.json")


def test_named_run_updates_its_names_and_keeps_woden_cut(world, capsys):
    work, _ = world
    run(capsys)
    path = work / "state" / "watch_levels.json"
    doc = json.loads(path.read_text(encoding="utf-8"))
    doc["symbols"]["UP"]["cut"], doc["symbols"]["UP"]["target"] = 41.5, 70.0
    path.write_text(json.dumps(doc), encoding="utf-8")
    code, _ = run(capsys, "UP")
    back = json.loads(path.read_text(encoding="utf-8"))
    assert code == 0 and set(back["symbols"]) == {"UP", "DOWN", "SPY"}
    assert (back["symbols"]["UP"]["cut"], back["symbols"]["UP"]["target"]) == (41.5, 70.0)


def test_stale_name_is_missing_by_name_and_scan_counts_it(world, capsys):
    code, body = run(capsys, "UP", "OLD", "--no-refresh")
    assert code == 10 and body["ok"] is False
    assert body["missing"][0]["symbol"] == "OLD" and "stale" in body["missing"][0]["reason"]
    code, body = run(capsys, "--all", "--no-write")
    assert code == 0 and body["data"]["skipped"] == {"stale": 1} and body["data"]["symbols"] == 3


def test_asof_cuts_the_bars_and_spares_the_live_file(world, capsys, tmp_path):
    work, rows_up = world
    cut = rows_up[-20]["date"]
    code, body = run(capsys, "UP", "DOWN", "SPY", "--asof", cut)
    assert code == 0 and body["data"]["written"] is None
    assert not (work / "state" / "watch_levels.json").exists()
    assert body["data"]["barDate"] == cut and body["data"]["rows"][0]["asOf"] == cut
    out = tmp_path / "pit.json"
    code, body = run(capsys, "UP", "DOWN", "SPY", "--asof", cut, "--out", str(out))
    assert code == 0 and out.exists()


def test_partial_last_bar_is_dropped(tmp_path, monkeypatch, capsys):
    rows = series(80, 50.0, 0.2)
    last = rows[-1]["date"]
    early = f"{last}T14:00:00+00:00"  # 10:00 New York on the last session: before the close
    db = _db(tmp_path, {"SPY": (series(80, 100, 0.1), "2027-01-01T00:00:00+00:00"), "ABC": (rows, early)})
    monkeypatch.setenv("WODEN_DATA_DB", str(db))
    monkeypatch.setenv(levels_file.ENV_FILE, str(tmp_path / "l.json"))
    code, body = run(capsys, "ABC", "--no-write")
    assert code == 0 and body["data"]["rows"][0]["asOf"] == rows[-2]["date"]


def test_charts_are_png_files(world, capsys, tmp_path):
    code, body = run(capsys, "UP", "--no-write", "--charts", str(tmp_path / "img"))
    assert code == 0
    kinds = {i["timeframe"] for i in body["data"]["images"]}
    assert kinds == {"daily", "weekly"}
    for image in body["data"]["images"]:
        with open(image["path"], "rb") as handle:
            assert handle.read(8) == b"\x89PNG\r\n\x1a\n"


def test_named_stale_symbol_is_fetched_once_and_then_served(world, capsys, monkeypatch):
    calls = []
    fresh = series(130, 50.0, 0.1)

    def fake_load(ctx, symbol):
        calls.append(symbol)
        for r in fresh:
            ctx.cache.conn.execute(
                "INSERT OR REPLACE INTO bars VALUES (?,?,?,?,?,?,?,?)",
                (symbol, r["date"], r["open"], r["high"], r["low"], r["close"], r["close"], r["volume"]),
            )

    monkeypatch.setattr("woden_data.commands.levels.bardata.load", fake_load)
    code, body = run(capsys, "UP", "OLD", "--no-write")
    assert code == 0 and calls == ["OLD"] and body["data"]["refreshed"] == ["OLD"]
    assert {r["symbol"] for r in body["data"]["rows"]} == {"UP", "OLD"}


def test_failed_refresh_names_the_reason(world, capsys, monkeypatch):
    from woden_data.errors import RateLimited

    def boom(ctx, symbol):
        raise RateLimited("source says slow down")

    monkeypatch.setattr("woden_data.commands.levels.bardata.load", boom)
    code, body = run(capsys, "OLD", "--no-write")
    assert code == 10 and "refresh failed" in body["missing"][0]["reason"]
