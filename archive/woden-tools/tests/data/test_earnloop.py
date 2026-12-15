"""Earnings loop: `earnings-week`, `earnings-snap`, the timing rule, the implied move maths, the store.

Offline: the Earnings Whispers page is a fixture (the real calweek of 2026-11-30, trimmed). No network, no E*TRADE.
"""

import sqlite3
from datetime import date

import pytest

from woden_data import bardata
from woden_data.core import CacheInfo
from woden_data.earnloop import fields, snap, store, timing, weeklist
from woden_data.errors import DataError
from woden_data.sources import earningswhispers as ew

from ._sources_helpers import R, text
from .conftest import START

EW_URL = r"earningswhispers\.com/calweek/\d{8}"


@pytest.fixture
def ew_web(web, tmp_path, monkeypatch):
    web.add(EW_URL, R(200, text("ew_calweek.html"), "text/html"))
    monkeypatch.setenv(store.ENV_DB, str(tmp_path / "earnings.sqlite"))
    return web


def bars(n=260, end="2026-12-01"):
    """Weekday bars up to `end`, the close rises 0.5 a day."""
    out, day = [], date.fromisoformat(end)
    while len(out) < n:
        if day.weekday() < 5:
            c = 100.0 + 0.5 * (n - 1 - len(out))
            out.append({"date": day.isoformat(), "open": c, "high": c + 1, "low": c - 1, "close": c, "volume": 1000.0})
        day = date.fromordinal(day.toordinal() - 1)
    return out[::-1]


def loaded(rows):
    return bardata.Loaded("TST", "test", rows, {}, 0, CacheInfo(True, START), False)


# ---- the Earnings Whispers page ------------------------------------------------------------------


def test_calweek_parser_reads_ranking_and_session_cells():
    parsed = ew.parse(text("ew_calweek.html"))
    assert [r["symbol"] for r in parsed["ranked"]][:2] == ["MRVL", "OKTA"] and len(parsed["ranked"]) == 10
    assert parsed["ranked"][0]["company"] == "Marvell Technology" and parsed["weekBegin"] == "December 1, 2026"
    cells = {c["symbol"]: c for c in parsed["cells"]}
    assert (cells["MRVL"]["date"], cells["MRVL"]["time"]) == ("2026-12-01", "AMC")
    assert (cells["DG"]["date"], cells["DG"]["time"]) == ("2026-12-03", "BMO")
    assert cells["MRVL"]["sessionRank"] == 1


def test_calweek_parser_rejects_a_page_without_names():
    with pytest.raises(DataError):
        ew.parse("<html>This page needs cookies to load</html>")


def test_week_merge_fills_a_ranked_name_without_a_cell_from_nasdaq():
    parsed = {"weekBegin": None, "cells": [], "ranked": [{"rank": 1, "symbol": "ZZZ", "company": "Z Corp"}]}
    rows = weeklist.merge(parsed, {"ZZZ": {"date": "2026-12-02", "time": "BMO"}})
    assert (rows[0]["date"], rows[0]["time"], rows[0]["source"]) == ("2026-12-02", "BMO", "nasdaq_earnings")
    assert weeklist.merge(parsed, None)[0]["time"] == "unknown"


def test_earnings_week_command_lists_names_and_stores_the_week(ew_web, run, tmp_path):
    code, out, _ = run("earnings-week", "--week", "20261130")
    assert code == 0 and out["data"]["count"] == 52 and out["data"]["ranked"] == 10
    first = out["data"]["rows"][0]
    assert (first["symbol"], first["rank"], first["time"]) == ("MRVL", 1, "AMC")
    con = sqlite3.connect(tmp_path / "earnings.sqlite")
    assert con.execute("SELECT report_time FROM earnings_week WHERE week='20261130' AND symbol='DG'").fetchone() == ("BMO",)
    assert run("earnings-week", "--week", "20261201")[0] == 2  # not a Monday


# ---- the timing rule -----------------------------------------------------------------------------


def test_timing_bmo_reacts_on_the_report_day_and_amc_the_next_trading_day():
    wed = date(2026, 12, 2)
    assert timing.before_day(wed) == date(2026, 12, 1)
    assert timing.reaction_day(wed, "BMO") == wed
    assert timing.reaction_day(wed, "AMC") == date(2026, 12, 3)
    assert timing.reaction_day(wed, "unknown") is None


