"""T11 trades fix (share columns, writer, AMZN/MSTR closed) and T14 labels (SPDR sector map, confirmed earnings dates). Offline."""
import datetime as dt
import importlib.util
import json
import sqlite3
import sys

import pytest

from _woden_scripts import SCRIPTS, need


@pytest.fixture
def mods(monkeypatch):
    for n in ("woden_store.py", "perf_memory.py", "topdown_common.py"):
        need(n)
    monkeypatch.syspath_prepend(str(SCRIPTS))
    import woden_store as ws
    import topdown_common as tdc
    spec = importlib.util.spec_from_file_location("perf_memory_under_test", SCRIPTS / "perf_memory.py")
    pm = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pm)
    return ws, pm, tdc


def test_trade_calc_option_vs_stock(mods):
    ws, _, _ = mods
    assert ws.trade_calc(1.94, 3.71, 1) == {"pnl": 177.0, "pnl_pct": 91.2, "qty_shares": None, "cost_basis": None}
    assert ws.trade_calc(100.0, 110.0, 5, eq=True) == {"pnl": 50.0, "pnl_pct": 10.0, "qty_shares": 5.0, "cost_basis": 500.0}


def test_old_trades_table_gets_the_share_columns(mods, tmp_path):
    ws, _, _ = mods
    db = tmp_path / "old.db"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE trades(id INTEGER PRIMARY KEY, sym TEXT NOT NULL, side TEXT, contract TEXT NOT NULL, qty INTEGER DEFAULT 1,"
              "entry_date TEXT NOT NULL, entry_px REAL, exit_date TEXT, exit_px REAL, pnl REAL, pnl_pct REAL, status TEXT, play_type TEXT,"
              "setup TEXT, hold_through INTEGER, regime_label TEXT, ext_atr REAL, ivrv REAL, owner TEXT, research_file TEXT, notes TEXT,"
              "source TEXT NOT NULL, fetched_at TEXT NOT NULL, UNIQUE(sym, contract, entry_date))")
    c.commit()
    c.close()
    con = ws.connect(str(db))
    assert {"qty_shares", "cost_basis"} <= {r[1] for r in con.execute("PRAGMA table_info(trades)")}


def test_log_trade_eq_fills_share_columns_and_option_leaves_them_null(mods, tmp_path, monkeypatch):
    ws, pm, _ = mods
    db = str(tmp_path / "t.db")
    real = ws.connect
    monkeypatch.setattr(pm.ws, "connect", lambda path=db: real(db))
    monkeypatch.setattr(sys, "argv", ["perf_memory.py", "log-trade", "XOM", "LONG", "EQ", "2026-11-06", "165.0", "--eq", "--qty", "10",
                                      "--exit-date", "2026-11-09", "--exit-px", "170.0"])
    pm.main()
    monkeypatch.setattr(sys, "argv", ["perf_memory.py", "log-trade", "CVX", "CALL", "CVX 2026-12-18 220C", "2026-11-06", "2.0"])
    pm.main()
    c = sqlite3.connect(db)
    xom = c.execute("SELECT qty, qty_shares, cost_basis, pnl, pnl_pct, status FROM trades WHERE sym='XOM'").fetchone()
    cvx = c.execute("SELECT qty_shares, cost_basis, status FROM trades WHERE sym='CVX'").fetchone()
    assert xom == (10, 10.0, 1650.0, 50.0, 3.0, "closed")
    assert cvx == (None, None, "open")


def test_backfill_closes_amzn_mstr_and_total_matches_the_fills(mods, tmp_path):
    ws, pm, _ = mods
    con = ws.connect(str(tmp_path / "b.db"))
    pm.backfill_trades(con)
    rows = {r["sym"]: r for r in con.execute("SELECT * FROM trades")}
    assert rows["AMZN"]["status"] == "closed" and rows["AMZN"]["exit_px"] == 1.12 and rows["AMZN"]["pnl"] == -758.0
    assert rows["MSTR"]["status"] == "closed" and rows["MSTR"]["exit_px"] == 0.06 and rows["MSTR"]["pnl"] == -344.0
    assert sum(r["pnl"] for r in rows.values()) == -675.0     # gross; net of $8.27 fees = -683.27 (E*TRADE cash)


def test_spdr_map_overrides_nasdaq_sector_but_keeps_chip_and_crypto_themes(mods, tmp_path):
    _, _, tdc = mods
    spdr = {"COST": "XLP", "ADP": "XLI", "AMD": "XLK", "GE": "XLI"}
    nas = {"etf": "XLY", "theme": None, "unit": "XLY"}
    assert tdc.apply_spdr("COST", nas, spdr)["etf"] == "XLP" and tdc.apply_spdr("COST", nas, spdr)["unit"] == "XLP"
    assert tdc.apply_spdr("ADP", {"etf": "XLK", "theme": "IGV", "unit": "IGV"}, spdr)["unit"] == "XLI"   # IGV only inside XLK / XLC
    assert tdc.apply_spdr("AMD", {"etf": "SMH", "theme": "SMH", "unit": "SMH"}, spdr) == {
        "etf": "XLK", "theme": "SMH", "unit": "SMH", "sectorSource": "spdr"}
    out = tdc.apply_spdr("ZZZZ", nas, spdr)                                                                 # not in the S&P 500
    assert out["etf"] == "XLY" and out["sectorSource"] == "nasdaq"
    assert tdc.load_spdr_map(str(tmp_path / "missing.json"))["symbols"] == {}
    p = tmp_path / "m.json"
    p.write_text(json.dumps({"asOf": "2026-11-05", "symbols": {"cost": "XLP", "bad": "QQQ"}}), encoding="utf-8")
    assert tdc.load_spdr_map(str(p))["symbols"] == {"COST": "XLP"}


def test_confirmed_earnings_date_beats_an_unconfirmed_ew_estimate(mods, tmp_path):
    ws, _, _ = mods
    con = ws.connect(str(tmp_path / "e.db"))
    now = "2026-11-06T09:00:00-06:00"

    def row(sym, date, src, conf):
        con.execute("INSERT INTO earnings_calendar(symbol,date,source,time,confirmed,as_of,fetched_at) VALUES(?,?,?,?,?,?,?)",
                    (sym, date, src, "AMC", conf, now, now))
    row("EMBJ", "2026-11-16", "earningswhispers", 0)   # EW projection
    row("EMBJ", "2026-11-10", "yahoo", 1)              # confirmed
    row("CEG", "2026-11-09", "earningswhispers", 1)    # both confirmed -> EW still wins
    row("CEG", "2026-11-10", "yahoo", 1)
    con.commit()
    m = ws.earnings_merged(con, dt.date(2026, 11, 6), dt.date(2026, 12, 20))
    assert m["EMBJ"]["date"] == "2026-11-10" and m["EMBJ"]["source"] == "yahoo"
    assert m["CEG"]["date"] == "2026-11-09" and m["CEG"]["source"] == "earningswhispers"
