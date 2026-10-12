"""`earnings-window`: trading-day math, dedupe, cross-join with the universe, partial days, symbols file."""

import json
from datetime import date

import pytest

from woden_data.commands import earnings_window
from woden_data.sources import nasdaqtrader

from ._scanner_helpers import DAY, OPTIONS_URL, options_reply, sweb  # noqa: F401
from ._sources_helpers import reply, unavailable
from .conftest import R


@pytest.fixture(autouse=True)
def small_bounds(monkeypatch):
    monkeypatch.setattr(nasdaqtrader, "MIN_SYMBOLS", 3)
    monkeypatch.setattr(nasdaqtrader, "MAX_SYMBOLS", 50)


def earn_row(symbol, cap, time="time-pre-market", eps="$1.00"):
    return {"symbol": symbol, "name": f"{symbol} Inc", "time": time, "epsForecast": eps, "noOfEsts": "3",
            "marketCap": f"${cap:,}", "lastYearEPS": "$0.90", "fiscalQuarterEnding": "Sep/2026"}


def day_reply(*rows):
    return R(200, json.dumps({"data": {"rows": list(rows)}}))


def routes(web):
    """Mon 12th: GME (cap 5), AAPL (cap 900), ZZNO (not optionable). Tue 13th: GME again, JPM. Other days: none."""
    web.add(DAY + "2026-10-12", day_reply(earn_row("GME", 5_000_000_000), earn_row("AAPL", 900_000_000_000), earn_row("ZZNO", 70_000_000)))
    web.add(DAY + "2026-10-13", day_reply(earn_row("GME", 5_000_000_000, "time-after-hours"), earn_row("JPM", 880_000_000_000)))
    web.add(DAY, reply("nasdaq_earnings_empty.json"))
    web.add(OPTIONS_URL, options_reply())


def test_trading_days_math():
    sat = date(2026, 10, 10)
    ten = earnings_window.trading_days(sat, 10)
    assert ten[0] == date(2026, 10, 12) and ten[-1] == date(2026, 10, 23) and len(ten) == 10  # Saturday: starts Monday
    twenty = earnings_window.trading_days(sat, 20)
    assert twenty[-1] == date(2026, 11, 6) and len(twenty) == 20
    assert all(d.weekday() < 5 for d in twenty)
    wed = earnings_window.trading_days(date(2026, 10, 14), 3)  # a weekday counts as day 1
    assert wed == [date(2026, 10, 14), date(2026, 10, 15), date(2026, 10, 16)]
    assert earnings_window.trading_days(date(2026, 10, 16), 2) == [date(2026, 10, 16), date(2026, 10, 19)]  # skips the weekend


def test_window_dedupes_joins_and_sorts(sweb, run):
    routes(sweb)
    code, out, err = run("earnings-window", "--days", "10")
    assert code == 0 and err is None
    assert out["warnings"] == ["1 underlying symbol(s) with an unusual form were left out"]  # from the universe fetch
    data = out["data"]
    assert (data["from"], data["to"], data["tradingDays"], data["daysFetched"]) == ("2026-10-12", "2026-10-23", 10, 10)
    assert (data["reporting"], data["optionable"], data["notOptionable"], data["count"]) == (4, 3, 1, 3)
    assert [r["symbol"] for r in data["rows"]] == ["AAPL", "GME", "JPM"]  # date, then market cap high to low (JPM is Tuesday)
    gme = next(r for r in data["rows"] if r["symbol"] == "GME")
    assert gme == {
        "symbol": "GME", "name": "GME Inc", "date": "2026-10-12", "time": "BMO", "epsEstimate": 1.0, "numEstimates": 3,
        "marketCap": 5_000_000_000, "otherDates": ["2026-10-13"], "source": "nasdaq_earnings", "optionable": True,
    }
    assert data["universe"]["count"] == 6 and data["universe"]["source"] == "nasdaqtrader_options"
    assert sweb.count(OPTIONS_URL) == 1 and sweb.count(DAY) == 10
    assert [c["query"]["date"] for c in sweb.calls if "date" in c["query"]][:2] == ["2026-10-12", "2026-10-13"]


def test_all_flag_keeps_the_non_optionable_and_the_universe_is_read_from_the_cache(sweb, run):
    routes(sweb)
    run("earnings-window", "--days", "2")
    _, out, _ = run("earnings-window", "--days", "2", "--all")
    data = out["data"]
    assert [r["symbol"] for r in data["rows"]] == ["AAPL", "GME", "ZZNO", "JPM"]
    assert {r["symbol"]: r["optionable"] for r in data["rows"]}["ZZNO"] is False
    assert data["optionableOnly"] is False and data["count"] == 4 and data["optionable"] == 3
    assert sweb.count(OPTIONS_URL) == 1  # the second run used the stored list
    _, out, _ = run("earnings-window", "--days", "2", "--no-cache")  # --no-cache does not re-download the 90 MB file
    assert sweb.count(OPTIONS_URL) == 1


def test_a_failed_day_makes_the_result_partial(sweb, run):
    sweb.add(DAY + "2026-10-13", unavailable())
    routes(sweb)
    code, out, err = run("earnings-window", "--days", "3")
    assert code == 10 and err is None and out["ok"] is False and out["complete"] is False
    assert [m["date"] for m in out["missing"]] == ["2026-10-13"]
    assert out["missing"][0]["source"] == "nasdaq_earnings"
    assert out["data"]["daysFetched"] == 2 and [r["symbol"] for r in out["data"]["rows"]] == ["AAPL", "GME"]
    assert any("incomplete" in w for w in out["warnings"])


def test_symbols_out_file_and_argument_limits(sweb, run, tmp_path):
    routes(sweb)
    target = tmp_path / "w.txt"
    code, out, _ = run("earnings-window", "--days", "2", "--symbols-out", str(target))
    assert code == 0 and target.read_text(encoding="utf-8").split() == ["AAPL", "GME", "JPM"]
    code, out, err = run("earnings-window", "--days", "2", "--from", "2026-13-40")
    assert code == 2 and err["error"] == "usage"
    for bad in ("26", "0", "x"):
        code, _, err = run("earnings-window", "--days", bad)
        assert code == 2 and err["error"] == "usage"
    code, _, err = run("earnings-window", "--days", "2", "--symbols-out", str(tmp_path / "no" / "such" / "w.txt"))
    assert code == 2 and "--symbols-out" in err["reason"]
