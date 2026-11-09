"""Lane hD (R3FIX-D7): scout rows carry America/Chicago offsets, never New York. Offline: tools and sources faked."""
import datetime as dt
import importlib.util
import sqlite3
import sys

import pytest

from _woden_scripts import SCRIPTS, need

NY_ASOF = "2026-11-09T05:57:26-05:00"    # woden-data prints New York offsets (EST in November)
CT_ASOF = "2026-11-09T04:57:26-06:00"    # the same instant in CST
NY_FILED = "2026-11-06T13:11:41-05:00"
CT_FILED = "2026-11-06T12:11:41-06:00"


@pytest.fixture(params=["zoneinfo", "ct_zone"])
def sd(request, monkeypatch):
    spec = importlib.util.spec_from_file_location("scout_data_hD", need("scout_data.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    if request.param == "ct_zone":   # the PATH python has no tzdata: the fallback tzinfo must give the same answer
        monkeypatch.syspath_prepend(str(SCRIPTS))
        import ct_zone
        monkeypatch.setattr(m, "CT", ct_zone.CT)
    return m


def ctx(m, angle):
    return m.Ctx(angle, {"angles": {angle: {}}}, "2026-11-09", "0407", m.Shared(), dt.datetime(2026, 11, 9, 5, 0, tzinfo=m.CT))


def test_core_row_asof_is_ct_same_instant(sd, monkeypatch):
    monkeypatch.setattr(sd, "core_symbols", lambda c: {"AMD": "plan"})
    monkeypatch.setattr(sd, "quotes", lambda c, names: {"AMD": {"price": 100, "fiftyDayAverage": 99, "changePct": 1.0, "asOf": NY_ASOF}})
    monkeypatch.setattr(sd, "ew_window", lambda c: None)
    c = ctx(sd, "core")
    c.th = {"move_pct": 3, "volume_ratio": 2, "near_support_pct": 3, "skip_cash_like": False}
    sd.a_core(c)
    row = c.candidates[0]
    assert row["asOf"] == CT_ASOF and row["asOf"].endswith("-06:00")
    assert dt.datetime.fromisoformat(row["asOf"]) == dt.datetime.fromisoformat(NY_ASOF)


def test_insiders_row_stamps_are_ct_same_instant(sd, monkeypatch, tmp_path):
    db = tmp_path / "w.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE insider_filings(symbol, issuer, insider, title, txn_date, code, shares, price, value, filed_at, url, source, as_of)")
    con.execute("INSERT INTO insider_filings VALUES('ACME','Acme','Jo Doe','CEO','2026-11-05','P',1000,50,50000,?, 'u','sec_form4',?)", (NY_FILED, NY_ASOF))
    con.commit()
    con.close()
    monkeypatch.setattr(sd, "WS", str(tmp_path))
    (tmp_path / "data").mkdir()
    db.replace(tmp_path / "data" / "woden.db")
    monkeypatch.setattr(sd, "universe_set", lambda c: {"ACME"})
    monkeypatch.setattr(sd, "optionable", lambda c, sym, uni: True)
    monkeypatch.setattr(sd, "age_hours", lambda last, now: 1.0)
    c = ctx(sd, "insiders")
    c.th = {"code": "P", "days": 14, "use_db_first": True, "db_max_age_hours": 48, "cluster_min_insiders": 1, "min_total_value_usd": 1, "min_row_value_usd": 1}
    sd.a_insiders(c)
    row = c.candidates[0]
    assert row["asOf"] == CT_ASOF and row["values"]["last_filed"] == CT_FILED
    assert "-05:00" not in str(row) and "-04:00" not in str(row)


def test_october_stamp_uses_cdt_offset_not_ny(sd):
    c = ctx(sd, "core")
    c.add("X", {"last_filed": "2026-10-30T19:32:45-04:00", "nested": [{"t": "2026-10-30T19:32:45-04:00"}], "date": "2026-10-30", "n": 3},
          "s", "2026-10-30T19:32:45-04:00")
    row = c.candidates[0]
    assert row["asOf"] == "2026-10-30T18:32:45-05:00" and row["values"]["last_filed"] == row["asOf"]
    assert row["values"]["nested"][0]["t"] == row["asOf"]
    assert row["values"]["date"] == "2026-10-30" and row["values"]["n"] == 3   # plain dates and numbers stay as they were
