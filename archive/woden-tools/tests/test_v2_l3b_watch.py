"""Lane v2-L3b: watch sweep. Offline: fake quotes, temp DB and temp state folder. No network, no order, no message."""

import datetime as dt
import json
import time

import pytest

from woden_data.watch import base as base_mod
from woden_data.watch import board, feed, pace, rules, schedule, store, sweep, triggers, universe, values
from woden_data.watch.feed import Feed

DAY = dt.date(2026, 11, 24)  # Tuesday


def utc_at(hhmm: str, day=DAY) -> dt.datetime:
    h, m = map(int, hhmm.split(":"))
    return dt.datetime(day.year, day.month, day.day, h, m, tzinfo=schedule.CT).astimezone(dt.timezone.utc)


def quote(sym, last, prev=100.0, high=None, low=None, open_=None, volume=100_000, bid=None, ask=None, age=10, now=None, status="REALTIME"):
    now = now or utc_at("10:15")
    return {
        "symbol": sym, "quoteStatus": status, "delayed": status == "DELAYED", "dateTimeUTC": int(now.timestamp()) - age,
        "All": {"lastTrade": last, "previousClose": prev, "high": high or last, "low": low or last, "open": open_ or prev,
                "totalVolume": volume, "bid": bid if bid is not None else last - 0.01, "ask": ask if ask is not None else last + 0.01,
                "timeOfLastTrade": int(now.timestamp()) - age},
    }


class Env:
    """Temp state + DB + watchlist; a fake fetch; a recording wake writer."""

    def __init__(self, tmp_path, monkeypatch, names=("AAA", "BBB", "CCC")):
        monkeypatch.setenv(rules.ENV_STATE_DIR, str(tmp_path / "state"))
        monkeypatch.setenv(rules.ENV_DB, str(tmp_path / "watch.sqlite"))
        monkeypatch.setenv(rules.ENV_WATCHLIST, str(tmp_path / "watchlist.txt"))
        (tmp_path / "state").mkdir()
        (tmp_path / "watchlist.txt").write_text("\n".join(names) + "\n")
        self.state = tmp_path / "state"
        self.conn = store.connect(rules.db_path())
        self.quotes: dict = {}
        self.wakes: list = []
        self.names = names
        for n in names:  # base: close 100, ATR 2, avg volume 1M, prior-day high 101
            store.save_base(self.conn, n, "2026-11-23", {"symbol": n, "asOfDate": "2026-11-23", "close": 100.0, "atr": 2.0, "avgVol20": 1_000_000.0,
                                                          "pdh": 101.0, "pdl": 98.0, "sma20": 100.0, "gaps": []})
        self.conn.commit()

    def fetch(self, symbols, seconds=8.0):
        f = Feed()
        f.items = {s: self.quotes[s] for s in symbols if s in self.quotes}
        f.requests = 1
        return f

    def waker(self, source, kind, symbol, summary, data, dedupe_key):
        if any(w[5] == dedupe_key for w in self.wakes):
            return None
        self.wakes.append((source, kind, symbol, summary, data, dedupe_key))
        return self.state / "wake" / f"{len(self.wakes)}.json"

    def sweep(self, slot, **kw):
        return sweep.run_sweep(now=utc_at(slot), slot=slot, fetch_fn=self.fetch, waker=self.waker, conn=self.conn, **kw)


@pytest.fixture
def env(tmp_path, monkeypatch):
    return Env(tmp_path, monkeypatch)


# ---- schedule and pace -------------------------------------------------


def test_schedule_counts_and_calendar():
    slots = schedule.slots_for(DAY)
    assert [s for s, ses in slots if ses == "regular"].__len__() == 28
    assert sum(1 for _, ses in slots if ses != "regular") == 8
    assert schedule.slots_for(dt.date(2026, 11, 26)) == []  # Thanksgiving closed
    assert schedule.slots_for(dt.date(2026, 11, 28)) == []  # Saturday
    early = schedule.slots_for(dt.date(2026, 11, 27))
    assert ("12:05", "regular") in early and ("14:55", "regular") not in early and not any(s == "post" for _, s in early)
    assert schedule.find_slot(schedule.to_ct(utc_at("10:17"))) == ("10:15", "regular")
    assert schedule.find_slot(schedule.to_ct(utc_at("10:23"))) is None or schedule.find_slot(schedule.to_ct(utc_at("10:23")))[0] == "10:30"


