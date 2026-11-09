"""Commands end to end with scripted Yahoo replies: envelope, exit codes, cache, shapes."""

import json
import sys
import textwrap

import pytest

from woden_data import cli

from .conftest import R, chart_json, chart_reply, rising_rows, weekdays

TECH_KEYS = [
    "symbol", "source", "asOf", "basis", "basisDate", "close", "lastPrice", "sma", "ema", "rsi14",
    "macd", "atr14", "atrPct", "bollinger", "volume", "range52w", "levels", "trend", "breakout",
    "bars", "cache",
]


def test_bars_envelope_and_shape(yahoo, run):
    code, out, err = run("bars", "gme", "--range", "1y")
    assert code == 0 and err is None
    assert list(out)[:4] == ["ok", "command", "asOf", "data"] and out["ok"] is True
    assert out["command"] == "bars" and out["warnings"] == []
    assert out["asOf"] == "2026-10-10T11:00:00-05:00"  # hD: envelope asOf is Central Time (same instant as 12:00 -04:00)
    data = out["data"]
    assert list(data) == [
        "symbol", "source", "asOf", "range", "count", "firstDate", "lastDate", "meta", "bars", "cache",
    ]
    assert data["symbol"] == "GME" and data["source"] == "yahoo_chart" and data["range"] == "1y"
    assert data["lastDate"] == data["asOf"] == "2026-10-09" and data["count"] == len(data["bars"])
    assert 245 <= data["count"] <= 255
    assert list(data["bars"][-1]) == ["date", "open", "high", "low", "close", "adjClose", "volume"]
    assert data["meta"]["currency"] == "USD" and data["meta"]["exchangeTimezoneName"] == "America/New_York"
    assert data["cache"] == {"hit": False, "fetchedAt": "2026-10-10T12:00:00-04:00"}
    assert "partial" not in data["bars"][-1]
    _, wide, _ = run("bars", "GME", "--range", "2y")
    assert wide["data"]["count"] == 330  # all the bars in the fixture


def test_bars_cache_hit_miss_and_no_cache(yahoo, run, fake_clock):
    run("bars", "GME")
    assert yahoo.count("chart/GME") == 1
    fake_clock.t = 3600  # market closed, bars fetched after the last close: still good
    _, out, _ = run("bars", "GME")
    assert out["data"]["cache"]["hit"] is True and yahoo.count("chart/GME") == 1
    assert out["data"]["cache"]["fetchedAt"] == "2026-10-10T12:00:00-04:00"
    _, out, _ = run("bars", "GME", "--no-cache")
    assert out["data"]["cache"]["hit"] is False and yahoo.count("chart/GME") == 2
    _, out, _ = run("bars", "GME")  # the forced fetch refreshed the cache
    assert out["data"]["cache"] == {"hit": True, "fetchedAt": "2026-10-10T13:00:00-04:00"}


def test_cache_goes_stale_when_a_new_session_has_closed(yahoo, run, fake_clock):
    run("bars", "GME")
    fake_clock.t = 2 * 86400 + 3600  # Monday 13:00: market open, cache is 49 h old
    run("bars", "GME")
    assert yahoo.count("chart/GME") == 2
    fake_clock.t += 3 * 3600 + 60 * 20  # Monday 16:20, fetched before the 16:00 close: fetch again
    run("bars", "GME")
    assert yahoo.count("chart/GME") == 3
    fake_clock.t += 3600  # Monday 17:20, fetched after the close, market closed: cache is good
    run("bars", "GME")
    assert yahoo.count("chart/GME") == 3


def test_unknown_symbol_is_a_usage_error_exit_2(web, run):
    web.add("chart/ZZZZ", R(404, json.dumps({"chart": {"result": None, "error": {"code": "Not Found"}}})))
    code, out, err = run("bars", "ZZZZ")
    assert code == 2 and out is None
    assert err == {"ok": False, "error": "usage", "reason": "unknown symbol ZZZZ"}
    web.add("chart/EMPTY", R(200, json.dumps({"chart": {"result": None, "error": {"code": "Bad Request"}}})))
    code, out, err = run("bars", "EMPTY")
    assert code == 2 and "unknown symbol EMPTY" in err["reason"]


