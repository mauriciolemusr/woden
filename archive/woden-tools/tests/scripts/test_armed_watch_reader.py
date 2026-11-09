"""T5 watch_reader (lane armed). Offline: quotes and bars are injected, the root is a scratch copy, nothing reaches E*TRADE.

The clock is fixed to Friday 2026-11-06 (13:15 CT = open, 15:30 CT = after the close).
"""
import datetime as dt
import importlib.util
import json
import os
import sys

import pytest

from _woden_scripts import SCRIPTS, need

need("watch_reader.py")
need("memory_register.py")
sys.path.insert(0, str(SCRIPTS))
_spec = importlib.util.spec_from_file_location("watch_reader_t", SCRIPTS / "watch_reader.py")
wr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(wr)

OPEN = "2026-11-06T13:15:00-06:00"
POST = "2026-11-06T15:30:00-06:00"


def clock(s):
    return wr.now_ct(s)


def verdict_md(sym, status="ARMED", trig=None, expires="2026-11-20"):
    v = {"sym": sym, "status": status}
    if trig is not None:
        v["trigger"] = dict(trig, expires=expires)
    return "# %s\n\n## 8. Verdict\n```json\n%s\n```\n" % (sym, json.dumps(v))


@pytest.fixture
def root(tmp_path):
    r = tmp_path / "woden"
    (r / "workspace" / "state").mkdir(parents=True)
    (r / "workspace" / "exits").mkdir(parents=True)
    return r


def put_verdict(root, day, sym, **kw):
    d = root / "workspace" / "research" / "daily" / day
    d.mkdir(parents=True, exist_ok=True)
    (d / (sym + ".md")).write_text(verdict_md(sym, **kw), encoding="utf-8")


def put_register(root, items):
    base = {"kind": "hold", "scope": {"type": "ticker", "value": "GME"}, "text": "t", "quote": "q", "decision_ref": "2026-11-05",
            "effect": ["no_new_pitch"], "created": "2026-11-05", "expires": {"date": "2026-11-12", "event": None}, "status": "active"}
    reg = {"schema": "woden-memory-register.v1", "meta": {"high_water": 1, "updated_at": None}, "history": [],
           "items": [dict(base, **i) for i in items]}
    (root / "workspace" / "state" / "memory-register.json").write_text(json.dumps(reg))


def quote(px, low=None, high=None, age=5):
    return {"delayed": False, "dateTimeUTC": dt.datetime.now().timestamp() - age,
            "All": {"lastTrade": px, "bid": px - 0.01, "ask": px + 0.01, "low": low if low is not None else px - 1, "high": high if high is not None else px + 1}}


def quotes_of(**qs):
    return lambda syms: ({s: qs[s] for s in syms if s in qs}, None)


def bars_of(close, low, high, volume, avg=1_000_000, today="2026-11-06", rt="2026-11-06T16:00:00-05:00"):
    bars = [{"date": "2026-10-%02d" % (i + 1), "open": 1, "high": 1, "low": 1, "close": 1, "volume": avg} for i in range(20)]
    bars.append({"date": today, "open": close, "high": high, "low": low, "close": close, "volume": volume})
    return lambda sym: ({"bars": bars, "meta": {"regularMarketTime": rt}}, None)


def events(root):
    p = root / "workspace" / "state" / "events.jsonl"
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


def run(root, when, q, b=None):
    return wr.run_pass(wr.paths(str(root)), clock(when), quotes_fn=q, bars_fn=b or bars_of(1, 1, 1, 1))


TOUCH = {"type": "touch", "level": 500.5}


def test_touch_hit_writes_one_event_and_the_second_run_adds_none(root):
    put_verdict(root, "2026-11-06", "SPY", trig=TOUCH)
    q = quotes_of(SPY=quote(500.0, low=499.0, high=501.0))
    rc, lines = run(root, OPEN, q)
    assert rc == 0 and any(x.startswith("HIT armed_hit SPY") for x in lines)
    ev = events(root)
    assert len(ev) == 1
    assert set(ev[0]) == {"at", "kind", "sym", "source_file", "trigger", "px", "basis"}
    assert ev[0]["kind"] == "armed_hit" and ev[0]["sym"] == "SPY" and ev[0]["source_file"].endswith("research/daily/2026-11-06/SPY.md")
    rc, lines = run(root, "2026-11-06T13:16:00-06:00", q)
    assert rc == 0 and len(events(root)) == 1 and "hit already logged today" in " ".join(lines)
    put_verdict(root, "2026-11-09", "SPY", trig=TOUCH)                 # a new day, a new file: it may fire again
    run(root, "2026-11-09T09:20:00-06:00", q)   # gD: not_before 09:15 CT, so 09:00 no longer fires
    assert len(events(root)) == 2


