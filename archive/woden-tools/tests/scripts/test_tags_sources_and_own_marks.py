"""Lane tags: 'src:<ID>' tags on new picks (woden_store.tag_source, radar_scan.source_of) and the OWN +60 mark in
track_picks. Offline: radar_scan.py runs a whole scan on import, so only its source_of() is lifted out with ast."""
import ast
import datetime as dt
import importlib.util
import json
import sqlite3
import sys

import pytest

from _woden_scripts import SCRIPTS, need

CT = dt.timezone(dt.timedelta(hours=-6))


@pytest.fixture
def ws(monkeypatch):
    need("woden_store.py")
    monkeypatch.syspath_prepend(str(SCRIPTS))
    import woden_store
    return woden_store


@pytest.fixture
def source_of():
    src = need("radar_scan.py").read_text(encoding="utf-8")
    fn = next(n for n in ast.parse(src).body if isinstance(n, ast.FunctionDef) and n.name == "source_of")
    ns = {}
    exec(compile(ast.Module([fn], []), "radar_scan.source_of", "exec"), ns)
    return ns["source_of"]


# ---- woden_store helpers
def test_tag_source_appends_once_and_keeps_existing(ws):
    assert ws.tag_source(["sector-leader"], "S6") == ["sector-leader", "src:S6"]
    assert ws.tag_source(["src:S7", "x"], "S6") == ["src:S7", "x"]  # first writer wins
    assert ws.tag_source(None, "S9") == ["src:S9"]
    assert ws.tag_source(json.dumps(["a"]), "S8") == ["a", "src:S8"]
    assert ws.tag_source("not json", "radar") == ["src:radar"]


def test_tag_source_does_not_mutate_input(ws):
    t = ["a"]
    ws.tag_source(t, "S6")
    assert t == ["a"]


def test_is_own_pick(ws):
    own = [["list:OWN"], ["src:S1"], ["x", "src:HOLDING"], ["src:THEME"], json.dumps(["src:HIS_PICK"])]
    not_own = [["src:S6"], ["src:radar"], [], None, "[bad"]
    assert all(ws.is_own_pick(t) for t in own)
    assert not any(ws.is_own_pick(t) for t in not_own)


# ---- radar_scan mapping from its own fields
CASES = [
    ({"kind": "swing", "side": "CALL", "setup": "trend-pullback"}, "S6"),
    ({"kind": "sector", "side": "CALL", "setup": "sector-leader"}, "S6"),
    ({"kind": "catalyst-gap", "side": "CALL", "setup": "breakout (catalyst gap)"}, "S6"),
    ({"kind": "reversal", "side": "CALL", "setup": "reversal"}, "S6"),
    ({"kind": "swing", "side": "PUT", "setup": "breakdown"}, "S7"),
    ({"kind": "swing", "side": "PUT", "setup": "failed-rally"}, "S7"),
    ({"kind": "reversal", "side": "PUT", "setup": "blow-off"}, "S7"),
    ({"kind": "earnings", "side": "CALL", "setup": "earnings-lean"}, "S9"),
    ({"kind": "swing", "side": "CALL", "setup": "earnings-lean"}, "S9"),
    ({"kind": "mystery", "side": "CALL", "setup": "?"}, "radar"),
    ({}, "radar")]


def test_radar_source_mapping(source_of):
    bad = [(c, want, source_of(c)) for c, want in CASES if source_of(c) != want]
    assert not bad


# ---- track_picks: OWN +60 mark
def trading_days(a, b):
    d, out = a, []
    while d <= b:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += dt.timedelta(days=1)
    return out


DAYS = trading_days(dt.date(2026, 7, 6), dt.date(2026, 11, 6))  # no holiday filter: fake bars only need a calendar


@pytest.fixture
def tp(tmp_path, monkeypatch):
    path = need("track_picks.py")
    db = tmp_path / "t.db"

    def load(*extra):
        monkeypatch.setattr(sys, "argv", ["track_picks.py", "--quiet", "--db", str(db), *extra])
        monkeypatch.syspath_prepend(str(SCRIPTS))
        spec = importlib.util.spec_from_file_location("track_picks_tags_test", path)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        m.ws.now_ct = lambda: dt.datetime(2026, 11, 6, 16, 30, tzinfo=CT)
        m.ws.last_completed_session = lambda t=None: dt.date(2026, 11, 6)
        m.calls = []

        def fake(sym, rng):
            m.calls.append(sym)
            return [(d, 100, 102, 98, 100 + i * 0.1, 1000) for i, d in enumerate(DAYS)]
        m.fetch_bars = fake
        m.quote_option = lambda osi: (None, None, None, None)
        return m

    import woden_store as ws
    load()
    ws.connect(str(db)).close()
    con = sqlite3.connect(db)
    for sym, tags in (("OWNA", ["src:S1"]), ("OWNB", ["list:OWN"]), ("TRDA", ["src:S6"]), ("OLDA", [])):
        con.execute("INSERT INTO picks(scan_id,scan_time,symbol,side,setup,kind,tags,stock_px,source,as_of,fetched_at) "
                    "VALUES('s1','2026-07-08T10:00:00-05:00',?,'CALL','t','x',?,100,'t','2026-07-08','2026-07-08')",
                    (sym, json.dumps(tags)))
    con.commit(); con.close()
    return load, db


def horizons(db):
    c = sqlite3.connect(db)
    try:
        return {s: [h for (h,) in c.execute("SELECT o.horizon FROM pick_outcomes o JOIN picks p ON p.id=o.pick_id "
                                            "WHERE p.symbol=? ORDER BY 1", (s,))] for s in ("OWNA", "OWNB", "TRDA", "OLDA")}
    finally:
        c.close()


def test_own_picks_get_20_and_60_trade_and_legacy_do_not_get_60(tp):
    load, db = tp
    load().main()
    h = horizons(db)
    assert h["OWNA"] == h["OWNB"] == [1, 3, 5, 10, 20, 60]
    assert h["TRDA"] == h["OLDA"] == [1, 3, 5, 10, 20]


def test_own_60_mark_is_stock_return_with_same_columns_and_is_final(tp):
    load, db = tp
    load().main()
    c = sqlite3.connect(db)
    row = c.execute("SELECT o.target_date, o.stock_close, o.stock_ret_pct, o.opt_value_method FROM pick_outcomes o JOIN picks p "
                    "ON p.id=o.pick_id WHERE p.symbol='OWNA' AND o.horizon=60").fetchone()
    c.close()
    assert row[0] == "2026-10-01" and row[1] > 100 and row[2] > 0 and row[3] is None
    m2 = load()
    m2.main()
    assert m2.calls == []  # every horizon of every pick is final: nothing is refetched


def test_own_60_mark_waits_until_the_session_exists(tp):
    load, db = tp
    c = sqlite3.connect(db)
    c.execute("UPDATE picks SET scan_time='2026-09-15T10:00:00-05:00'")  # +60 sessions is after 2026-11-06
    c.commit(); c.close()
    load().main()
    h = horizons(db)
    assert 60 not in h["OWNA"] and 20 in h["OWNA"]