def test_pace_curve_example_and_own_curve():
    assert pace.share(schedule.minutes("10:00")) == pytest.approx(0.26)
    assert pace.share(schedule.minutes("09:15")) == pytest.approx(0.15)  # straight line between 09:00 and 09:30
    assert pace.pace(3_900_000, 10_000_000, schedule.minutes("10:00")) == pytest.approx(1.5)
    assert pace.pace(None, 10_000_000, 600) is None and pace.pace(1, None, 600) is None
    assert pace.share(schedule.minutes("08:00")) is None
    day = {"10:00": 300, "11:00": 400, "12:00": 500, "15:05": 1000}
    assert pace.own_curve({f"d{i}": day for i in range(19)}) is None  # under 20 sessions: starting curve stays
    curve = pace.own_curve({f"d{i}": day for i in range(20)})
    assert curve and pace.share(schedule.minutes("10:00"), curve) == pytest.approx(0.3)


# ---- one quote -> one row ----------------------------------------------


def test_row_ok_missing_stale_extended_and_zero_is_missing():
    now = utc_at("10:15")
    ok = feed.row_from_quote("AAA", quote("AAA", 101.0, bid=0.0, ask=0.0), "regular", now, "2026-11-24", "10:15", 1)
    assert ok["status"] == "OK" and ok["bid"] is None and ok["ask"] is None  # 0 is MISSING, never a price
    assert feed.row_from_quote("AAA", None, "regular", now, "d", "10:15", 1)["status"] == "MISSING"
    assert feed.row_from_quote("AAA", quote("AAA", 101.0, age=400), "regular", now, "d", "10:15", 1)["status"] == "STALE"
    assert feed.row_from_quote("AAA", quote("AAA", 101.0, age=400), "post", now, "d", "15:30", 1)["status"] == "OK"  # no stale rule outside session
    assert feed.row_from_quote("AAA", quote("AAA", 101.0, status="DELAYED"), "regular", now, "d", "10:15", 1)["status"] == "DELAYED"
    ext = quote("AAA", 101.0)
    ext["All"]["ExtendedHourQuoteDetail"] = {"lastPrice": 103.5, "timeOfLastTrade": int(now.timestamp()) - 5}
    row = feed.row_from_quote("AAA", ext, "post", now, "d", "16:15", 1)
    assert row["last"] == 103.5 and row["price_kind"] == "extended"
    assert feed.to_etrade("BRK-B") == "BRK.B"


def test_values_formulas():
    row = {"last": 102.0, "prev_close": 100.0, "open": 101.0, "day_low": 99.0, "day_high": 103.0, "bid": 101.9, "ask": 102.1, "volume": 520_000}
    hist = [{"last": 101.0, "status": "OK", "slot": "10:00"}, {"last": 100.0, "status": "OK", "slot": "09:45"}][::-1]
    v = values.compute(row, hist, {"avgVol20": 1_000_000}, "10:15", True, 0.005, 0.01)
    assert v["day_move"] == pytest.approx(0.02) and v["move_open"] == pytest.approx(102 / 101 - 1)
    assert v["range_pos"] == pytest.approx(0.75) and v["spread"] == pytest.approx(0.2 / 102)
    assert v["move_15"] == pytest.approx(102 / 101 - 1) and v["move_30"] == pytest.approx(0.02)
    assert v["vs_sector"] == pytest.approx(0.015) and v["vs_market"] == pytest.approx(0.01)
    assert v["pace"] == pytest.approx(520_000 / (1_000_000 * pace.share(schedule.minutes("10:15"))))
    assert values.compute({**row, "volume": None}, [], {"avgVol20": 1e6}, "10:15", True, None, None)["pace"] is None
    assert values.range_position(5, 5, 5) is None  # flat range: MISSING, not 0


# ---- trigger rules -----------------------------------------------------


BASE = {"atr": 2.0, "close": 100.0}  # ATR% = 2.0


def tk(**kw):
    return {"last": 100.0, "prev_close": 100.0, "session": "regular", "as_of": "x", "source": "s", "slot": "10:15", **kw}


