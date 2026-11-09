"""Lane fxA: scout acceptance fixes in merge_scouts.py (defects 1, 2, 3 + the 14-day insider rule).

Offline. Scripts live in the Woden profile (not in git); fixtures are built in tmp_path.
Rules under test (all from scout_config.json "merge"): exclude_symbols, context_only_angles, feed_groups +
min_independent_sources, require_same_direction, watch_counts_toward_min, insider_pick_max_age_days.
"""
import importlib.util
import json
import sqlite3

import pytest

from _woden_scripts import need


def _load(name):
    spec = importlib.util.spec_from_file_location(name + "_fxA", need(f"{name}.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ms = _load("merge_scouts")

DAY = "2026-11-09"
FEED = ["smallcap", "squeeze", "unusual_volume"]
RULES = {
    "exclude_symbols": ["QQQ", "SPY", "VIX"],
    "context_only_angles": ["macro", "sector"],
    "min_independent_sources": 2,
    "feed_groups": {"finviz_unusual_volume": FEED, "regime": ["sector", "macro"]},
    "require_same_direction": True,
    "watch_counts_toward_min": False,
    "insider_pick_max_age_days": 14,
}


def row(sym, signal="LONG", **vals):
    return {"symbol": sym, "signal": signal, "values": vals, "source": "test-src", "asOf": DAY, "why_interesting": "fixture row"}


def ins(sym, filed, signal="LONG"):
    return row(sym, signal, last_filed=filed, last_txn_date=filed[:10])


def cfg(**over):
    c = {"max_picks": 15, "min_angles_first": 2, "max_per_sector": 4, **RULES}
    c.update(over)
    return c


def pick(res, sym):
    return next((p for p in res["picked"] if p["symbol"] == sym), None)


def names(res):
    return [p["symbol"] for p in res["picked"]]


def run(rows_by, **over):
    return ms.merge(rows_by, cfg(**over), {}, DAY)


# ---------------------------------------------------------------- defect 1
def test_excluded_symbol_is_never_a_pick():
    # QQQ has two independent LONG votes: without the rule it would be a 2+ pick
    rows_by = {"chart": [row("QQQ"), row("AAA")], "news": [row("QQQ"), row("AAA")]}
    res = run(rows_by)
    assert "QQQ" not in names(res) and names(res) == ["AAA"]
    assert res["excluded_seen"] == ["QQQ"]
    assert "QQQ" in names(run(rows_by, exclude_symbols=[]))  # rule off = old behaviour


def test_macro_and_sector_rows_are_context_only():
    rows_by = {"macro": [row("ZZZ"), row("AAA")], "sector": [row("ZZZ"), row("AAA")], "chart": [row("AAA")]}
    res = run(rows_by)
    assert "ZZZ" not in names(res)  # only context rows: no pick
    a = pick(res, "AAA")
    assert a["angles"] == ["chart"] and a["n_angles"] == 1 and a["n_independent"] == 1  # context never votes
    assert {r["angle"] for r in a["context"]} == {"macro", "sector"}
    assert all(r["context_reason"] == "context-only angle" for r in a["context"])
    assert "AAA" in [p["symbol"] for p in run(rows_by, context_only_angles=[])["picked"]]


# ---------------------------------------------------------------- defect 2
def test_shared_feed_counts_once():
    # ARDT style: smallcap + squeeze + unusual_volume read one feed = 1 independent source
    rows_by = {a: [row("ARDT")] for a in FEED}
    res = run(rows_by)
    p = pick(res, "ARDT")
    assert p["angles"] == ["unusual_volume", "smallcap", "squeeze"] and p["n_angles"] == 3
    assert p["independent_sources"] == ["finviz_unusual_volume"] and p["n_independent"] == 1
    assert not res["groups"]["ARDT"]["multi"]  # not in the 2+ tier


def test_two_independent_sources_make_the_2plus_tier_and_rank_first():
    rows_by = {"smallcap": [row("ARDT")], "squeeze": [row("ARDT")], "unusual_volume": [row("ARDT")],
               "chart": [row("BBB")], "news": [row("BBB")]}
    res = run(rows_by)
    assert names(res) == ["BBB", "ARDT"]  # BBB: 2 independent (2+ tier); ARDT: 3 angles but 1 source (fills after)
    assert pick(res, "BBB")["n_independent"] == 2
    # one real source plus the shared feed = 2 independent
    r2 = run({"smallcap": [row("CCC")], "squeeze": [row("CCC")], "chart": [row("CCC")]})
    assert pick(r2, "CCC")["n_independent"] == 2 and pick(r2, "CCC")["independent_sources"] == ["chart", "finviz_unusual_volume"]


# ---------------------------------------------------------------- defect 3
def test_direction_conflict_is_not_a_2plus_pick():
    # AKAM style: options LONG + puts SHORT
    res = run({"unusual_options": [row("AKAM", "LONG")], "puts": [row("AKAM", "SHORT")]})
    p = pick(res, "AKAM")
    assert p["direction"] == "mixed" and p["mixed"] is True
    assert p["n_independent"] == 1 and not res["groups"]["AKAM"]["multi"]
    assert "direction conflict" in ms.reason_text(res["groups"]["AKAM"], cfg())


def test_majority_direction_wins_and_other_side_does_not_count():
    rows_by = {"chart": [row("AAA", "LONG")], "news": [row("AAA", "LONG")], "puts": [row("AAA", "SHORT")]}
    p = pick(run(rows_by), "AAA")
    assert p["direction"] == "LONG" and p["n_independent"] == 2 and p["angles"] == ["news", "chart"]
    by = {r["angle"]: r["counted"] for r in p["rows"]}
    assert by == {"news": True, "chart": True, "puts": False}  # the SHORT row stays in rows, not counted
    # rule off: old behaviour, three angles count
    assert pick(run(rows_by, require_same_direction=False), "AAA")["n_independent"] == 3


def test_watch_rows_do_not_count_toward_the_minimum():
    rows_by = {"chart": [row("AAA", "LONG")], "news": [row("AAA", "WATCH")]}
    p = pick(run(rows_by), "AAA")
    assert p["n_independent"] == 1 and p["angles"] == ["chart"]
    assert [r["counted"] for r in p["rows"]] == [True, False] or {r["angle"]: r["counted"] for r in p["rows"]} == {"chart": True, "news": False}
    assert len(p["rows"]) == 2  # the WATCH row stays as context in rows
    q = pick(run(rows_by, watch_counts_toward_min=True), "AAA")
    assert q["n_independent"] == 2 and q["direction"] == "LONG"  # WATCH joins the winning side when allowed


# ---------------------------------------------------------------- 14-day insider rule
def test_old_insider_row_does_not_count_but_stays_as_context():
    rows_by = {"insiders": [ins("OLD", "2026-10-20T10:00:00-04:00")], "chart": [row("OLD")]}  # 20 days
    p = pick(run(rows_by), "OLD")
    assert p["angles"] == ["chart"] and p["n_independent"] == 1
    assert [r["angle"] for r in p["context"]] == ["insiders"] and "20 days old" in p["context"][0]["context_reason"]
    # an old insider row alone is not a pick at all
    assert names(run({"insiders": [ins("ONLY", "2026-10-20T10:00:00-04:00")]})) == []


def test_insider_age_boundary_and_missing_date():
    rows_by = {"insiders": [ins("EDGE", "2026-10-26T10:00:00-04:00"), row("NODATE"), ins("NEW", "2026-11-06T10:00:00-05:00")],
               "chart": [row("EDGE"), row("NODATE"), row("NEW")]}
    res = run(rows_by)
    assert pick(res, "EDGE")["n_independent"] == 2  # 14 days = counts
    assert pick(res, "NEW")["n_independent"] == 2
    nd = pick(res, "NODATE")
    assert nd["n_independent"] == 1 and nd["context"][0]["context_reason"] == "insider row has no filing date"
    assert run({"insiders": [ins("OLD", "2026-10-01T00:00:00Z")]}, insider_pick_max_age_days=None)["picked"]  # rule off


def test_insider_date_falls_back_to_last_txn_date():
    r = {"values": {"last_txn_date": "2026-11-03"}}
    assert str(ms.insider_filing_date(r)) == "2026-11-03"
    assert ms.insider_filing_date({"values": {"last_filed": "garbage"}}) is None


# ---------------------------------------------------------------- config + files
def test_bad_config_types_keep_the_coded_defaults(tmp_path):
    (tmp_path / "workspace" / "state").mkdir(parents=True)
    (tmp_path / "workspace" / "state" / "scout_config.json").write_text(json.dumps({"merge": {
        "exclude_symbols": "QQQ", "feed_groups": ["x"], "require_same_direction": "yes",
        "insider_pick_max_age_days": -3, "min_independent_sources": True}}), encoding="utf-8")
    c, _ = ms.load_merge_config(str(tmp_path).replace("\\", "/"))
    for k, v in ms.FX_DEFAULTS.items():
        assert c[k] == v


def test_real_scout_config_keys_load(tmp_path):
    (tmp_path / "workspace" / "state").mkdir(parents=True)
    (tmp_path / "workspace" / "state" / "scout_config.json").write_text(json.dumps({"merge": dict(RULES, max_picks=15)}), encoding="utf-8")
    c, _ = ms.load_merge_config(str(tmp_path).replace("\\", "/"))
    assert c["exclude_symbols"] == ["QQQ", "SPY", "VIX"] and c["feed_groups"]["regime"] == ["sector", "macro"]
    assert c["require_same_direction"] is True and c["watch_counts_toward_min"] is False
    assert c["min_independent_sources"] == 2 and c["insider_pick_max_age_days"] == 14


def test_build_writes_new_fields_and_logs_excluded_and_context_rows(tmp_path):
    root = tmp_path
    (root / "workspace" / "state").mkdir(parents=True)
    (root / "workspace" / "data").mkdir(parents=True)
    (root / "workspace" / "state" / "scout_config.json").write_text(json.dumps({"merge": RULES}), encoding="utf-8")
    d = root / "workspace" / "research" / "scout" / DAY
    d.mkdir(parents=True)

    def put(angle, rows):
        doc = {"schema": "woden-reports.v1", "report_type": "scout", "angle": angle, "run": "0905",
               "written_at": f"{DAY}T00:05:00-06:00", "session_id": "scout-fxa-1", "agent_role": "scout", "rows": rows}
        (d / f"{angle}.json").write_text(json.dumps(doc), encoding="utf-8")

    put("chart", [row("AAA"), row("QQQ")])
    put("news", [row("AAA")])
    put("macro", [row("QQQ"), row("AAA")])
    r = str(root).replace("\\", "/")
    doc, out = ms.build(DAY, "0910", r, r + "/workspace/data/woden.db")
    assert [p["symbol"] for p in doc["picked"]] == ["AAA"]
    a = doc["picked"][0]
    assert a["n_independent"] == 2 and a["independent_sources"] == ["news", "chart"] and a["direction"] == "LONG"
    assert [c["angle"] for c in a["context"]] == ["macro"]
    assert doc["excluded_symbols_seen"] == ["QQQ"]
    con = sqlite3.connect(r + "/workspace/data/woden.db")
    rows = con.execute("SELECT angle, symbol, picked, n_angles FROM scout_flags ORDER BY angle, symbol").fetchall()
    con.close()
    assert ("chart", "QQQ", 0, 1) in rows and ("macro", "QQQ", 0, 1) in rows and ("macro", "AAA", 1, 2) in rows
    assert len(rows) == 5  # every row of every angle is logged
