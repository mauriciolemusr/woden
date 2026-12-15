"""screen_s4.py (lane fin): index gate, SPY window, pass/fail rules, sort by RS, --force-fallback. Offline."""
import datetime as dt
import importlib.util
import json
import sys
import types

import pytest

from _woden_scripts import SCRIPTS, need


@pytest.fixture(scope="module")
def s4():
    need("screen_s4.py")
    sys.path.insert(0, str(SCRIPTS))
    spec = importlib.util.spec_from_file_location("screen_s4_under_test", SCRIPTS / "screen_s4.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    if m.s1.ind is None:
        pytest.skip("woden_data not importable")
    return m


def _rows(closes, pad=1.0):
    d0 = dt.date(2025, 1, 1)
    return [{"date": (d0 + dt.timedelta(days=i)).isoformat(), "open": c, "high": c + pad, "low": c - pad,
             "close": c, "adjClose": c, "volume": 1000} for i, c in enumerate(closes)]


def _spy(n=300, high=120.0, now=108.0):
    """Ramp to `high` at bar n-11, then fall to `now`: SPY is below its SMA50 and draws down 10%."""
    up = [60 + (high - 60) * i / (n - 11) for i in range(n - 10)]
    down = [high - (high - now) * (i + 1) / 10 for i in range(10)]
    return _rows(up + down)


def _holder(n=300, dd=0.02):
    """Rises to 100 then falls only `dd` over the last 10 bars: above SMA200, small drawdown."""
    up = [50 + 50 * i / (n - 11) for i in range(n - 10)]
    return _rows(up + [100 * (1 - dd * (i + 1) / 10) for i in range(10)])


def test_window_gate_and_a_holder_passes(s4):
    spy = _spy()
    win = s4.spy_window(spy)
    assert win["start"] == spy[-11]["date"] and win["sessions"] == 10 and round(win["drawdownPct"], 1) == -10.0
    gate = s4.index_gate("SPY", spy)
    assert gate["below"] is True and gate["vsSma50Pct"] < 0
    row, why = s4.analyze(_holder(), spy, win)
    assert why == "ok" and row["rsWindowPct"] > 0 and abs(row["ownDrawdownPct"]) < abs(row["spyDrawdownPct"])
    assert row["vsSma200Pct"] > 0 and row["spyDrawdownPct"] == -10.0 and row["barsAsOf"] == spy[-1]["date"]


def test_each_rule_rejects(s4):
    spy = _spy()
    win = s4.spy_window(spy)
    below200 = _rows([100.0] * 250 + [90.0] * 50)
    assert s4.analyze(below200, spy, win)[1] == "below_sma200"
    assert s4.analyze(_holder(dd=0.15), spy, win)[1] == "rs_not_positive"   # falls more than SPY
    assert s4.analyze(_holder()[:150], spy, win)[1] == "few_bars"
    assert s4.analyze(_holder()[:-1], spy, win)[1] == "out_of_sync"
    # RS > 0 but own drawdown not smaller: a name that was already down before the window and rallies a little inside it
    late = _rows([50 + 50 * i / 289 for i in range(290)] + [150.0] * 4 + [100.0] * 5 + [117.0])
    assert s4.analyze(late, spy, win)[1] in ("drawdown_not_smaller", "rs_not_positive")


def _run(s4, tmp_path, monkeypatch, spy, names, **opts):
    (tmp_path / "regime.json").write_text(json.dumps({"day": "2026-11-06", "sectorMap": {"XLK": {"label": "LEADING"}}}))
    syms = {k: "XLK" for k in names}
    (tmp_path / "map.json").write_text(json.dumps({"asOf": "2026-11-06", "symbols": syms}))
    bars = {"SPY": spy, "QQQ": opts.get("qqq") or _spy(now=100.0), **names}

    class FakeCache:
        def load_bars(self, sym):
            return types.SimpleNamespace(fetched_at=dt.datetime.now(dt.timezone.utc), rows=bars.get(sym))

        def close(self):
            pass

    import woden_data.cache as cache_module
    monkeypatch.setattr(cache_module, "Cache", FakeCache)
    monkeypatch.setattr(s4.s1, "get_rows", lambda sym, ctx, cache, force: (bars.get(sym), True, "force-fallback"))
    monkeypatch.setattr(s4.s1, "read_names", lambda: {})
    monkeypatch.setattr(s4, "drivers", lambda: [])
    args = types.SimpleNamespace(regime=str(tmp_path / "regime.json"), sector_map=str(tmp_path / "map.json"),
                                 force_fallback=True, timeout=10.0, max=opts.get("max", 0))
    return s4.run_screen(args)


def test_screen_sorts_by_rs_labels_stale_and_prints_the_gate(s4, tmp_path, monkeypatch):
    res = _run(s4, tmp_path, monkeypatch, _spy(), {"AAA": _holder(dd=0.05), "BBB": _holder(dd=0.01), "CCC": _holder(dd=0.30)})
    assert res["source"] == "S4" and res["indexBroke"] is True and res["stale"] is True
    assert [r["sym"] for r in res["rows"]] == ["BBB", "AAA"]            # RS largest first; CCC fails
    assert res["counts"]["below_sma200"] == 1 and res["counts"]["passed"] == 2 and all(r["source"] == "S4" and r["stale"] for r in res["rows"])
    assert res["indexGate"]["SPY"]["below"] and "BELOW" in s4.render(res)
    assert len(_run(s4, tmp_path, monkeypatch, _spy(), {"AAA": _holder(), "BBB": _holder(dd=0.01)}, max=1)["rows"]) == 1


def test_gate_closed_gives_no_rows_and_says_so(s4, tmp_path, monkeypatch):
    calm = _rows([60 + 0.2 * i for i in range(300)])      # SPY and QQQ above their SMA50
    res = _run(s4, tmp_path, monkeypatch, calm, {"AAA": _holder()}, qqq=calm)
    assert res["indexBroke"] is False and res["rows"] == [] and any("gate closed" in w for w in res["warnings"])
    assert "index broke: NO" in s4.render(res)
