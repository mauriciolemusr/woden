"""v2 lane L3: tape-watch pass + wake + launcher. Offline: quotes, chains and alerts are fixtures."""

import importlib.util
import json
import re
from argparse import Namespace
from datetime import datetime, timezone
from pathlib import Path

import pytest

from woden_data import wake
from woden_data.commands import tape_watch as tw

NOW = datetime(2026, 11, 23, 16, 0, 0, tzinfo=timezone.utc)  # Monday 10:00 CT, regular session
SCRIPT = Path(r"C:\Users\you\AppData\Local\hermes\profiles\woden\scripts\tape_watch.py")


class _Deadline:
    def remaining(self):
        return 50.0


class Ctx:
    deadline = _Deadline()

    def __init__(self, now=NOW):
        self._now = now

    def now(self):
        return self._now


def quote(sym="GME", bid=27.30, ask=27.32, prev=26.66, age=20, status="REALTIME", delayed=False):
    return {"symbol": sym, "quoteStatus": status, "delayed": delayed, "dateTimeUTC": int(NOW.timestamp()) - age,
            "All": {"bid": bid, "ask": ask, "previousClose": prev}, "Product": {"symbol": sym}}


@pytest.fixture
def env(tmp_path, monkeypatch):
    ex = tmp_path / "exits"
    ex.mkdir()
    (ex / "GME-SHARES.json").write_text(json.dumps({"symbol": "GME", "vehicle": "SHARES", "qty": 20, "cost": 25.8, "watch": True}))
    monkeypatch.setattr(tw, "fetch_alerts", lambda s: {"status": "MISSING", "reason": "n/a", "items": []})
    monkeypatch.setattr(tw, "fetch_option", lambda plan, s: {"status": "MISSING", "reason": "off"})
    quotes_file = tmp_path / "q.json"

    def run(quotes, now=NOW, **kw):
        quotes_file.write_text(json.dumps(quotes))
        argv = dict(exits_dir=str(ex), levels=str(tmp_path / "none.json"), triggers=str(tmp_path / "none2.json"),
                    portfolio=str(tmp_path / "none3.json"), wake_dir=str(tmp_path / "wake"), db=str(tmp_path / "t.db"),
                    no_wake=False, test_cut=[], test_target=[], quotes_file=str(quotes_file), alerts_file=None)
        argv.update(kw)
        return tw.run(Namespace(**argv), Ctx(now))

    run.tmp, run.exits = tmp_path, ex
    return run


def fresh(env, name):
    """Own db and wake folder, so one test can run several independent passes."""
    return dict(db=str(env.tmp / f"{name}.db"), wake_dir=str(env.tmp / f"wake-{name}"))


def test_test_cut_starts_one_analysis_and_zero_orders(env):
    started = []
    out = env([quote(bid=27.30, ask=27.32)], test_cut=["GME=30"])
    assert out.data["counts"]["wakeFiles"] == 1 and out.data["trades"] == 0
    ev = out.data["events"][0]
    assert (ev["kind"], ev["symbol"]) == ("cut", "GME")
    again = env([quote()], test_cut=["GME=30"])  # same event: deduped, no second file
    assert again.data["wake"] == [] and again.data["events"][0]["wake"] == "deduped"
    launched = wake.launch_pending(lambda cmd: started.append(cmd) or 7, folder=env.tmp / "wake", prompt_dir=env.tmp / "p")
    assert len(started) == 1 and len(launched) == 1
    prompt = (env.tmp / "p" / launched[0]["file"].replace(".json", ".prompt.txt")).read_text(encoding="utf-8").lower()
    assert "never send any broker instruction" in prompt and "never sell" in prompt
    body = json.loads(next((env.tmp / "wake" / "launched").glob("*.json")).read_text(encoding="utf-8"))
    assert body["kind"] == "cut" and body["data"]["price"] == 27.31 and body["data"]["test"] is True
    assert body["data"]["asOf"] and body["data"]["source"] == "E*TRADE quotes"


def test_code_has_no_order_call():
    pattern = re.compile(r"api\.(place|preview|cancel)|import orders|woden_etrade\.orders|'place'|\"place\"|\"preview\"|\"cancel\"")
    for path in (Path(tw.__file__), Path(wake.__file__), SCRIPT):
        assert not pattern.search(path.read_text(encoding="utf-8")), path.name


def test_above_cut_no_event(env):
    out = env([quote()], test_cut=["GME=20"])
    assert out.data["events"] == [] and out.data["wake"] == []
    price = out.data["holdings"][0]["price"]
    assert price["mid"] == 27.31 and price["dayPct"] == pytest.approx(2.4, abs=0.1)


def test_levels_file_beats_triggers(env):
    lv = env.tmp / "levels.json"
    lv.write_text(json.dumps({"asOf": "A", "symbols": {"GME": {"cut": 27.5, "target": 40}}}))
    trg = env.tmp / "trg.json"
    trg.write_text(json.dumps({"X": {"symbol_match": "GME", "stock_stop": 10}}))
    out = env([quote()], levels=str(lv), triggers=str(trg))
    h = out.data["holdings"][0]
    assert h["cut"]["level"] == 27.5 and "watch_levels.json" in h["cut"]["src"] and h["target"]["level"] == 40
    assert [e["kind"] for e in out.data["events"]] == ["cut"]  # 27.31 <= 27.5
    lv.unlink()
    out = env([quote()], levels=str(lv), triggers=str(trg), **fresh(env, "b"))
    assert out.data["holdings"][0]["cut"]["src"] == "triggers.json stock_stop"