def test_t1_cross_rules():
    lv = [{"key": "pdh", "price": 101.0, "label": "prior-day high"}]
    assert triggers.t1("A", tk(last=101.4), None, BASE, lv) == []  # past by 0.2 ATR, one sweep: no
    one = triggers.t1("A", tk(last=101.5), None, BASE, lv)
    assert one and one[0].direction == "up" and not one[0].strong
    two = triggers.t1("A", tk(last=101.2), {"last": 101.1}, BASE, lv)  # past on 2 sweeps in a row
    assert two and two[0].data["twoSweeps"]
    assert triggers.t1("A", tk(last=101.5, pace=1.6), None, BASE, lv)[0].strong
    # no cross when the prior close was already above the level (a name above SMA50 for weeks)
    assert triggers.t1("A", tk(last=105, prev_close=103), {"last": 104}, BASE, lv) == []
    down = triggers.t1("A", tk(last=97.4), None, BASE, [{"key": "pdl", "price": 98.0, "label": "prior-day low"}])
    assert down and down[0].direction == "down"


def test_t3_t4_t5_thresholds():
    assert triggers.t3("A", tk(pace=2.0, day_move=0.011), BASE, schedule.minutes("10:15"))  # pace 2 and move 0.5 ATR% (1%)
    assert not triggers.t3("A", tk(pace=2.0, day_move=0.009), BASE, 615)
    assert triggers.t3("A", tk(pace=3.0, day_move=0.0), BASE, 615)  # pace 3 alone
    assert not triggers.t3("A", tk(pace=3.5, day_move=0.05), BASE, schedule.minutes("08:35"))  # none at 08:35
    assert triggers.t3("A", tk(pace=3.5, day_move=0.05), BASE, schedule.minutes("08:45"))  # 08:45: the numbers are 3.0 and 4.0
    assert not triggers.t3("A", tk(pace=3.9, day_move=0.0), BASE, schedule.minutes("08:45"))  # alone needs 4.0 before 09:00
    assert triggers.t3("A", tk(pace=3.0, day_move=0.02), BASE, 615)[0].strong
    assert not triggers.t4("A", tk(day_move=0.029), BASE) and triggers.t4("A", tk(day_move=0.03), BASE)
    assert not triggers.t4("A", tk(day_move=0.03), {}) and triggers.t4("A", tk(day_move=0.05), {})[0].strong  # no ATR: only 5%
    assert triggers.t4("A", tk(day_move=-0.05), BASE)[0].direction == "down"
    assert not triggers.t5("A", tk(move_15=0.014), BASE, 15) and triggers.t5("A", tk(move_15=0.015), BASE, 15)
    assert triggers.t5("A", tk(move_15=0.03), BASE, 15)[0].data["newsSearch"]
    assert not triggers.t5("A", tk(move_15=0.03), BASE, 45)  # not a 15-minute move


def test_t6_t6s_t7_t8():
    assert triggers.t6("A", tk(day_move=0.03, vs_sector=0.025, vs_market=0.025), BASE, "XLK", 0.005, 0.005)[0].strong
    assert triggers.t6("A", tk(day_move=-0.012, vs_sector=-0.022), BASE, "XLK", 0.011, 0.0)  # against its sector
    assert not triggers.t6("A", tk(day_move=0.03, vs_sector=0.019), BASE, "XLK", 0.011, 0.0)
    assert triggers.t6s("XLK", tk(day_move=0.016), 0.004, ["A", "B"])[0].data["names"] == ["A", "B"]
    assert not triggers.t6s("XLK", tk(day_move=0.016), 0.010, ["A"])  # only 0.6 points vs SPY
    assert triggers.t6s("XLK", tk(day_move=0.026), 0.0, [])[0].strong
    g = triggers.t7("A", tk(session="pre", last=102.0), BASE, [])
    assert g and not g[0].strong and triggers.t7("A", tk(session="pre", last=102.0), BASE, [{"price": 101.0, "label": "x"}])[0].strong
    assert not triggers.t7("A", tk(session="pre", last=101.9), BASE, [])
    assert triggers.t7("A", tk(session="pre", last=105.0), {}, [])[0].strong  # 5% needs no ATR
    assert triggers.t8("A", tk(), True, "std", "n1", None)[0].strong and not triggers.t8("A", tk(), False, "std", "n1", 0.01)[0].strong
    assert triggers.t8("A", tk(), False, "std", "n1", -0.021)[0].strong


# ---- the sweep ---------------------------------------------------------


def fill(env, last=100.0, **over):
    """Quotes for every symbol of the universe; `over` = {symbol: quote}."""
    uni = universe.build()
    env.quotes = {s: quote(s, 100.0) for s in uni.symbols}
    env.quotes.update(over)
    return uni