def test_bad_symbol_text_is_refused_before_any_request(web, run):
    code, out, err = run("technicals", "AB CD/..")
    assert code == 2 and err["error"] == "usage" and web.calls == []
    code, _, err = run("bars", "WAYTOOLONGSYMBOL1")
    assert code == 2 and web.calls == []
    code, _, err = run("bars")  # a missing argument is a usage error as well
    assert code == 2 and err["error"] == "usage"


def test_null_closes_are_dropped_and_counted(web, run):
    rows = rising_rows(60)
    rows[10] = (rows[10][0], None, None, None, None, None)
    rows[20] = (rows[20][0], 1.0, 2.0, 0.5, None, 100)
    web.add("chart/TST", chart_json(rows))
    code, out, _ = run("bars", "TST")
    assert code == 0 and out["data"]["count"] == 58
    assert "2 row(s) with a null price field were dropped" in out["warnings"]
    assert all(b["close"] is not None for b in out["data"]["bars"])


def test_partial_last_bar_is_marked_and_technicals_use_the_finished_session(web, run, fake_clock):
    fake_clock.t = 2 * 86400 - 2 * 3600  # Monday 2026-10-12 10:00 New York, market open
    rows = rising_rows(260, end="2026-10-12")
    web.add("chart/TST", chart_json(rows))
    _, out, _ = run("bars", "TST")
    assert out["data"]["bars"][-1]["partial"] is True and out["data"]["lastDate"] == "2026-10-12"
    assert any("partial" in w for w in out["warnings"])
    assert "partial" not in out["data"]["bars"][-2]
    _, tech, _ = run("technicals", "TST", "--no-cache")
    assert tech["data"]["basisDate"] == "2026-10-09" and tech["data"]["basis"] == "last finished session"
    assert tech["data"]["close"] == rows[-2][4]
    assert tech["data"]["lastPrice"]["value"] == rows[-1][4]  # the live price comes from meta
    assert any("last finished session (2026-10-09)" in w for w in tech["warnings"])


def test_stale_and_short_history_warnings(web, run, fake_clock):
    fake_clock.t = 10 * 86400  # 2026-10-20: the last bar is 11 days old
    web.add("chart/TST", chart_json(rising_rows(40)))
    _, out, _ = run("bars", "TST", "--range", "1y")
    assert any(w.startswith("stale data") for w in out["warnings"])
    assert any("only 40 bars for range 1y" in w for w in out["warnings"])


def test_technicals_fixed_shape_and_rounding(yahoo, run):
    for sym in ("GME", "NVDA"):
        code, out, err = run("technicals", sym)
        assert code == 0 and err is None
        data = out["data"]
        assert list(data) == TECH_KEYS
        assert list(data["sma"]) == ["20", "50", "200"] and list(data["ema"]) == ["9", "21"]
        assert list(data["macd"]) == ["line", "signal", "histogram"]
        assert list(data["bollinger"]) == ["upper", "middle", "lower", "percentB"]
        assert list(data["volume"]) == ["last", "avg20", "ratio"]
        assert list(data["range52w"]) == [
            "high", "highDate", "low", "lowDate", "pctFromHigh", "pctFromLow",
        ]
        assert list(data["levels"]) == ["support", "resistance"]
        assert list(data["trend"]) == ["aboveSma50", "aboveSma200", "sma50AboveSma200", "lastCross", "label"]
        assert list(data["trend"]["lastCross"]) == ["type", "date"]
        assert list(data["breakout"]) == ["flag", "close", "high20", "volumeRatio"]
        assert list(data["bars"]) == ["count", "firstDate", "lastDate"]
        assert list(data["lastPrice"]) == ["value", "time"]
        assert data["basisDate"] == "2026-10-09" and data["asOf"] == "2026-10-09"
        assert data["trend"]["label"] in ("uptrend", "downtrend", "mixed")
        assert all(decimals(v) <= 4 for v in (data["close"], data["sma"]["20"], data["atr14"]))
        assert all(decimals(v) <= 2 for v in (data["rsi14"], data["atrPct"], data["volume"]["ratio"]))
        assert 0 < data["rsi14"] < 100
        for level in data["levels"]["support"] + data["levels"]["resistance"]:
            assert list(level) == ["price", "date", "touches"]
        assert all(lv["price"] < data["close"] for lv in data["levels"]["support"])
    assert out["data"]["symbol"] == "NVDA"


