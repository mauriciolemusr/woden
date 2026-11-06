"""value_screen.py (lane scr, T16/S2): period rules, FCF, net debt, filters, predecessor merge, --force-fallback. Offline."""
import datetime as dt
import importlib.util
import json
import os
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest

from _woden_scripts import need


@pytest.fixture(scope="module")
def vs():
    spec = importlib.util.spec_from_file_location("value_screen_under_test", need("value_screen.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    if m.sec is None:
        pytest.skip("woden_data not importable")
    return m


def E(end, val, start=None):
    return [end, val, start or str(int(end[:4]) - 1) + end[4:], "0001-26-000001"]


def tables(vs, flows=None, bal=None):
    f = {n: {} for n in vs.FLOW_CONCEPTS}
    b = {n: {} for n in vs.BAL_CONCEPTS}
    for (name, cik), entries in (flows or {}).items():
        f[name][cik] = entries
    for (name, cik), entries in (bal or {}).items():
        b[name][cik] = entries
    return f, b


OCF, CAPEX, REV = "NetCashProvidedByUsedInOperatingActivities", "PaymentsToAcquirePropertyPlantAndEquipment", "Revenues"
DEBT, CASH = "LongTermDebt", "CashAndCashEquivalentsAtCarryingValue"


def test_quarter_label_uses_nearest_quarter_end(vs):
    assert vs.quarter_label("2025-09-27") == "CY2025Q3I"   # Apple-style 52-week year end
    assert vs.quarter_label("2026-01-31") == "CY2025Q4I"                 # 31 days from Dec 31, 59 from Mar 31
    assert vs.quarter_label("2025-12-31") == "CY2025Q4I"


def test_row_fcf_growth_netdebt_on_one_period(vs):
    f, b = tables(vs,
                  {(OCF, 1): [E("2025-12-31", 500)], (CAPEX, 1): [E("2025-12-31", 120)],
                   (REV, 1): [E("2025-12-31", 1100), E("2024-12-31", 1000)]},
                  {(DEBT, 1): [E("2025-12-31", 300)], (CASH, 1): [E("2025-12-31", 80)]})
    r = vs.compute_row(1, f, b)
    assert r["fcf"] == 380 and r["revenueGrowthPct"] == 10.0 and r["netDebt"] == 220
    assert r["periodMismatch"] is False and r["basis"] == "FY"
    assert r["periodEnd"]["fcf"] == r["periodEnd"]["debt"] == r["periodEnd"]["cash"] == "2025-12-31"


def test_fcf_is_null_when_ocf_and_capex_cover_different_years(vs):
    f, b = tables(vs, {(OCF, 1): [E("2025-12-31", 500)], (CAPEX, 1): [E("2024-12-31", 100)]})
    r = vs.compute_row(1, f, b)
    assert r["fcf"] is None and r["periodMismatch"] is True and any("fcf null" in n for n in r["notes"])


def test_fcf_is_null_without_capex_never_guessed(vs):
    f, b = tables(vs, {(OCF, 1): [E("2025-12-31", 500)]})
    r = vs.compute_row(1, f, b)
    assert r["fcf"] is None and r["ocf"] == 500 and any("no capex" in n for n in r["notes"])


def test_cash_on_a_later_date_sets_period_mismatch(vs):
    f, b = tables(vs, {(OCF, 1): [E("2025-12-31", 500)], (CAPEX, 1): [E("2025-12-31", 100)]},
                  {(CASH, 1): [E("2026-09-30", 90)]})            # debt missing; cash only for a later quarter
    r = vs.compute_row(1, f, b)
    assert r["netDebt"] is None and r["periodMismatch"] is True and r["periodEnd"]["cash"] == "2026-09-30"


def test_filters_apply_only_when_passed(vs):
    row = {"fcfYieldPct": 6.0, "netDebtEbitda": 3.0, "sector": "XLE", "marketCap": 5e9}
    none = SimpleNamespace(min_fcf_yield=None, max_net_debt_ebitda=None, sector=None, min_mcap=None)
    assert vs.passes({"fcfYieldPct": None, "netDebtEbitda": None, "sector": None, "marketCap": None}, none)
    assert vs.passes(row, SimpleNamespace(**{**vars(none), "min_fcf_yield": 5.0}))
    assert not vs.passes(row, SimpleNamespace(**{**vars(none), "min_fcf_yield": 7.0}))
    assert not vs.passes(row, SimpleNamespace(**{**vars(none), "max_net_debt_ebitda": 2.0}))
    assert vs.passes(row, SimpleNamespace(**{**vars(none), "sector": "xle"}))
    assert not vs.passes({**row, "sector": None}, SimpleNamespace(**{**vars(none), "sector": "XLE"}))


def test_successor_cik_takes_predecessor_values(vs):
    succ, pred = next(iter(vs.sec.PREDECESSOR_CIKS.items()))
    f, b = tables(vs, {(OCF, pred): [E("2025-12-31", 900)], (CAPEX, pred): [E("2025-12-31", 400)]})
    vs.merge_predecessors(f, b)
    assert vs.compute_row(succ, f, b)["fcf"] == 500


def _frame(path, data, age_days=10):
    path.write_text(json.dumps({"fetchedAt": time.time() - age_days * 86400, "data": data}))


def test_force_fallback_uses_old_frames_without_network(vs, tmp_path):
    from woden_data.cache import Cache
    frames = tmp_path / "frames"
    frames.mkdir()
    _frame(frames / f"{OCF}__CY2025.json", {"111": ["2025-12-31", 500, "2025-01-01", "a"]})
    _frame(frames / f"{CAPEX}__CY2025.json", {"111": ["2025-12-31", 100, "2025-01-01", "a"]})
    _frame(frames / f"{REV}__CY2025.json", {"111": ["2025-12-31", 1100, "2025-01-01", "a"]})
    _frame(frames / f"{REV}__CY2024.json", {"111": ["2024-12-31", 1000, "2024-01-01", "a"]})
    _frame(frames / f"{DEBT}__CY2025Q4I.json", {"111": ["2025-12-31", 300, None, "a"]})
    _frame(frames / f"{CASH}__CY2025Q4I.json", {"111": ["2025-12-31", 80, None, "a"]})
    db = tmp_path / "data.sqlite"
    cache = Cache(db)
    cache.put_response("sec_tickers_map", "sec_companyfacts", json.dumps({"AAA": 111}),
                       dt.datetime(2026, 10, 1, tzinfo=dt.timezone.utc))
    cache.close()
    env = {**os.environ, "WODEN_DATA_DB": str(db), "WODEN_SCR_REEXEC": "1",
           "HTTPS_PROXY": "http://127.0.0.1:9", "HTTP_PROXY": "http://127.0.0.1:9"}   # a network call would fail loud
    out = subprocess.run(
        [sys.executable, str(need("value_screen.py")), "--force-fallback", "--no-price", "--no-write", "--json",
         "--year", "2025", "--frames-dir", str(frames), "--sector-map", str(tmp_path / "none.json")],
        capture_output=True, text=True, env=env, timeout=60)
    assert out.returncode == 0, out.stderr[-400:]
    res = json.loads(out.stdout)
    assert res["stale"] is True and res["source"] == "S2" and res["ok"] is True
    assert res["age_sec"] >= 9 * 86400            # the oldest frame file is 10 days old
    (row,) = res["rows"]
    assert row["sym"] == "AAA" and row["fcf"] == 400 and row["netDebt"] == 220 and row["revenueGrowthPct"] == 10.0
    assert row["stale"] is True and row["source"] == "S2" and row["fcfYieldPct"] is None
    assert any("force-fallback" in w for w in res["warnings"])