def test_target_hit_and_short_side_reverses(env):
    out = env([quote()], test_target=["GME=27"])
    assert [e["kind"] for e in out.data["events"]] == ["target"]
    (env.exits / "GME-SHARES.json").write_text(json.dumps({"symbol": "GME", "vehicle": "SHARES", "qty": 1, "watch": True, "side": "down"}))
    out = env([quote()], test_cut=["GME=27"], **fresh(env, "b"))
    assert [e["kind"] for e in out.data["events"]] == ["cut"]  # short side: the cut is ABOVE the price


def test_stale_and_delayed_quotes_give_no_trigger(env):
    out = env([quote(age=400)], test_cut=["GME=30"])
    assert out.data["events"] == [] and any("STALE" in w for w in out.warnings)
    out = env([quote(delayed=True)], test_cut=["GME=30"], **fresh(env, "b"))
    assert out.data["events"] == [] and any("LOUD" in w for w in out.warnings)


def test_thin_quote_needs_two_passes(env):
    thin = quote(bid=27.0, ask=27.6)  # spread 2.2%
    first = env([thin], test_cut=["GME=30"])
    assert first.data["events"] == [] and any("thin" in w for w in first.warnings)
    second = env([thin], test_cut=["GME=30"])
    assert [e["kind"] for e in second.data["events"]] == ["cut"]


def test_move5_at_five_percent_only(env):
    assert env([quote(bid=27.9, ask=27.92, prev=26.66)]).data["events"] == []  # +4.7%
    out = env([quote(bid=25.0, ask=25.02, prev=26.66)], **fresh(env, "b"))  # -6.1%
    assert [e["kind"] for e in out.data["events"]] == ["move5"] and "down" in out.data["events"][0]["summary"]


def test_shock_from_stored_sample(env):
    db = env.tmp / "s.db"
    conn = tw._db(db)
    conn.execute("INSERT INTO tape_samples VALUES (?,?,?,?)", ("2026-11-23T09:54:00-06:00", "GME", 26.50, "E*TRADE quotes"))
    conn.commit()
    conn.close()
    out = env([quote()], db=str(db))  # 6 min ago 26.50 -> 27.31 = +3.06%
    assert [e["kind"] for e in out.data["events"]] == ["shock"] and "+3.1%" in out.data["events"][0]["summary"]


def test_option_value_vs_cost_and_floor(env, monkeypatch):
    (env.exits / "GME-30C.json").write_text(json.dumps({
        "symbol": "GME", "vehicle": "CALL", "right": "CALL", "strike": 30, "expiry": "2027-01-15", "qty": 4, "cost": 1.58,
        "watch": True, "ref_option_mid_below": 1.2}))
    monkeypatch.setattr(tw, "fetch_option", lambda plan, s: {"status": "ok", "bid": 1.10, "ask": 1.18, "mid": 1.14, "quoteType": "REALTIME", "asOf": "A", "source": "E*TRADE chains"})
    out = env([quote()])
    opt = next(h for h in out.data["holdings"] if h["kind"] == "OPTION")
    assert opt["valueUsd"] == 456.0 and opt["vsCostPct"] == pytest.approx(-27.85, abs=0.01)
    assert [e["kind"] for e in out.data["events"]] == ["cut"] and "01/15 $30C" in out.data["events"][0]["summary"]


def test_missing_quote_is_missing_not_zero(env):
    out = env([])
    assert out.data["holdings"][0]["price"] == "MISSING" and out.missing and out.data["events"] == []


def test_fills_from_alerts_inbox_are_listed_once(env):
    f = env.tmp / "alerts.json"
    f.write_text(json.dumps({"alerts": [{"id": "a1", "time": "10:01", "text": "Your order to BUY 10 GME shares was filled at 27.30"},
                                         {"id": "a2", "text": "Price alert: SPY crossed 700"}]}))
    first = env([quote()], alerts_file=str(f))
    assert [x["id"] for x in first.data["alerts"]["newFills"]] == ["a1"]
    assert env([quote()], alerts_file=str(f)).data["alerts"]["newFills"] == []


def test_session_of_and_script_gate():
    ct = wake.CT
    assert tw.session_of(datetime(2026, 11, 23, 8, 29, tzinfo=ct)) == "pre"
    assert tw.session_of(datetime(2026, 11, 23, 8, 30, tzinfo=ct)) == "regular"
    assert tw.session_of(datetime(2026, 11, 23, 15, 0, tzinfo=ct)) == "post"
    assert tw.session_of(datetime(2026, 11, 23, 19, 0, tzinfo=ct)) == "closed"
    assert tw.session_of(datetime(2026, 11, 22, 10, 0, tzinfo=ct)) == "closed"  # Sunday
    spec = importlib.util.spec_from_file_location("tape_watch_script", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.due(datetime(2026, 11, 23, 10, 7, tzinfo=ct))  # every minute in session
    assert mod.due(datetime(2026, 11, 23, 7, 30, tzinfo=ct)) and not mod.due(datetime(2026, 11, 23, 7, 31, tzinfo=ct))
    assert mod.due(datetime(2026, 11, 23, 16, 0, tzinfo=ct)) and not mod.due(datetime(2026, 11, 23, 20, 0, tzinfo=ct))
    assert not mod.due(datetime(2026, 11, 22, 10, 0, tzinfo=ct))