def decimals(value):
    text = repr(value)
    return len(text.split(".")[1]) if "." in text else 0


def test_technicals_cross_check_against_the_bars_output(yahoo, run):
    _, bars, _ = run("bars", "GME")
    closes = [b["close"] for b in bars["data"]["bars"]]
    _, tech, _ = run("technicals", "GME")
    assert tech["data"]["sma"]["20"] == pytest.approx(sum(closes[-20:]) / 20, abs=1e-4)
    assert tech["data"]["sma"]["50"] == pytest.approx(sum(closes[-50:]) / 50, abs=1e-4)
    assert tech["data"]["close"] == closes[-1]
    assert yahoo.count("chart/GME") == 1  # technicals reused the cached bars


def test_not_enough_bars_gives_null_and_a_warning_never_zero(web, run):
    web.add("chart/NEW", chart_json(rising_rows(30)))
    code, out, _ = run("technicals", "NEW")
    assert code == 0
    data = out["data"]
    assert data["sma"]["200"] is None and data["sma"]["50"] is None and data["sma"]["20"] is not None
    assert data["macd"]["line"] is not None and data["macd"]["signal"] is None  # 26 bars, signal needs 34
    assert data["macd"]["histogram"] is None and data["trend"]["label"] == "unknown"
    assert data["breakout"]["flag"] is False and data["trend"]["lastCross"] == {"type": None, "date": None}
    assert any(w.startswith("sma200 is null: it needs 200 bars") for w in out["warnings"])
    assert not any(v == 0 for v in (data["sma"]["200"], data["macd"]["signal"]))


def test_breakout_and_golden_cross_on_a_built_series(web, run):
    # 230 flat-then-falling bars, then a long rise: SMA 50 crosses above SMA 200 (golden),
    # and the last bar closes above the 20-day high on 2x volume.
    dates = weekdays(300)
    rows = []
    price = 200.0
    for i, day in enumerate(dates):
        price += -0.5 if i < 150 else 1.0
        rows.append((day, price - 0.2, price + 0.5, price - 0.5, price, 1_000_000))
    top = rows[-1]
    rows[-1] = (top[0], top[1], top[2] + 3, top[3], top[4] + 3, 2_000_000)
    web.add("chart/UP", chart_json(rows))
    _, out, _ = run("technicals", "UP")
    data = out["data"]
    assert data["trend"]["lastCross"]["type"] == "golden"
    assert data["trend"]["label"] == "uptrend" and data["trend"]["sma50AboveSma200"] is True
    assert data["breakout"]["flag"] is True and data["breakout"]["volumeRatio"] == 2.0


def test_scan_one_bad_symbol_is_partial_exit_10(yahoo, web, run, tmp_path):
    web.add("chart/BAD", R(404, json.dumps({"chart": {"result": None, "error": {"code": "Not Found"}}})))
    listing = tmp_path / "watch.txt"
    listing.write_text("# my list\nGME  the big one\n\nNVDA # ai\nBAD\nb@d\n", encoding="utf-8")
    code, out, err = run("scan", "--symbols-file", str(listing))
    assert code == 10 and err is None
    assert out["ok"] is False and out["complete"] is False and out["error"] == "partial_data"
    assert [m["symbol"] for m in out["missing"]] == ["BAD", "b@d"]
    assert out["missing"][0]["reason"] == "unknown symbol BAD"
    data = out["data"]
    assert data["count"] == 2 and [r["symbol"] for r in data["rows"]] == ["GME", "NVDA"]
    assert list(data["rows"][0]) == [
        "symbol", "close", "rsi14", "sma20", "sma50", "sma200", "atrPct", "volumeRatio",
        "pctFromHigh52w", "trendLabel", "breakout", "lastCross", "basisDate",
    ]
    assert data["requests"] == 3 and data["cacheHits"] == 0 and data["source"] == "yahoo_chart"
    assert data["seconds"] >= 1.0  # 0.5 s pacing between 3 Yahoo calls
    code, warm, _ = run("scan", "--symbols-file", str(listing))
    assert warm["data"]["cacheHits"] == 2 and warm["data"]["requests"] == 1  # only BAD is asked again