def test_timing_weekend_and_holiday():
    mon, fri = date(2026, 11, 30), date(2026, 11, 27)
    assert timing.before_day(mon) == fri  # the Monday report is snapped on Friday
    assert timing.reaction_day(date(2026, 12, 4), "AMC") == date(2026, 12, 7)  # Friday AMC reacts on Monday
    assert timing.reaction_day(date(2026, 11, 28), "BMO") == mon  # a Saturday date gives the next trading day
    assert timing.before_day(date(2026, 11, 27)) == date(2026, 11, 25)  # Thanksgiving is closed


def test_phases_due_picks_the_snapshot_day_only():
    thu_bmo = date(2026, 12, 3)
    assert timing.phases_due(thu_bmo, "BMO", date(2026, 12, 2)) == ["before"]
    assert timing.phases_due(thu_bmo, "BMO", thu_bmo) == ["after"]
    assert timing.phases_due(thu_bmo, "AMC", thu_bmo) == []
    assert timing.phases_due(thu_bmo, "AMC", date(2026, 12, 4)) == ["after"]


# ---- field maths ---------------------------------------------------------------------------------


def _leg(kind, strike, bid, ask, iv=0.9, volume=10, oi=100):
    return {"strike": strike, "type": kind, "bid": bid, "ask": ask, "mid": (bid + ask) / 2, "ivPct": iv * 100, "volume": volume, "openInterest": oi}


def test_straddle_uses_the_strike_nearest_the_price_and_needs_two_sided_quotes():
    rows = [_leg("CALL", 100, 4.0, 4.4), _leg("PUT", 100, 3.6, 4.0), _leg("CALL", 105, 2.0, 2.2), _leg("PUT", 105, 6.0, 6.4)]
    assert fields.straddle(rows, 101.0) == {"strike": 100, "mid": 8.0, "movePct": 7.92}
    rows[1]["bid"] = 0
    assert fields.straddle(rows, 101.0) is None


def test_option_fields_sum_one_expiry_and_name_missing_quotes():
    def pair(strike, c, p):
        return {"Call": {"strikePrice": strike, "bid": c[0], "ask": c[1], "volume": 30, "openInterest": 300, "OptionGreeks": {"iv": 1.2}},
                "Put": {"strikePrice": strike, "bid": p[0], "ask": p[1], "volume": 10, "openInterest": 150, "OptionGreeks": {"iv": 1.0}}}

    chain = {"date": "2026-12-04", "nearPrice": 50.0, "pairs": [pair(50, (2.4, 2.6), (2.0, 2.2)), pair(55, (0.5, 0.7), (5.0, 5.4))]}
    out, notes = fields.option_fields(chain, 50.0, date(2026, 12, 2))
    assert out["straddle_mid"] == 4.6 and out["implied_move_pct"] == 9.2 and out["atm_iv_pct"] == 110.0
    assert (out["call_volume"], out["put_volume"], out["call_oi"], out["put_oi"]) == (60, 20, 600, 300)
    assert out["pc_vol_ratio"] == 0.33 and out["pc_oi_ratio"] == 0.5 and notes == []
    chain["pairs"][0]["Put"]["bid"] = 0
    assert "implied move" in fields.option_fields(chain, 50.0, date(2026, 12, 2))[1][0]


def test_moves_one_day_five_day_and_the_missing_sessions_note():
    rows = [{"date": d, "close": c} for d, c in zip(
        ["2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04", "2026-12-07", "2026-12-08"], [100, 100, 110, 111, 112, 120])]
    out, notes = fields.moves(rows, "2026-12-01", "2026-12-03")
    assert out["move_1d_pct"] == 10.0 and out["move_5d_pct"] is None and "5-day move" in notes[0]
    out, notes = fields.moves(rows + [{"date": "2026-12-09", "close": 121}], "2026-12-01", "2026-12-03")
    assert out["move_5d_pct"] == 21.0 and out["move_5d_date"] == "2026-12-09" and notes == []


def test_guide_heuristic_is_up_down_or_unknown():
    assert fields.guide_from_text("The company raises its full-year outlook.") == "up"
    assert fields.guide_from_text("Management lowered guidance for the fourth quarter.") == "down"
    assert fields.guide_from_text("It raised revenue guidance but cut margin guidance.") == "unknown"
    assert fields.guide_from_text("Results were strong.") == "unknown"