def test_sweep_every_symbol_present_or_missing_and_under_10s(env):
    uni = fill(env)
    del env.quotes["BBB"]
    out = env.sweep("10:15")
    rows = env.conn.execute("SELECT symbol, status FROM watch_ticks WHERE day='2026-11-24' AND slot='10:15'").fetchall()
    assert {r["symbol"] for r in rows} == set(uni.symbols)
    assert [r["symbol"] for r in rows if r["status"] == "MISSING"] == ["BBB"]
    assert out["missingSymbols"] == ["BBB"] and out["status"] == "partial" and out["seconds"] < 10
    assert env.conn.execute("SELECT last FROM watch_ticks WHERE symbol='BBB'").fetchone()["last"] is None  # NULL, not 0


def test_strong_trigger_starts_one_analysis_and_no_message(env):
    fill(env, AAA=quote("AAA", 101.6, volume=500_000), BBB=quote("BBB", 101.6, volume=100_000))
    out = env.sweep("10:15")
    assert [w[2] for w in env.wakes] == ["AAA"]  # AAA strong (pace 1.7); BBB weak goes to the board
    src, kind, sym, summary, data, key = env.wakes[0]
    assert src == "watch-sweep" and kind == "trigger:T1" and "prior-day high" in summary and data["asOf"] and data["source"] == "E*TRADE quotes"
    assert out["triggerCountsToday"]["T1"] == 2
    b = json.loads((env.state / "watch_board.json").read_text())
    assert {e["symbol"]: e["state"] for e in b["entries"]} == {"AAA": "analysis", "BBB": "board"}
    assert not (env.state / "wake").exists()  # the test waker wrote nothing; the sweep sends no message of its own
    again = env.sweep("10:30", )  # same level again: one trigger per type per name per level per day
    assert again["newTriggers"] == [] and len(env.wakes) == 1


def test_stale_and_thin_quotes_do_not_fire(env):
    fill(env, AAA=quote("AAA", 101.6, volume=500_000, age=400), BBB=quote("BBB", 101.6, volume=500_000, bid=100.5, ask=102.7))
    out = env.sweep("10:15")
    assert out["staleSymbols"] == ["AAA"] and out["newTriggers"] == []  # STALE: no trigger; BBB thin (spread 2%): first sweep waits
    assert env.wakes == []
    env.quotes["BBB"] = quote("BBB", 101.7, volume=550_000, bid=100.5, ask=102.8, now=utc_at("10:30"))
    out2 = env.sweep("10:30")
    assert [t["symbol"] for t in out2["newTriggers"]] == ["BBB"]  # second sweep in a row: fires


def test_combo_held_and_sixty_minute_rule(env):
    fill(env, AAA=quote("AAA", 101.6, volume=100_000))
    env.sweep("10:15")  # weak T1: board only
    assert env.wakes == []
    env.quotes["AAA"] = quote("AAA", 104.5, volume=100_000, now=utc_at("10:30"))
    env.sweep("10:30")  # T4 (4.5%) is strong -> analysis; then the 60-minute rule blocks another weak one
    assert [w[1] for w in env.wakes] == ["trigger:T4"]
    env.quotes["AAA"] = quote("AAA", 106.0, volume=100_000, now=utc_at("10:45"))
    out = env.sweep("10:45")
    assert len(env.wakes) == 1  # a new trigger inside 60 minutes of the last analysis: no second start
    assert all(t["action"] != "analysis" for t in out["newTriggers"])


def test_two_weak_triggers_in_one_direction_start_an_analysis(env):
    fill(env, AAA=quote("AAA", 101.6, volume=100_000))
    env.sweep("10:15")  # weak T1 up: board
    assert env.wakes == []
    env.quotes["AAA"] = quote("AAA", 103.0, volume=100_000, now=utc_at("10:30"))
    out = env.sweep("10:30")  # weak T4 up (3%) inside 30 minutes of the T1 up: a combination
    assert [(t["type"], t["strong"], t["combo"], t["action"]) for t in out["newTriggers"]] == [("T4", False, True, "analysis")]


def test_held_name_any_trigger_starts_analysis(env):
    (env.state / "portfolio_state.json").write_text(json.dumps({"stock": {"positions": [{"symbol": "CCC", "quantity": 1}]}}))
    fill(env, CCC=quote("CCC", 101.6, volume=100_000))  # weak T1, but held
    env.sweep("10:15")
    assert [w[2] for w in env.wakes] == ["CCC"] and env.wakes[0][4]["held"] is True