def test_touch_miss_writes_nothing(root):
    put_verdict(root, "2026-11-06", "SPY", trig=TOUCH)
    rc, lines = run(root, OPEN, quotes_of(SPY=quote(490.0, low=489.0, high=491.0)))
    assert rc == 0 and events(root) == [] and "no new hits" in lines[1]


def test_expired_armed_is_skipped_and_a_newer_no_cancels_an_older_armed(root):
    put_verdict(root, "2026-11-06", "SPY", trig=TOUCH, expires="2026-11-05")
    put_verdict(root, "2026-11-04", "QQQ", trig=TOUCH)
    put_verdict(root, "2026-11-06", "QQQ", status="NO")
    rc, lines = run(root, OPEN, quotes_of(SPY=quote(500.5), QQQ=quote(500.5)))
    assert events(root) == [] and "0 armed" in lines[0] and "1 expired" in lines[0]


def test_register_close_above_is_pending_before_the_close_then_hits_on_the_final_bar(root):
    put_register(root, [{"id": "MEM-0007", "trigger": {"type": "close_above", "level": 25.5}}])
    q = quotes_of(GME=quote(26.0))
    rc, lines = run(root, OPEN, q)
    assert rc == 0 and events(root) == [] and any("pending close" in x and "MEM-0007" in x for x in lines)
    rc, lines = run(root, POST, q, bars_of(close=26.1, low=25.0, high=26.3, volume=1))
    ev = events(root)
    assert len(ev) == 1 and ev[0]["kind"] == "register_trigger" and ev[0]["mem_id"] == "MEM-0007" and "source_file" not in ev[0]
    assert any("MEM-0007 trigger met: Woden may revoke" in x for x in lines)


def test_close_above_no_hit_at_the_level_or_when_the_bar_is_not_final_or_not_today(root):
    put_register(root, [{"id": "MEM-0007", "trigger": {"type": "close_above", "level": 25.5}}])
    q = quotes_of(GME=quote(26.0))
    run(root, POST, q, bars_of(close=25.5, low=25.0, high=26.3, volume=1))
    assert events(root) == []
    rc, lines = run(root, "2026-11-06T15:02:00-06:00", q, bars_of(close=26.1, low=25, high=26.3, volume=1, rt="2026-11-06T14:59:00-05:00"))
    assert events(root) == [] and any("not final" in x for x in lines)
    rc, lines = run(root, POST, q, bars_of(close=26.1, low=25, high=26.3, volume=1, today="2026-11-05"))
    assert events(root) == [] and any("no bar for today" in x for x in lines)


def test_close_below_hits_on_a_lower_final_close(root):
    put_verdict(root, "2026-11-06", "XLE", trig={"type": "close_below", "level": 90.0})
    run(root, POST, quotes_of(XLE=quote(89.0)), bars_of(close=89.0, low=88.5, high=91.0, volume=1))
    assert len(events(root)) == 1


ZONE = {"type": "close_in_zone_with_buyers", "zone": [515, 520], "vol_x": 1.2, "close_loc_min": 0.6}


@pytest.mark.parametrize("close,low,high,volume,hits", [
    (518.0, 514.0, 518.5, 1_500_000, 1),   # in zone, 1.5x volume, close location 0.89
    (518.0, 514.0, 518.5, 1_000_000, 0),   # volume 1.0x < 1.2x
    (516.0, 514.0, 522.0, 1_500_000, 0),   # close location 0.25 (closed near the low)
    (523.0, 514.0, 523.5, 1_500_000, 0),   # close outside the zone
])
def test_close_in_zone_with_buyers_needs_zone_volume_and_close_location(root, close, low, high, volume, hits):
    put_verdict(root, "2026-11-06", "MSFT", trig=ZONE)
    run(root, POST, quotes_of(MSFT=quote(close)), bars_of(close=close, low=low, high=high, volume=volume))
    assert len(events(root)) == hits


