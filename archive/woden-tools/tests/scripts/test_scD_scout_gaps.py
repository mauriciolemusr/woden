"""Lane scD: scouting map gaps 3 (angle ids as source tags), 12 (merge sector fallback), 5 (flag outcomes), 22 (universe freshness).

Offline. Scripts and schema live in the Woden profile (not in git); fixtures are built in tmp_path.
"""
import importlib.util
import json
import pathlib

import pytest

from _woden_scripts import need

FIX = pathlib.Path(__file__).parent / "fixtures"
NOW = "2026-11-06T12:41:00-06:00"
ANGLES = ("insiders", "unusual_options", "unusual_volume", "news", "chart", "value", "sector", "sentiment",
          "earnings", "core", "ipo", "smallcap", "squeeze", "puts", "macro")


def _load(name):
    spec = importlib.util.spec_from_file_location(name + "_scD", need(f"{name}.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ------------------------------------------------------------------ gap 3
def _ticker_with_source(tmp_path, src):
    vr = _load("validate_report")
    text = (FIX / "MSFT.md").read_text(encoding="utf-8")
    import re
    assert re.search(r'"source":\s*"[A-Z0-9_]+"', text), "fixture has a top-level source tag"
    text = re.sub(r'("source":\s*")[A-Z0-9_]+(")', rf"\g<1>{src}\g<2>", text, count=1)
    f = tmp_path / "MSFT.md"
    f.write_text(text, encoding="utf-8")
    return vr.validate_report("ticker", str(f), now=NOW)[0]


def test_ticker_with_angle_id_source_passes(tmp_path):
    assert _ticker_with_source(tmp_path, "insiders") == []


@pytest.mark.parametrize("angle", ANGLES)
def test_every_angle_id_is_a_source_tag(angle):
    schema = json.loads(need("../workspace/schemas/woden-reports.v1.json").read_text(encoding="utf-8"))
    assert angle in schema["$defs"]["source_tag"]["enum"]


def test_unknown_ticker_source_still_fails(tmp_path):
    errs = _ticker_with_source(tmp_path, "BOGUS_SRC")
    assert errs and any("source" in e for e in errs)


def test_scorekeeper_pick_source_reads_angle_ids():
    sk = _load("scorekeeper")
    assert sk.pick_source('["src:insiders"]') == "insiders"
    assert sk.pick_source('["src:INSIDERS"]') == "insiders"
    assert sk.pick_source('["src:S6"]') == "S6"
    assert sk.pick_source('["src:nonsense"]') == "legacy"
    assert set(ANGLES) <= set(sk.ALL_SOURCES)


# ------------------------------------------------------------------ gap 12
def _r(sector=None, **vals):
    v = dict(vals)
    if sector is not None:
        v["sector"] = sector
    return {"symbol": "X", "signal": "LONG", "values": v, "source": "t", "asOf": "2026-11-06", "why_interesting": "w"}


def _rows(spec):
    """spec: {symbol: sector or None} -> rows_by with all names in the unusual_volume angle (row order = rank)."""
    out = []
    for sym, sec in spec.items():
        r = _r(sec)
        r["symbol"] = sym
        out.append(r)
    return {"unusual_volume": out}


CFG = {"max_picks": 15, "min_angles_first": 2, "max_per_sector": 2}


def test_non_spdr_symbols_are_capped_by_row_sector():
    ms = _load("merge_scouts")
    res = ms.merge(_rows({"N1": "Healthcare", "N2": "Healthcare", "N3": "Healthcare", "N4": "Energy"}), CFG, {})
    assert {g["symbol"] for g in res["picked"]} == {"N1", "N2", "N4"}
    assert res["capped"] == ["N3"]
    assert res["groups"]["N1"]["sector"] == "XLV"  # Finviz label mapped to the SPDR ETF


def test_row_sector_shares_the_bucket_with_the_spdr_map():
    ms = _load("merge_scouts")
    res = ms.merge(_rows({"AAA": None, "BBB": None, "N1": "Technology"}), CFG, {"AAA": "XLK", "BBB": "XLK"})
    assert res["capped"] == ["N1"]


def test_spdr_map_wins_over_row_sector():
    ms = _load("merge_scouts")
    res = ms.merge(_rows({"AAA": "Energy"}), CFG, {"AAA": "XLK"})
    assert res["groups"]["AAA"]["sector"] == "XLK"


def test_no_sector_anywhere_is_unknown_and_uncapped():
    ms = _load("merge_scouts")
    res = ms.merge(_rows({"U1": None, "U2": None, "U3": None, "U4": "UNKNOWN"}), CFG, {})
    assert len(res["picked"]) == 4 and res["capped"] == []
    assert {g["sector"] for g in res["picked"]} == {"UNKNOWN"}


def test_unmapped_label_is_used_as_written():
    ms = _load("merge_scouts")
    res = ms.merge(_rows({"N1": "Crypto", "N2": "Crypto", "N3": "Crypto"}), CFG, {})
    assert res["capped"] == ["N3"] and res["groups"]["N1"]["sector"] == "Crypto"


# ------------------------------------------------------------------ gap 5
import datetime as _dt
import sqlite3


def _sessions(start, n):
    d, out = _dt.date.fromisoformat(start), []
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += _dt.timedelta(days=1)
    return out


def _bars(start, closes):
    return [{"date": d, "close": c, "adjClose": c} for d, c in zip(_sessions(start, len(closes)), closes)]


@pytest.fixture
def flag_db(tmp_path):
    ms = _load("merge_scouts")
    path = tmp_path / "woden.db"
    con = sqlite3.connect(path)
    ms.ensure_table(con)

    def flag(date, angle, sym, signal, picked=0, run="0910"):
        con.execute("INSERT INTO scout_flags(date,run,angle,symbol,signal,values_json,picked,n_angles,source_kind,logged_at) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?)", (date, run, angle, sym, signal, "{}", picked, 1, "scout", "t"))
    flag("2026-10-05", "insiders", "AAA", "LONG", 1)
    flag("2026-10-05", "puts", "BBB", "SHORT")
    flag("2026-10-05", "news", "CCC", "WATCH")
    con.commit()
    con.close()
    return path


def _fetch_for(table):
    def fetch(sym):
        if sym not in table:
            raise RuntimeError("no bars")
        return table[sym]
    return fetch


def _outcomes(path):
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    rows = [dict(r) for r in con.execute("SELECT * FROM scout_flag_outcomes ORDER BY symbol, horizon")]
    con.close()
    return rows


def test_mark_writes_closes_returns_and_hits(flag_db, monkeypatch):
    mk = _load("mark_scout_flags")
    monkeypatch.setenv("MSF_NOW", "2026-11-09T16:00:00")
    # 10-05 is session 0: close 100; +1 = 102, +5 = 105, +20 = 90 for AAA; BBB falls then rises
    aaa = [100, 102, 101, 101, 101, 105] + [100] * 14 + [90]
    bbb = [50, 49, 50, 50, 50, 48] + [50] * 14 + [55]
    ccc = [10, 11, 11, 11, 11, 12] + [12] * 14 + [13]
    table = {"AAA": _bars("2026-10-05", aaa), "BBB": _bars("2026-10-05", bbb), "CCC": _bars("2026-10-05", ccc)}
    res = mk.run(str(flag_db), fetch=_fetch_for(table))
    assert res["ok"] and res["n_written"] == 9 and res["errors"] == []
    rows = {(r["symbol"], r["horizon"]): r for r in _outcomes(flag_db)}
    a1, a5, a20 = rows[("AAA", 1)], rows[("AAA", 5)], rows[("AAA", 20)]
    assert (a1["close_then"], a1["close_h"], a1["ret_pct"], a1["hit"]) == (100, 102, 2.0, 1)
    assert a5["ret_pct"] == 5.0 and a5["hit"] == 1
    assert a20["ret_pct"] == -10.0 and a20["hit"] == 0 and a20["target_date"] == table["AAA"][20]["date"]
    assert rows[("BBB", 1)]["hit"] == 1 and rows[("BBB", 20)]["hit"] == 0   # SHORT: down = hit
    assert rows[("CCC", 5)]["signal"] == "WATCH" and rows[("CCC", 5)]["hit"] is None


def test_only_passed_horizons_are_written_and_rows_are_final(flag_db, monkeypatch):
    mk = _load("mark_scout_flags")
    monkeypatch.setenv("MSF_NOW", "2026-11-09T16:00:00")
    short = {"AAA": _bars("2026-10-05", [100, 102, 101, 101, 101, 105]), "BBB": _bars("2026-10-05", [50, 49]),
             "CCC": _bars("2026-10-05", [10, 11])}
    mk.run(str(flag_db), fetch=_fetch_for(short))
    got = {(r["symbol"], r["horizon"]) for r in _outcomes(flag_db)}
    assert got == {("AAA", 1), ("AAA", 5), ("BBB", 1), ("CCC", 1)}          # +20 and BBB/CCC +5 not passed yet
    first = {(r["symbol"], r["horizon"]): r for r in _outcomes(flag_db)}
    # later: bars restated (a different close for the +1 day) and the long horizons arrive
    longer = {s: _bars("2026-10-05", [100, 999, 101, 101, 101, 105] + [100] * 15) for s in ("AAA", "BBB", "CCC")}
    res = mk.run(str(flag_db), fetch=_fetch_for(longer))
    again = {(r["symbol"], r["horizon"]): r for r in _outcomes(flag_db)}
    assert len(again) == 9 and res["n_written"] == 5
    assert again[("AAA", 1)] == first[("AAA", 1)]                            # final once written: never changed


def test_forming_bar_for_today_is_not_used(flag_db, monkeypatch):
    mk = _load("mark_scout_flags")
    bars = _bars("2026-10-05", [100, 101])   # the +1 bar is dated 2026-10-06
    monkeypatch.setenv("MSF_NOW", "2026-10-06T11:00:00")   # session still open
    mk.run(str(flag_db), fetch=_fetch_for({"AAA": bars, "BBB": bars, "CCC": bars}))
    assert _outcomes(flag_db) == []
    monkeypatch.setenv("MSF_NOW", "2026-10-06T16:00:00")   # after the close
    mk.run(str(flag_db), fetch=_fetch_for({"AAA": bars, "BBB": bars, "CCC": bars}))
    assert len(_outcomes(flag_db)) == 3


def test_failed_symbol_is_listed_and_others_still_marked(flag_db, monkeypatch):
    mk = _load("mark_scout_flags")
    monkeypatch.setenv("MSF_NOW", "2026-11-09T16:00:00")
    ok = _bars("2026-10-05", [100, 101, 102, 103, 104, 105] + [106] * 15)
    res = mk.run(str(flag_db), fetch=_fetch_for({"AAA": ok, "CCC": ok}))
    assert [e["symbol"] for e in res["errors"]] == ["BBB"]
    assert {r["symbol"] for r in _outcomes(flag_db)} == {"AAA", "CCC"}


def test_mark_without_scout_flags_table_fails_clean(tmp_path):
    mk = _load("mark_scout_flags")
    path = tmp_path / "woden.db"
    sqlite3.connect(path).close()
    assert mk.run(str(path))["ok"] is False


def _sk_outcome_db(tmp_path, monkeypatch, with_outcomes):
    sk = _load("scorekeeper")
    mk = _load("mark_scout_flags")
    ms = _load("merge_scouts")
    path = tmp_path / "woden.db"
    con = sqlite3.connect(path)
    con.executescript("""
    CREATE TABLE picks(id INTEGER PRIMARY KEY, scan_id TEXT, scan_time TEXT, symbol TEXT, side TEXT, tags TEXT);
    CREATE TABLE pick_outcomes(pick_id INT, horizon INT, target_date TEXT, stock_ret_pct REAL, opt_ret_pct REAL,
                               as_of TEXT, PRIMARY KEY(pick_id, horizon));
    """)
    ms.ensure_table(con)
    mk.ensure_table(con)

    def flag(angle, sym, signal, picked):
        con.execute("INSERT INTO scout_flags(date,run,angle,symbol,signal,values_json,picked,n_angles,source_kind,logged_at) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?)", ("2026-10-05", "0910", angle, sym, signal, "{}", picked, 1, "scout", "t"))
    flag("insiders", "AAA", "LONG", 1)
    flag("insiders", "BBB", "SHORT", 0)     # not picked: still graded from the outcomes table
    flag("insiders", "CCC", "WATCH", 0)     # no direction: no hit
    con.execute("INSERT INTO picks VALUES(1,'s','2026-10-05T16:00:00-06:00','AAA','CALL',NULL)")
    con.execute("INSERT INTO pick_outcomes VALUES(1,1,'2026-10-06',-4.0,NULL,'x')")   # the fallback join says: miss
    if with_outcomes:
        for sym, sig, ret in (("AAA", "LONG", 2.0), ("BBB", "SHORT", -3.0), ("CCC", "WATCH", 5.0)):
            con.execute("INSERT INTO scout_flag_outcomes VALUES('2026-10-05','0910','insiders',?,1,100,100,?,?,NULL,'2026-10-06','t')",
                        (sym, ret, sig))
    con.commit()
    con.close()
    monkeypatch.setattr(sk, "DB", str(path))
    monkeypatch.setattr(sk, "GATELOG", str(tmp_path / "none.jsonl"))
    return sk


def test_angles_reads_scout_flag_outcomes_first(tmp_path, monkeypatch):
    sk = _sk_outcome_db(tmp_path, monkeypatch, True)
    ins = sk.mode_angles(type("A", (), {})())["angles"]["insiders"]
    assert ins["hit_source"]["+1"] == "scout_flag_outcomes"
    assert ins["hit"]["+1"]["n"] == 2 and ins["hit"]["+1"]["hit_rate_pct"] == 100.0   # AAA long +2, BBB short -3
    assert ins["hit_picked_only"]["+1"]["n"] == 1
    assert ins["hit_source"]["+5"] == "picks" and ins["hit"]["+5"]["n"] == 0         # no outcome rows: fallback, n=0


def test_angles_falls_back_to_the_picks_join_without_outcomes(tmp_path, monkeypatch):
    sk = _sk_outcome_db(tmp_path, monkeypatch, False)
    res = sk.mode_angles(type("A", (), {})())
    ins = res["angles"]["insiders"]
    assert ins["hit_source"]["+1"] == "picks" and ins["hit"]["+1"]["n"] == 1 and ins["hit"]["+1"]["hit_rate_pct"] == 0.0
    assert any("mark_scout_flags.py" in g for g in res["gaps"])


# ------------------------------------------------------------------ gap 22
def test_universe_freshness_matches_the_seven_day_cache():
    ws = _load("woden_store")
    rule, text = ws.FRESHNESS["universe"]
    assert rule == "days7" and "7 days" in text
    now = "2026-11-09T09:00:00-06:00"
    ok, _, label = ws.fresh("universe", "2026-11-02T09:00:00-06:00", now=now)      # the live case: list asOf 11-02, 7.0 days
    assert ok, label
    ok, _, label = ws.fresh("universe", "2026-11-01T08:00:00-06:00", now=now)      # 8 days old
    assert not ok and "STALE" in label


def test_universe_freshness_limit_equals_the_woden_data_cache_ttl():
    universe = pytest.importorskip("woden_data.commands.universe")
    ws = _load("woden_store")
    assert int(ws.FRESHNESS["universe"][0][4:]) * 86400 == universe.TTL


def test_ticker_with_optional_earnings_edge_passes(tmp_path):
    vr = _load("validate_report")
    text = (FIX / "MSFT.md").read_text(encoding="utf-8")
    assert '"no_reason"' in text or '"armed"' in text
    anchor = '"source":"S1",'
    assert anchor in text
    text = text.replace(anchor, anchor + '"earnings_edge":"IV prices a 4% move; the last 4 reports moved 7% on average",', 1)
    f = tmp_path / "MSFT.md"
    f.write_text(text, encoding="utf-8")
    assert vr.validate_report("ticker", str(f), now=NOW)[0] == []
