"""screen_s1.py (lane scr): support rule, pass/fail logic, sector gate, --force-fallback. Offline."""
import datetime as dt
import importlib.util
import json
import os
import pathlib
import subprocess
import sys

import pytest

from _woden_scripts import need

FIX = pathlib.Path(__file__).parent / "fixtures"


@pytest.fixture(scope="module")
def s1():
    spec = importlib.util.spec_from_file_location("screen_s1_under_test", need("screen_s1.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    if m.ind is None:
        pytest.skip("woden_data not importable")
    return m


def _dates(n):
    d0 = dt.date(2025, 1, 1)
    return [(d0 + dt.timedelta(days=i)).isoformat() for i in range(n)]


def _rows(closes, pad=1.0, lows=None):
    ds = _dates(len(closes))
    return [{"date": d, "open": c, "high": c + pad, "low": (lows[i] if lows else c - pad), "close": c,
             "adjClose": c, "volume": 1000} for i, (d, c) in enumerate(zip(ds, closes))]


def _leader(n=300):
    """Ramp 50 -> 100, then 20 flat-ish bars rising 100 -> 101: price sits on SMA20, far above SMA200."""
    ramp = [50 + 50 * i / (n - 21) for i in range(n - 20)]
    tail = [100 + i / 19 for i in range(20)]
    return ramp + tail


def test_support_needs_two_touches(s1):
    n = 300
    lows = [99.0] * n
    lows[245] = 80.0   # single touch: not a tested support
    lows[250] = 90.0
    lows[270] = 90.5   # second touch within 1%, 20 sessions later
    rows = _rows([100.0] * n, lows=lows)
    got = s1.support_levels([r["date"] for r in rows], [r["high"] for r in rows], lows, [r["close"] for r in rows])
    assert len(got) == 1                       # 90.0 and 90.5 merge; 80.0 has one touch
    assert 90.0 <= got[0]["price"] <= 90.5 and got[0]["touches"] == 2


def test_leader_on_sma20_passes_with_raw_fields(s1):
    rows = _rows(_leader())
    spy = _rows([100.0] * 300)
    row, why = s1.analyze(rows, spy)
    assert why == "ok" and row["nearZone"][0] == "SMA20" and row["above200"]
    assert row["rs20"] > 0 and row["rs60"] > 0 and abs(row["distSma20Atr"]) <= 0.5
    assert row["barsAsOf"] == rows[-1]["date"] and "score" not in row


def test_below_sma200_fails(s1):
    closes = _leader()
    closes[-1] = 60.0
    row, why = s1.analyze(_rows(closes), _rows([100.0] * 300))
    assert row is None and why == "fails_test"


def test_weak_rs60_fails(s1):
    spy = _rows([50 + 80 * i / 299 for i in range(300)])   # SPY rises faster than the name over 60d
    row, why = s1.analyze(_rows(_leader()), spy)
    assert row is None and why == "fails_test"


def test_short_history_and_date_gap_are_skipped(s1):
    assert s1.analyze(_rows([100.0] * 150), _rows([100.0] * 150))[1] == "few_bars"
    spy = _rows([100.0] * 300)
    assert s1.analyze(_rows(_leader())[:-1], spy)[1] == "out_of_sync"   # name bars end one session early


def test_sector_gate_keeps_leading_and_improving_only(s1):
    syms, labels, day, asof = s1.load_sectors(FIX / "scr_regime.json", FIX / "scr_spdr.json")
    assert "XASZ6" not in syms and syms["AAA"] == "XLV"
    eligible = {s for s, e in syms.items() if labels.get(e) in s1.GOOD_LABELS}
    assert eligible == {"AAA", "CCC"} and day == "2026-11-06"


def test_force_fallback_reads_cache_only_and_labels_stale(s1, tmp_path):
    from woden_data.cache import Cache
    db = tmp_path / "data.sqlite"
    cache = Cache(db)
    when = dt.datetime(2026, 11, 6, 22, 0, tzinfo=dt.timezone.utc)
    spy = _rows([100.0] * 300)
    for sym, closes in (("SPY", [100.0] * 300), ("AAA", _leader()), ("CCC", _leader())):
        cache.save_bars(sym, "yahoo_chart", _rows(closes), {}, 0, when)
    cache.close()
    env = {**os.environ, "WODEN_DATA_DB": str(db), "WODEN_SCR_REEXEC": "1", "HTTPS_PROXY": "http://127.0.0.1:9",
           "HTTP_PROXY": "http://127.0.0.1:9"}   # a network call would fail loud
    out = subprocess.run(
        [sys.executable, str(need("screen_s1.py")), "--force-fallback", "--json", "--no-write",
         "--regime", str(FIX / "scr_regime.json"), "--sector-map", str(FIX / "scr_spdr.json")],
        capture_output=True, text=True, env=env, timeout=60)
    assert out.returncode == 0, out.stderr[-400:]
    res = json.loads(out.stdout)
    assert res["stale"] is True and res["source"] == "S1" and res["ok"] is True and "age_sec" in res
    assert [r["sym"] for r in res["rows"]] == ["AAA", "CCC"]
    assert all(r["stale"] and r["source"] == "S1" for r in res["rows"])
    assert any("force-fallback" in w for w in res["warnings"])
    assert spy[-1]["date"] == res["barsAsOf"]
