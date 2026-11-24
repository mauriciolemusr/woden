"""Lane v2-L8: the `evening-scan` command end to end on a temp bars store. Offline: calendar and option list are replaced."""

import json
import random
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from test_v2_l8_rules import day_list, walk
from woden_data import cli
from woden_data.cache import Cache
from woden_data.commands import evening_scan
from woden_data.deadline import Deadline
from woden_data.setups import earn
from woden_data.setups.market import SECTOR_FUNDS

N = 300


def rows_for(closes, vols=1_000_000):
    ds = day_list(len(closes))
    return [(ds[i], closes[i - 1] if i else c, c * 1.01, c * 0.99, c, c, vols) for i, c in enumerate(closes)]


@pytest.fixture
def world(tmp_path, monkeypatch):
    db = tmp_path / "data.sqlite"
    monkeypatch.setenv("WODEN_DATA_DB", str(db))
    conn = Cache(db).conn
    series: dict[str, tuple[list[float], str]] = {}
    for k in range(30):
        series[f"S{k:02d}"] = (walk(N, 50 + k, random.Random(k).uniform(-0.0002, 0.001), k), "EQUITY")
    down = lambda: [200 - 0.25 * k + (1.2 if k % 2 else 0) for k in range(N)]  # noqa: E731 - A1 shape
    series["DOWNWL"], series["DOWNWD"] = (down(), "EQUITY"), (down(), "EQUITY")
    series["SPY"] = (walk(N, 400, 0.0006, 999, 0.006), "ETF")
    for k, f in enumerate(SECTOR_FUNDS + ["USO"]):
        series[f] = ([100 + k - 0.1 * j for j in range(N)], "ETF")  # funds fall in a line: the A1 sector gate (below SMA50) holds
    for sym, (closes, kind) in series.items():
        conn.executemany("INSERT INTO bars VALUES (?, ?, ?, ?, ?, ?, ?, ?)", [(sym, *r) for r in rows_for(closes)])
        conn.execute(
            "INSERT INTO bars_meta VALUES (?, 'yahoo_chart', '2026-01-01T00:00:00+00:00', ?, 0)", (sym, json.dumps({"instrumentType": kind}))
        )
    target = day_list(N)[-1]
    ws = tmp_path / "ws"
    (ws / "state").mkdir(parents=True)
    (ws / "watchlist.txt").write_text("S01\nDOWNWL\nNOBARS\nSPY\n", encoding="utf-8")
    (ws / "state" / "portfolio_state.json").write_text(json.dumps({"stock": {"positions": [{"symbol": "S02"}]}}), encoding="utf-8")
    stocks = [s for s, (_, kind) in series.items() if kind == "EQUITY"]
    monkeypatch.setattr(evening_scan.optionable_cmd, "get", lambda ctx, **k: SimpleNamespace(symbols=stocks, warnings=[]))
    monkeypatch.setattr(evening_scan.loader, "target_session", lambda now: target)
    cal = {"S01": {"symbol": "S01", "name": "S01 Inc", "date": day_list(N + 2)[-1], "time": "BMO"}}
    monkeypatch.setattr(earn, "calendar", lambda ctx, start, count=10: (cal, [], 0))
    monkeypatch.setattr(earn, "recent_reports", lambda ctx, end, count=3: {})
    monkeypatch.setattr(earn, "past_moves", lambda ctx, s, sym: {"moves": [], "reports": 4, "avgPct": 5.0, "largestPct": 9.0})
    ctx = SimpleNamespace(
        now=lambda: datetime(2026, 2, 24, 23, 0, tzinfo=timezone.utc), deadline=Deadline(300), http=SimpleNamespace(requests_made=0),
        cache=None, no_cache=False,
    )
    args = cli.build_parser(cli.discover()[0]).parse_args(
        ["evening-scan", "--workspace", str(ws), "--no-refresh", "--no-etrade", "--setups-db", str(tmp_path / "setups.sqlite")]
    )
    return SimpleNamespace(ws=ws, args=args, ctx=ctx, target=target, tmp=tmp_path)


def test_scan_holds_the_watchlist_and_the_wider_market_with_side_cut_and_target(world):
    out = evening_scan.run(world.args, world.ctx).data
    names = {r["symbol"]: r for r in out["watchlist"]["names"]}
    assert set(names) == {"S01", "DOWNWL", "NOBARS", "SPY"} | {"S02"}  # watchlist + the held name
    assert names["NOBARS"]["status"] == "MISSING" and names["SPY"]["status"].startswith("gauge")
    wl, wide = out["watchlist"]["flags"], out["wider"]["flags"]
    assert {f["symbol"] for f in wl} >= {"DOWNWL"} and {f["symbol"] for f in wide} >= {"DOWNWD"}
    for f in wl + wide:
        assert f["side"] in ("put", "call", "shares") and isinstance(f["cut"], float)
        assert isinstance(f["target"], float) or f["targetRule"]  # a hold rule stands in for a price target
        assert f["asOf"] == world.target and f["score"] == sum(p["points"] for p in f["scoreParts"])
    assert [f["rank"] for f in wl + wide if f["group"] == "wider"] == sorted(f["rank"] for f in wide)
    assert out["universe"]["total"] >= 30 and out["scale"]["barRowsRead"] > 0 and set(out["rules"]) == set(
        ["A1", "A2", "A3", "A4", "A5", "A6", "A7", "A8", "G1", "G2", "G3", "S1", "S2", "S3"])


def test_scan_writes_hot_list_flags_and_the_earnings_block_with_missing_words(world):
    args = world.args
    out = evening_scan.run(args, world.ctx).data
    block = {r["symbol"]: r for r in out["earnings"]["block"]}
    assert block["S01"]["impliedMovePct"] == "MISSING" and block["S01"]["avgPastMovePct"] == 5.0  # no E*TRADE: said, not 0
    hot = json.loads((world.ws / "state" / "watch_hot.json").read_text(encoding="utf-8"))
    assert hot["v"] == 1 and "DOWNWD" in hot["symbols"] and len(hot["symbols"]) <= 20
    full = json.loads((world.ws / "state" / "evening_scan.json").read_text(encoding="utf-8"))
    assert full["flagCount"] == out["flagCount"] > 0
    assert out["history"]["A1"]["cases"] > 0 and "this setup, last 2 years" in out["history"]["A1"]["text"]


def test_dry_run_writes_nothing(world):
    world.args.no_write = True
    evening_scan.run(world.args, world.ctx)
    assert not (world.ws / "state" / "watch_hot.json").exists() and not (world.tmp / "setups.sqlite").exists()