# ---- the store -----------------------------------------------------------------------------------


def test_upsert_replaces_the_row_and_keeps_first_written_at(tmp_path):
    con = store.connect(tmp_path / "e.sqlite")
    store.upsert_snap(con, "ABC", "2026-12-02", "before", "live", {"close": 10.0, "rsi14": 55.0}, {"notes": {}}, "2026-12-01T17:00:00-05:00")
    store.upsert_snap(con, "ABC", "2026-12-02", "before", "live", {"close": 11.0}, {"notes": {"x": "not checked: y"}}, "2026-12-01T18:00:00-05:00")
    row = store.get_snap(con, "ABC", "2026-12-02", "before")
    assert (row["close"], row["rsi14"], row["first_written_at"], row["written_at"]) == (11.0, None, "2026-12-01T17:00:00-05:00", "2026-12-01T18:00:00-05:00")
    assert row["extra"]["notes"]["x"] == "not checked: y"
    assert con.execute("SELECT COUNT(*) FROM earnings_snap").fetchone()[0] == 1
    assert con.execute("SELECT version FROM schema_version").fetchone()[0] == store.VERSION


# ---- the snapshot rows ---------------------------------------------------------------------------


def _patch_sources(monkeypatch, report="2026-11-18", time="AMC"):
    cal = {"symbol": "TST", "date": report, "time": time, "epsEstimate": 1.5, "numEstimates": 9, "marketCap": 5e9}
    monkeypatch.setattr(snap, "calendar_row", lambda ctx, sym, day: cal)
    monkeypatch.setattr(snap, "surprise_rows", lambda ctx, sym: [{"dateReported": report, "epsActual": 1.8, "epsConsensus": 1.5, "surprisePct": 20.0, "fiscalQtrEnd": "Sep/2026"}])
    monkeypatch.setattr(snap.bardata, "load", lambda ctx, sym: loaded(bars()))


def test_replay_before_row_has_bar_fields_and_replay_notes(monkeypatch):
    _patch_sources(monkeypatch)
    con = store.connect(":memory:")
    row = snap.snap_symbol(None, con, "TST", "before", date(2026, 11, 18), date(2026, 11, 17), date(2026, 12, 1), use_etrade=False)
    v = row["values"]
    assert row["mode"] == "replay" and v["close_date"] == "2026-11-17" and v["report_time"] == "AMC"
    assert v["sma200"] and v["rsi14"] == 100.0 and v["eps_consensus"] == 1.5
    assert v.get("implied_move_pct") is None and "replay" in row["notes"]["options"] and "replay" in row["notes"]["stocktwits"]


def test_replay_after_row_has_moves_and_a_sec_failure_never_drops_the_row(monkeypatch):
    _patch_sources(monkeypatch)

    def no_filing(ctx, sym, day):
        raise DataError("no 8-K item 2.02 filed")

    monkeypatch.setattr(snap, "filing_group", no_filing)
    con = store.connect(":memory:")
    row = snap.snap_symbol(None, con, "TST", "after", date(2026, 11, 18), date(2026, 11, 19), date(2026, 12, 1), use_etrade=False)
    v = row["values"]
    assert v["after_close_date"] == "2026-11-19" and v["before_close_date"] == "2026-11-17"  # AMC: reaction is the next day
    assert v["move_1d_pct"] == round((v["after_close"] / v["before_close"] - 1) * 100, 2) and v["move_5d_pct"] is not None
    assert v["eps_actual"] == 1.8 and v["eps_surprise_pct"] == 20.0 and v["move_vs_atr"] is not None
    assert row["notes"]["filing"].startswith("not checked: filing:") and "actual vs implied" in row["notes"]["implied"]


def test_snap_command_dry_run_due_writes_nothing_and_picks_the_day(ew_web, run, tmp_path):
    code, out, _ = run("earnings-snap", "--due", "--dry-run", "--as-of", "2026-12-02")
    assert code == 0 and out["data"]["written"] == 0
    picks = {(w["symbol"], w["phase"]) for w in out["data"]["wouldSnap"]}
    assert ("MRVL", "after") in picks and ("DG", "before") in picks and ("SNOW", "before") not in picks
    assert not (tmp_path / "earnings.sqlite").exists()
    assert run("earnings-snap", "MRVL")[0] == 2  # no --phase