def test_close_check_grades_and_counts_in_log(env):
    fill(env, AAA=quote("AAA", 101.6, volume=500_000, high=103, low=100))
    env.sweep("10:15")
    env.quotes["AAA"] = quote("AAA", 102.9, volume=900_000, high=103, low=100, now=utc_at("14:45"))
    out = env.sweep("14:45")
    assert out["closeCheck"] and out["closeCheck"][0]["held"] is True  # range position 0.97 >= 0.75
    env.quotes["AAA"] = quote("AAA", 102.0, volume=1_100_000, high=103, low=100, now=utc_at("15:05"))
    close = env.sweep("15:05")
    g = env.conn.execute("SELECT grade_close, close_held FROM triggers WHERE symbol='AAA' LIMIT 1").fetchone()
    assert g["close_held"] == 1 and g["grade_close"] == pytest.approx((102.0 / 101.6 - 1) * 100, abs=0.01)
    assert close["grades"]["byType"]["T1"]["grade_close"]["n"] >= 1
    log = rules.log_path().read_text()
    assert "triggers today: T1=" in log and "T6s=" in log and "T8=" in log
    rep = sweep.run_day_report("2026-11-24", now=utc_at("15:10"), conn=env.conn)
    assert rep["regular"]["stored"] == 3 and "10:30" in rep["regular"]["absent"] and rep["pre"]["stored"] == 0


def test_levels_file_over_technicals_and_fallback(env):
    fill(env, AAA=quote("AAA", 111.0, prev=110.0, volume=100_000))
    # fallback: technicals base only (close 100 vs prior close 110: stale base -> not used, loud warning)
    out = env.sweep("10:15")
    assert any("AAA" in w and "not used" in w for w in out["warnings"])
    (env.state / "watch_levels.json").write_text(json.dumps({"v": 1, "asOf": "2026-11-23T20:00:00-06:00", "symbols": {
        "AAA": {"support": [105.0], "resistance": [111.0, 112.0], "gaps": [], "atr": 2.0, "asOf": "2026-11-23",
                "ref": {"prior_close": 110.0, "prior_high": 111.0, "prior_low": 108.0, "avg_vol20": 1_000_000.0}}}}))
    env.quotes["AAA"] = quote("AAA", 111.6, prev=110.0, volume=100_000, now=utc_at("10:30"))
    out = env.sweep("10:30")
    t = [x for x in out["newTriggers"] if x["symbol"] == "AAA" and x["type"] == "T1"]
    assert {x["level"] for x in t} >= {"pdh", "L7:r:111"}  # file levels in use: prior-day high and an L7 resistance


def test_t2_wait_for_and_news_hit(env):
    (env.state / "watch_levels.json").write_text(json.dumps({"v": 1, "asOf": "x", "symbols": {"AAA": {"wait_for": 100.3, "side": "call"}}}))
    fill(env)
    out = env.sweep("10:15")
    assert [(t["type"], t["action"]) for t in out["newTriggers"]] == [("T2", "analysis")]  # T2 is always strong
    res = sweep.run_news_hit("BBB", "top", "n1", now=utc_at("10:20"), fetch_fn=env.fetch, waker=env.waker, conn=env.conn)
    assert res["newTriggers"][0]["type"] == "T8" and res["newTriggers"][0]["strong"] and env.wakes[-1][1] == "trigger:T8"


def test_board_check_and_early_outs(env):
    fill(env, AAA=quote("AAA", 101.6, volume=100_000))
    env.sweep("10:15")
    res = sweep.run_board_check(now=utc_at("11:31"), universe=universe.build(), conn=env.conn)
    assert res["slot"] == "11:30" and res["entries"][0]["symbol"] == "AAA" and res["entries"][0]["newSinceLastCheck"]
    assert sweep.run_board_check(now=utc_at("12:40"), conn=env.conn)["status"] == "skipped"
    assert sweep.run_sweep(now=utc_at("10:15", dt.date(2026, 11, 26)), conn=env.conn)["status"] == "skipped"  # Thanksgiving
    no_token = sweep.run_sweep(now=utc_at("10:15"), slot="10:15", fetch_fn=lambda s, t: Feed(errors=["E*TRADE token is DEAD"]), waker=env.waker, conn=env.conn)
    assert no_token["status"] == "error" and no_token["stored"] == 0  # every symbol stored as MISSING


def test_command_is_discovered():
    from woden_data import cli

    commands, broken = cli.discover()
    assert "watch-sweep" in commands and "watch_sweep" not in broken
    assert cli.build_parser(commands).parse_args(["watch-sweep", "--task", "day-report"]).task == "day-report"