def test_market_state_min_unknown_means_no_hit_and_a_met_state_allows_it(root):
    put_verdict(root, "2026-11-06", "SPY", trig=dict(TOUCH, market_state_min="BOTTOM-FORMING"))
    q = quotes_of(SPY=quote(500.0, low=499.0, high=501.0))
    run(root, OPEN, q)
    assert events(root) == []                                         # no state/market.json: fail closed
    (root / "workspace" / "state" / "market.json").write_text(json.dumps({"bottom_state": "SELLING"}))
    run(root, OPEN, q)
    assert events(root) == []
    (root / "workspace" / "state" / "market.json").write_text(json.dumps({"bottom_state": "CONFIRMED-UPTREND"}))
    run(root, OPEN, q)
    assert len(events(root)) == 1


def test_delayed_or_stale_quote_never_hits(root):
    put_verdict(root, "2026-11-06", "SPY", trig=TOUCH)
    q = quote(500.0, low=499.0, high=501.0)
    run(root, OPEN, quotes_of(SPY=dict(q, delayed=True)))
    run(root, OPEN, quotes_of(SPY=quote(500.0, low=499.0, high=501.0, age=900)))
    assert events(root) == []


def test_quote_failure_is_exit_2_and_never_writes(root):
    put_verdict(root, "2026-11-06", "SPY", trig=TOUCH)
    rc, lines = run(root, OPEN, lambda syms: ({}, "quote pull failed: login needed"))
    assert rc == 2 and any("ERROR: quote pull failed" in x for x in lines) and events(root) == []


def test_weekend_and_no_triggers_make_no_quote_call(root):
    put_verdict(root, "2026-11-06", "SPY", trig=TOUCH)

    def boom(syms):
        raise AssertionError("no quote call expected")

    rc, lines = run(root, "2026-11-07T11:00:00-06:00", boom)            # Saturday
    assert rc == 0 and "(closed)" in lines[0]
    (root / "workspace" / "research").rename(root / "workspace" / "r2")
    rc, lines = run(root, OPEN, boom)                                    # nothing to watch
    assert rc == 0


def test_it_never_edits_research_files_or_the_register(root):
    put_verdict(root, "2026-11-06", "SPY", trig=TOUCH)
    put_register(root, [{"id": "MEM-0007", "trigger": {"type": "close_above", "level": 25.5}}])
    files = [root / "workspace" / "research" / "daily" / "2026-11-06" / "SPY.md", root / "workspace" / "state" / "memory-register.json"]
    before = [(f.read_bytes(), os.path.getmtime(f)) for f in files]
    run(root, POST, quotes_of(SPY=quote(500.0, low=499.0, high=501.0), GME=quote(26.0)), bars_of(close=26.0, low=25, high=26.5, volume=1))
    assert len(events(root)) == 2
    assert before == [(f.read_bytes(), os.path.getmtime(f)) for f in files]


def test_legacy_watch_files_are_counted_not_read_and_moved_only_when_the_switch_is_on(root):
    ex = root / "workspace" / "exits"
    for n in ("WATCH-AAA-1.json", "WATCH-BBB-2.json"):
        (ex / n).write_text("{}")
    rc, lines = run(root, OPEN, quotes_of())
    assert "legacy WATCH files: 2, not read" in lines[-1] and len(list(ex.glob("WATCH-*.json"))) == 2
    sw = root / "workspace" / "state" / "rule_switches.json"
    sw.write_text(json.dumps({"A1_armed_replaces_watch": {"on": False}}))
    run(root, OPEN, quotes_of())
    assert len(list(ex.glob("WATCH-*.json"))) == 2
    sw.write_text(json.dumps({"A1_armed_replaces_watch": {"on": True}}))
    rc, lines = run(root, OPEN, quotes_of())
    arch = root / "workspace" / "research" / "archive" / "watch-2026-11-06"
    assert "2 archived" in lines[-1] and len(list(arch.glob("WATCH-*.json"))) == 2 and not list(ex.glob("WATCH-*.json"))


def test_main_cli_prints_and_returns_the_exit_code(root, monkeypatch, capsys):
    put_verdict(root, "2026-11-06", "SPY", trig=TOUCH)
    monkeypatch.setattr(wr, "fetch_quotes", quotes_of(SPY=quote(500.0, low=499.0, high=501.0)))
    assert wr.main(["--root", str(root), "--now", OPEN]) == 0
    assert "HIT armed_hit SPY" in capsys.readouterr().out