def test_scan_all_good_is_complete_and_all_bad_fails(yahoo, web, run, tmp_path):
    listing = tmp_path / "w.txt"
    listing.write_text("GME\nNVDA\n", encoding="utf-8")
    code, out, _ = run("scan", "--symbols-file", str(listing))
    assert code == 0 and out["ok"] is True and "missing" not in out and out["data"]["count"] == 2
    listing.write_text("???\n", encoding="utf-8")
    code, out, err = run("scan", "--symbols-file", str(listing))
    assert code == 2 and out is None and err["error"] == "usage"
    code, _, err = run("scan", "--symbols-file", str(tmp_path / "nope.txt"))
    assert code == 2 and "cannot read" in err["reason"]


def test_scan_default_deadline_is_120_and_the_deadline_stops_the_run(web, run, tmp_path, fake_clock):
    parser = cli.build_parser(cli.discover()[0])
    assert parser.parse_args(["scan", "--symbols-file", "x"]).timeout == 120.0
    assert parser.parse_args(["bars", "X"]).timeout == 60.0

    def slow_reply(call):  # each call takes 100 s of fake time
        fake_clock.t += 100
        return chart_reply("GME")

    web.add("chart/", slow_reply)
    listing = tmp_path / "w.txt"
    listing.write_text("AAA\nBBB\nCCC\nDDD\n", encoding="utf-8")
    code, out, err = run("scan", "--symbols-file", str(listing), "--timeout", "150")
    assert code == 10 and err is None and out["data"]["count"] == 2
    assert [m["symbol"] for m in out["missing"]] == ["CCC", "DDD"]
    assert web.count("chart/") == 2  # no call after the deadline passed
    assert "not run: command deadline of 150 s passed" in out["missing"][1]["reason"]


def test_source_switch_by_env(yahoo, run, monkeypatch):
    monkeypatch.setenv("WODEN_DATA_BARS_SOURCE", "nosuch")
    code, _, err = run("bars", "GME")
    assert code == 9 and err["error"] == "config" and "nosuch" in err["reason"]
    monkeypatch.setenv("WODEN_DATA_BARS_SOURCE", "yahoo")
    code, _, _ = run("bars", "GME")
    assert code == 0


def test_command_discovery_finds_new_modules_and_isolates_broken_ones(run, tmp_path, monkeypatch, capsys):
    pkg = tmp_path / "plug"
    (pkg / "cmds").mkdir(parents=True)
    (pkg / "cmds" / "__init__.py").write_text("")
    (pkg / "cmds" / "hello.py").write_text(
        textwrap.dedent(
            """
            from woden_data.core import Result

            NAME = "hello"
            HELP = "Say hello."

            def add_arguments(parser):
                parser.add_argument("who")

            def run(args, ctx):
                return Result({"greeting": "hi " + args.who, "source": "none"}, ["a warning"])
            """
        )
    )
    (pkg / "cmds" / "syntax.py").write_text("def broken(:\n")
    (pkg / "cmds" / "half.py").write_text('NAME = "half"\nHELP = "no run"\n')
    (pkg / "cmds" / "_helper.py").write_text("X = 1\n")
    monkeypatch.syspath_prepend(str(pkg))
    commands, broken = cli.discover("cmds")
    assert sorted(commands) == ["hello"] and sorted(broken) == ["half", "syntax"]
    code, out, err = run("hello", "bob", package="cmds")
    assert code == 0 and out["data"]["greeting"] == "hi bob" and out["warnings"] == ["a warning"]
    code, out, err = run("syntax", package="cmds")
    assert code == 6 and out is None and err["error"] == "command_unavailable"
    assert "syntax failed to load" in err["reason"]
    code, out, err = run("half", package="cmds")
    assert code == 6 and "lacks add_arguments, run" in err["reason"]
    assert cli.main(["--help"], "cmds") == 0
    assert "hello" in capsys.readouterr().out
    for name in [m for m in sys.modules if m.startswith("cmds")]:
        del sys.modules[name]


def test_no_process_state_is_left_and_the_sqlite_file_is_closed(yahoo, run, tmp_path):
    import threading

    run("technicals", "GME")
    assert not any(t.name == "watchdog" and t.is_alive() for t in threading.enumerate())
    db = tmp_path / "data.sqlite"
    assert db.exists()
    db.unlink()  # a held handle would block this on Windows
