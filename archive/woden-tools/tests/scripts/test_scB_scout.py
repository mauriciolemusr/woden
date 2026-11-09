"""Lane scB: scout schema + validator type, merge_scouts.py, scout_flags rows, scorekeeper --angles.

Offline. Scripts live in the Woden profile (not in git); fixtures are built in tmp_path. Dates are in the past
so the validator's "written_at is in the future" check never fires.
"""
import copy
import importlib.util
import json
import sqlite3

import pytest

from _woden_scripts import need


def _load(name):
    spec = importlib.util.spec_from_file_location(name + "_scB", need(f"{name}.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


vr = _load("validate_report")
ms = _load("merge_scouts")
sk = _load("scorekeeper")

DAY = "2026-11-06"


def row(sym, signal="LONG", why="insider cluster buy, 3 officers", **kw):
    r = {"symbol": sym, "signal": signal, "values": {"x": 1}, "source": "woden-data insiders", "asOf": DAY, "why_interesting": why}
    r.update(kw)
    return r


def scout_doc(angle, rows, **kw):
    d = {"schema": "woden-reports.v1", "report_type": "scout", "angle": angle, "run": "0905",
         "written_at": f"{DAY}T09:05:00-06:00", "session_id": "scout-test-1", "agent_role": "scout", "rows": rows}
    d.update(kw)
    return d


@pytest.fixture
def root(tmp_path):
    (tmp_path / "workspace" / "regime").mkdir(parents=True)
    (tmp_path / "workspace" / "state").mkdir(parents=True)
    (tmp_path / "workspace" / "data").mkdir(parents=True)
    sectors = {"AAA": "XLK", "BBB": "XLK", "CCC": "XLK", "DDD": "XLK", "EEE": "XLK", "FFF": "XLE", "GGG": "XLF"}
    (tmp_path / "workspace" / "regime" / "spdr-sector-map.json").write_text(json.dumps({"symbols": sectors}), encoding="utf-8")
    return tmp_path


def put_scout(root, angle, rows, **kw):
    d = root / "workspace" / "research" / "scout" / DAY
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{angle}.json").write_text(json.dumps(scout_doc(angle, rows, **kw)), encoding="utf-8")


def put_raw(root, angle, cands, flags=None):
    d = root / "workspace" / "research" / "scout" / DAY / "raw"
    d.mkdir(parents=True, exist_ok=True)
    doc = {"angle": angle, "run": "0905", "asOf": f"{DAY}T09:00:00-06:00", "source_tools": ["t"], "thresholds": {},
           "candidates": [{"symbol": s, "values": {"v": 2}, "source": "raw-tool", "asOf": DAY} for s in cands],
           "flags": flags or [], "errors": []}
    (d / f"{angle}.json").write_text(json.dumps(doc), encoding="utf-8")


def put_config(root, **merge):
    (root / "workspace" / "state" / "scout_config.json").write_text(
        json.dumps({"version": 1, "angles": {}, "merge": merge, "pitch": {"min_angles_agree": 2}}), encoding="utf-8")


def run_merge(root, run="0910", db=True):
    return ms.build(DAY, run, str(root).replace("\\", "/"), str(root / "workspace" / "data" / "woden.db"), write_db=db)[0]


def syms(doc):
    return [p["symbol"] for p in doc["picked"]]


# ------------------------------------------------------------------ schema + validator
def check(tmp_path, doc):
    f = tmp_path / "insiders.json"
    f.write_text(json.dumps(doc), encoding="utf-8")
    return vr.validate_report("scout", str(f), now=f"{DAY}T12:00:00-06:00")[0]


def test_scout_contract_file_passes(tmp_path):
    assert check(tmp_path, scout_doc("insiders", [row("AAA"), row("BBB", "WATCH")])) == []
    assert check(tmp_path, scout_doc("insiders", [], agent_role="script-fallback")) == []  # zero rows is valid


@pytest.mark.parametrize("mutate, expect", [
    (lambda d: d["rows"].extend(row("S%d" % i) for i in range(10)), "at most 10"),
    (lambda d: d["rows"][0].pop("why_interesting"), "why_interesting is required"),
    (lambda d: d["rows"][0].pop("source"), "source is required"),
    (lambda d: d["rows"][0].pop("asOf"), "asOf is required"),
    (lambda d: d["rows"][0].update(signal="BUY"), "signal must be one of"),
    (lambda d: d.update(angle="astrology"), "angle must be one of"),
    (lambda d: d["rows"].append(row("AAA")), "duplicate symbols"),
])
def test_scout_file_fails(tmp_path, mutate, expect):
    d = scout_doc("insiders", [row("AAA")])
    mutate(d)
    errs = check(tmp_path, d)
    assert any(expect in e for e in errs), errs


# ------------------------------------------------------------------ merge: picks, order, cap
def test_two_angle_names_first_then_strongest_single(root):
    put_scout(root, "insiders", [row("AAA"), row("BBB")])
    put_scout(root, "chart", [row("CCC"), row("BBB")])
    put_scout(root, "news", [row("DDD", "WATCH"), row("BBB")])
    put_scout(root, "value", [row("FFF", "WATCH"), row("AAA")])
    put_config(root, max_picks=15, min_angles_first=2, max_per_sector=9)
    doc = run_merge(root)
    # BBB: 3 angles; AAA: 2 angles; singles: CCC (LONG) before DDD, FFF (WATCH, row 0; angle order news < value)
    assert syms(doc) == ["BBB", "AAA", "CCC", "DDD", "FFF"]
    assert doc["picked"][0]["n_angles"] == 3 and doc["picked"][0]["angles"] == ["insiders", "news", "chart"]
    assert set(doc["picked"][0]) >= {"symbol", "angles", "n_angles", "rows", "reason"}
    assert set(doc) >= {"run", "picked", "not_picked_count", "inputs"}


def test_max_picks_and_tie_break_is_deterministic(root):
    # four WATCH singles, all row index 0, in four angles: the tie-break is the angle order, then the symbol
    put_scout(root, "insiders", [row("ZZZ", "WATCH")])
    put_scout(root, "unusual_options", [row("YYY", "WATCH")])
    put_scout(root, "chart", [row("XXX", "WATCH")])
    put_scout(root, "puts", [row("AAB", "WATCH")])
    put_config(root, max_picks=3)
    a = run_merge(root, "0910")
    b = run_merge(root, "0911")
    assert syms(a) == syms(b) == ["ZZZ", "YYY", "XXX"]  # angle order insiders < unusual_options < chart; AAB (puts) is cut
    assert a["not_picked_count"] == 1


def test_sector_cap_skips_and_takes_next(root):
    put_scout(root, "insiders", [row(s) for s in ("AAA", "BBB", "CCC", "DDD", "EEE")])
    put_scout(root, "chart", [row("FFF"), row("GGG")])
    put_config(root, max_picks=15, max_per_sector=2)
    doc = run_merge(root)
    assert syms(doc) == ["AAA", "FFF", "BBB", "GGG"]   # 3rd..5th XLK names are capped; the order stays row-index first
    assert doc["capped_by_sector"] == ["CCC", "DDD", "EEE"]


def test_unknown_sector_is_not_capped(root):
    put_scout(root, "smallcap", [row("U%d" % i) for i in range(6)])
    put_config(root, max_picks=15, max_per_sector=1)
    assert len(syms(run_merge(root))) == 6


# ------------------------------------------------------------------ merge: inputs
def test_raw_fallback_when_scout_missing_or_invalid(root):
    put_raw(root, "insiders", ["AAA", "BBB", "CCC"],
            flags=[{"symbol": "AAA", "flag": "buy", "value": 1, "threshold": 1, "passed": True},
                   {"symbol": "BBB", "flag": "buy", "value": 0, "threshold": 1, "passed": False}])
    put_raw(root, "chart", ["AAA"])                                  # no flag rows at all: every candidate is a row
    put_scout(root, "news", [row("CCC", "BAD")])                     # invalid scout file: fall back to raw
    put_raw(root, "news", ["CCC"])
    doc = run_merge(root)
    assert doc["inputs"]["insiders"] == "raw" and doc["inputs"]["chart"] == "raw" and doc["inputs"]["news"] == "raw"
    by = {p["symbol"]: p for p in doc["picked"]}
    assert set(by) == {"AAA", "CCC"} and by["AAA"]["n_angles"] == 2  # BBB failed its flag
    assert by["AAA"]["rows"][0]["signal"] == "WATCH"
    assert any("news: scout file invalid" in w for w in doc["warnings"])


def test_missing_angle_is_marked_and_all_missing_exits_1(root, capsys):
    put_scout(root, "insiders", [row("AAA")])
    doc = run_merge(root)
    assert doc["inputs"]["insiders"] == "scout" and doc["inputs"]["macro"] == "missing"
    assert sum(1 for v in doc["inputs"].values() if v == "missing") == 14
    empty = root / "empty"
    (empty / "workspace" / "regime").mkdir(parents=True)
    assert ms.main(["--date", "2026-11-07", "--run", "0900", "--root", str(empty), "--no-db"]) == 1


def test_config_file_overrides_defaults_and_absent_uses_defaults(root):
    put_scout(root, "insiders", [row(s) for s in ("AAA", "FFF", "GGG")])
    assert run_merge(root)["config"]["source"].startswith("defaults")
    put_config(root, max_picks=2)
    doc = run_merge(root)
    assert doc["config"]["max_picks"] == 2 and doc["config"]["max_per_sector"] == 4 and len(doc["picked"]) == 2


# ------------------------------------------------------------------ scout_flags
def test_scout_flags_logs_every_row_and_is_idempotent(root):
    put_scout(root, "insiders", [row("AAA"), row("BBB")])
    put_scout(root, "chart", [row("AAA", "SHORT")])
    put_raw(root, "puts", ["CCC"])
    put_config(root, max_picks=1)
    doc = run_merge(root)
    assert doc["scout_flags_rows"] == 4
    run_merge(root)  # same run again: no duplicates
    con = sqlite3.connect(root / "workspace" / "data" / "woden.db")
    rows = con.execute("SELECT angle, symbol, signal, picked, n_angles, source_kind, values_json FROM scout_flags "
                       "WHERE run='0910' ORDER BY angle, symbol").fetchall()
    assert len(rows) == 4
    assert ("chart", "AAA", "SHORT", 1, 2, "scout", '{"x": 1}') in rows
    assert ("puts", "CCC", "WATCH", 0, 1, "raw", '{"v": 2}') in rows
    assert sum(r[3] for r in rows) == 2  # picked symbol AAA: both of its rows carry picked=1
    assert next(p for p in doc["picked"])["mixed"] is True  # AAA is LONG and SHORT


# ------------------------------------------------------------------ scorekeeper --angles
@pytest.fixture
def sk_db(tmp_path, monkeypatch):
    path = tmp_path / "woden.db"
    con = sqlite3.connect(path)
    con.executescript("""
    CREATE TABLE picks(id INTEGER PRIMARY KEY, scan_id TEXT, scan_time TEXT, symbol TEXT, side TEXT, tags TEXT);
    CREATE TABLE pick_outcomes(pick_id INT, horizon INT, target_date TEXT, stock_ret_pct REAL, opt_ret_pct REAL,
                               as_of TEXT, PRIMARY KEY(pick_id, horizon));
    """)
    ms.ensure_table(con)
    con.execute("INSERT INTO picks VALUES(1,'s','2026-11-06T16:00:00-06:00','AAA','CALL',NULL)")
    con.execute("INSERT INTO picks VALUES(2,'s','2026-11-06T16:00:00-06:00','BBB','PUT',NULL)")
    con.execute("INSERT INTO picks VALUES(3,'s','2026-11-20T16:00:00-06:00','CCC','CALL',NULL)")  # outside the window
    for pid, h, r in ((1, 1, 2.0), (1, 5, -1.0), (2, 1, -3.0), (2, 5, -2.0), (3, 1, 9.0)):
        con.execute("INSERT INTO pick_outcomes VALUES(?,?,?,?,NULL,'x')", (pid, h, "2026-11-09", r))

    def flag(angle, sym, signal, picked):
        con.execute("INSERT INTO scout_flags(date,run,angle,symbol,signal,values_json,picked,n_angles,source_kind,logged_at) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?)", (DAY, "0910", angle, sym, signal, "{}", picked, 1, "scout", "t"))
    flag("insiders", "AAA", "LONG", 1)     # +1 ret 2.0 -> hit; +5 ret -1.0 -> miss
    flag("insiders", "BBB", "SHORT", 1)    # short, stock -3.0 -> +3.0 hit; +5 -2.0 -> hit
    flag("insiders", "CCC", "LONG", 1)     # pick row is 14 days later: outside the window, no outcome
    flag("insiders", "DDD", "LONG", 0)     # flagged, not picked
    flag("puts", "BBB", "WATCH", 1)        # WATCH takes the pick side (PUT = -1): stock -3.0 -> hit
    con.commit()
    con.close()
    log = tmp_path / "gate-log.jsonl"
    log.write_text(json.dumps({"gate": "pitch", "sym": "AAA", "result": "PASS", "ts": "2026-11-06T16:30:00-06:00"}) + "\n"
                   + json.dumps({"gate": "pitch", "sym": "BBB", "result": "FAIL", "ts": "2026-11-06T16:31:00-06:00"}) + "\n"
                   + "not json\n", encoding="utf-8")
    monkeypatch.setattr(sk, "DB", str(path))
    monkeypatch.setattr(sk, "GATELOG", str(log))
    return path


def test_angles_counts_hit_rates_and_small_n_printed(sk_db):
    res = sk.mode_angles(type("A", (), {})())
    ins, puts = res["angles"]["insiders"], res["angles"]["puts"]
    assert (ins["n_flagged"], ins["n_picked"], ins["n_pitched"], ins["n_picked_with_pick_row"]) == (4, 3, 1, 2)
    assert ins["hit"]["+1"]["n"] == 2 and ins["hit"]["+1"]["hit_rate_pct"] == 100.0
    assert ins["hit"]["+5"]["n"] == 2 and ins["hit"]["+5"]["hit_rate_pct"] == 50.0
    assert ins["hit"]["+20"]["n"] == 0 and ins["hit"]["+20"]["hit_rate_pct"] is None   # not marked yet: n=0, shown
    assert (puts["n_flagged"], puts["n_picked"], puts["n_pitched"]) == (1, 1, 0)       # BBB pitch FAIL is not a pitch
    assert puts["hit"]["+1"]["n"] == 1 and puts["hit"]["+1"]["hit_rate_pct"] == 100.0
    text = sk.render(res)
    assert "insiders" in text and "small sample" in text and "join:" in text
    assert "macro" in text  # an angle with no flags is still printed (n=0), never hidden


def test_angles_without_table_prints_zeros_and_a_gap(tmp_path, monkeypatch):
    path = tmp_path / "woden.db"
    con = sqlite3.connect(path)
    con.executescript("CREATE TABLE picks(id INTEGER PRIMARY KEY, scan_time TEXT, symbol TEXT, side TEXT);"
                      "CREATE TABLE pick_outcomes(pick_id INT, horizon INT, stock_ret_pct REAL);")
    con.close()
    monkeypatch.setattr(sk, "DB", str(path))
    monkeypatch.setattr(sk, "GATELOG", str(tmp_path / "none.jsonl"))
    res = sk.mode_angles(type("A", (), {})())
    assert res["n_flag_rows"] == 0 and any("scout_flags does not exist" in g for g in res["gaps"])
