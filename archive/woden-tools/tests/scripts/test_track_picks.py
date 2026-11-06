"""track_picks.py (T4): time budget, skip-and-resume, real-failure exit. Offline: Yahoo and E*TRADE calls are faked."""
import datetime as dt
import importlib.util
import sqlite3
import sys

import pytest

from _woden_scripts import SCRIPTS, need

CT = dt.timezone(dt.timedelta(hours=-6))
OSI = "ABC---261218C00100000"
YKEY = OSI.replace("-", "")
DAYS = ["2026-10-28", "2026-10-29", "2026-10-30", "2026-11-02", "2026-11-03", "2026-11-04", "2026-11-05", "2026-11-06"]


def bars(base):
    return [(d, base, base + 2, base - 2, base + i, 1000) for i, d in enumerate(DAYS)]


@pytest.fixture
def tp(tmp_path, monkeypatch):
    """Load a fresh copy of track_picks.py against a temp DB, with a fixed clock and fake network."""
    path = need("track_picks.py")
    db = tmp_path / "t.db"

    def load(*extra):
        monkeypatch.setattr(sys, "argv", ["track_picks.py", "--quiet", "--db", str(db), *extra])
        monkeypatch.syspath_prepend(str(SCRIPTS))
        spec = importlib.util.spec_from_file_location("track_picks_under_test", path)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        m.ws.now_ct = lambda: dt.datetime(2026, 11, 6, 16, 30, tzinfo=CT)
        m.ws.last_completed_session = lambda t=None: dt.date(2026, 11, 6)
        m.calls = []
        m.opt_bars = bars(2.0)

        def fake(sym, rng):
            m.calls.append(sym)
            return m.opt_bars if sym == YKEY else bars(100.0)
        m.fetch_bars = fake
        m.quote_option = lambda osi: (None, None, None, None)
        return m

    con = sqlite3.connect(db)
    load()  # creates the schema through woden_store.connect
    import woden_store as ws
    ws.connect(str(db)).close()
    con.execute("INSERT INTO picks(scan_id,scan_time,symbol,side,setup,kind,osi,expiry,strike,opt_mid,delta,stock_px,source,"
                "as_of,fetched_at) VALUES('s1','2026-10-27T10:00:00-05:00','ABC','CALL','t','x',?,'2026-12-18',100,2.0,0.5,100,"
                "'t','2026-10-27','2026-10-27')", (OSI,))
    con.commit()
    con.close()
    return load, db


def outcomes(db):
    c = sqlite3.connect(db)
    try:
        return c.execute("SELECT horizon, opt_value_method FROM pick_outcomes ORDER BY horizon").fetchall()
    finally:
        c.close()


def test_first_run_marks_real_option_closes_then_second_run_skips_them(tp, capsys):
    load, db = tp
    m = load()
    m.main()
    assert outcomes(db) == [(1, "yahoo option close"), (3, "yahoo option close"), (5, "yahoo option close")]
    assert "TRACK PICKS OK" in capsys.readouterr().out
    m2 = load()
    m2.main()
    assert YKEY not in m2.calls  # final outcomes are never refetched
    assert "ABC" in m2.calls  # +10d/+20d are still pending: bars are fetched for the marks
    assert outcomes(db) == [(1, "yahoo option close"), (3, "yahoo option close"), (5, "yahoo option close")]


def test_budget_zero_defers_everything_and_writes_nothing(tp, capsys):
    load, db = tp
    m = load("--budget", "0")
    m.main()  # exit 0: resumable
    out = capsys.readouterr().out
    assert "TRACK PICKS PARTIAL" in out and "deferred to next run: 1 symbols" in out
    assert outcomes(db) == [] and m.calls == []


def test_option_fetch_failure_is_deferred_not_faked(tp):
    load, db = tp
    m = load()
    real = m.fetch_bars
    m.fetch_bars = lambda s, r: None if s == YKEY else real(s, r)
    m.main()
    assert outcomes(db) == []  # no estimate written over a missing real value
    m2 = load()  # next run, Yahoo is back
    m2.main()
    assert [x[1] for x in outcomes(db)] == ["yahoo option close"] * 3


def test_contract_without_bars_gets_estimate_and_old_estimates_become_final(tp):
    load, db = tp
    m = load()
    m.opt_bars = []  # Yahoo 404 for the contract
    m.main()
    assert [x[1] for x in outcomes(db)] == ["estimate:delta"] * 3
    m2 = load()
    m2.main()
    assert YKEY in m2.calls  # recent estimate (< 5 sessions old) is retried; Yahoo may add the bar later
    assert m2.is_final(("estimate:delta",), None, 1, dt.date(2026, 10, 1), dt.date(2026, 11, 6)) is True
    assert m2.is_final(("estimate:delta",), None, 5, dt.date(2026, 11, 5), dt.date(2026, 11, 6)) is False


def test_most_bars_failing_is_a_real_failure(tp, capsys):
    load, db = tp
    m = load()
    m.fetch_bars = lambda s, r: None
    with pytest.raises(SystemExit) as e:
        m.main()
    assert e.value.code == 1
    assert "TRACK PICKS FAILED" in capsys.readouterr().out


def test_horizon_due_today_uses_etrade_quote(tp):
    load, db = tp
    c = sqlite3.connect(db)
    c.execute("UPDATE picks SET scan_time='2026-10-30T10:00:00-05:00'")  # +5d = 2026-11-06 = today (run after the close)
    c.commit(); c.close()
    m = load()
    m.quote_option = lambda osi: (2.5, 2.4, 2.6, "2026-11-06T16:30:00-06:00")
    m.main()
    meth = dict(outcomes(db))
    assert meth[5].startswith("etrade quote") and meth[3] == "yahoo option close"
