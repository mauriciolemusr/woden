"""Scouting pitch bar in gate_pitch (lane scE) + fallback-session provenance (Geass order 2026-11-09).

Scratch --root, scratch state.db, scratch merge file, fake live quote. Nothing reaches E*TRADE or woden-data (sma200_of is replaced).
The bar applies to a v1 ticker whose source is a scout angle; HOLDING / HIS_PICK / S1-S9 skip it.
"""
import datetime as dt
import json
import shutil
import sqlite3

import pytest

import gate_helpers as h

pytestmark = pytest.mark.skipif(
    not (h.available() and (h.SCRIPTS / "validate_report.py").is_file()), reason="Woden gate scripts not on this machine")

V1 = h.FIXTURES / "v1"
ROWS = [("TG1", "telegram", None), ("SUB_A", "subagent", "TG1"), ("SUB_B", "subagent", "TG1")]


@pytest.fixture(scope="module")
def gp():
    return h.load("gate_pitch")


def stamps():
    n = dt.datetime.now().astimezone()

    def f(m):
        return (n + dt.timedelta(minutes=m)).isoformat(timespec="seconds")
    return {"@@W@@": f(-30), "@@Q@@": f(-34), "@@D1@@": f(-60), "@@RW@@": f(-15), "@@RQ@@": f(-17),
            "@@RB@@": f(-20), "@@RR@@": f(-16), "@@STATUS@@": "ACT_NOW", "@@RESULT@@": "AGREE"}


EDGE = '"status":"ACT_NOW",\n "earnings_edge":"implied move 3.1% vs typical 2.4%; the thesis does not need the print",'


def scout(t):
    """Ticker text: source S1 -> chart, and an earnings edge stated (the fixture has a report date inside the hold)."""
    return t.replace('"source":"S1"', '"source":"chart"').replace('"status":"ACT_NOW",', EDGE)


def merge(root, gp, picked, name="merge-0845.json", config=None):
    d = root / "workspace" / "research" / "scout" / gp.g.current_session_day().isoformat()
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_text(json.dumps({"run": "0845", "picked": picked}), encoding="utf-8")
    if config is not None:
        (root / "workspace" / "state").mkdir(parents=True, exist_ok=True)
        (root / "workspace" / "state" / "scout_config.json").write_text(json.dumps(config), encoding="utf-8")


def pick(angles=("chart", "insiders"), sym="MSFT", **kw):
    return dict({"symbol": sym, "angles": list(angles), "n_angles": len(angles), "mixed": False,
                 "rows": [{"angle": a, "signal": "LONG"} for a in angles]}, **kw)


def build(tmp_path, gp, monkeypatch, ticker=scout, review=lambda t: t, picked="default", config=None, stance="SELECTIVE",
          bid=516.9, ask=517.1, ids=("SUB_A", "SUB_B"), rows=ROWS):
    root = h.make_root(tmp_path, stance=stance, sectors={"XLK": "IMPROVING"})
    shutil.copy(h.SCRIPTS / "validate_report.py", root / "scripts" / "validate_report.py")
    con = sqlite3.connect(str(root / "state.db"))
    con.execute("create table sessions (id text primary key, source text not null, parent_session_id text)")
    con.executemany("insert into sessions values (?,?,?)", rows)
    con.commit()
    con.close()
    rep = stamps()

    def render(name, fn, sid):
        t = (V1 / name).read_text(encoding="utf-8")
        for k, v in rep.items():
            t = t.replace(k, v)
        return fn(t).replace('"session_id":"SUB_A"', '"session_id":"%s"' % sid).replace('"session_id":"SUB_B"', '"session_id":"%s"' % sid)
    h.put_research(root, gp.g, "MSFT", render("MSFT.md", ticker, ids[0]), render("MSFT-review.md", review, ids[1]))
    if picked is not None:
        merge(root, gp, [pick()] if picked == "default" else picked, config=config)
    monkeypatch.setattr(gp.g, "stock_quote", lambda s: h.fake_quote(bid, ask))
    return root


def run(gp, root, capsys):
    rc = gp.main(["MSFT", "--root", str(root)])
    return rc, capsys.readouterr().out, h.log_lines(root)[-1]


def bar(rec, check):
    return next(b for b in rec["facts"]["bar"] if b["check"] == check)


def test_scout_pitch_passes_and_prints_every_bar_line(gp, tmp_path, monkeypatch, capsys):
    root = build(tmp_path, gp, monkeypatch)
    rc, out, rec = run(gp, root, capsys)
    assert rc == 0, out
    assert [b["check"] for b in rec["facts"]["bar"]] == ["angles", "levels", "critic", "trend", "chase", "expiry", "earnings"]
    assert all(b["result"] in ("PASS", "SKIP") for b in rec["facts"]["bar"])
    assert "BAR angles   PASS | 2 angle(s) [chart, insiders] vs min_angles_agree 2" in out
    assert "BAR earnings PASS | earnings inside the hold: 2027-01-29 FQ2 report | earnings_edge stated" in out
    assert "no scout_config" not in out and rec["facts"]["angles"]["min"] == 2


def test_non_scout_source_skips_the_bar(gp, tmp_path, monkeypatch, capsys):
    root = build(tmp_path, gp, monkeypatch, ticker=lambda t: t, picked=None)  # source S1, no merge file, no earnings edge
    rc, out, rec = run(gp, root, capsys)
    assert rc == 0, out
    assert [b["result"] for b in rec["facts"]["bar"]] == ["SKIP"] and "source S1 is not a scout angle" in out


@pytest.mark.parametrize("picked,why", [
    (None, "no research/scout/"),
    ([pick(sym="AAPL")], "MSFT is not in merge-0845.json"),
    ([pick(angles=("chart",))], "1 angle(s) [chart] vs min_angles_agree 2")])
def test_angles_refusals(gp, tmp_path, monkeypatch, capsys, picked, why):
    root = build(tmp_path, gp, monkeypatch, picked=picked)
    rc, out, rec = run(gp, root, capsys)
    assert rc == 2 and why in out and bar(rec, "angles")["result"] == "REFUSE" and rec["result"] == "FAIL"


def test_min_angles_comes_from_config_and_uses_the_newest_merge_file(gp, tmp_path, monkeypatch, capsys):
    root = build(tmp_path, gp, monkeypatch, config={"pitch": {"min_angles_agree": 3}})
    rc, out, rec = run(gp, root, capsys)
    assert rc == 2 and "2 angle(s) [chart, insiders] vs min_angles_agree 3" in out
    merge(root, gp, [pick(angles=("chart", "insiders", "news"))], name="merge-1300.json")  # newer run, 3 angles
    rc, out, rec = run(gp, root, capsys)
    assert rc == 0 and "3 angle(s)" in out and "merge-1300.json" in out


def test_mixed_name_counts_only_the_angles_on_the_verdict_side(gp, tmp_path, monkeypatch, capsys):
    rows = [{"angle": "chart", "signal": "LONG"}, {"angle": "insiders", "signal": "SHORT"}, {"angle": "news", "signal": "SHORT"}]
    root = build(tmp_path, gp, monkeypatch, picked=[pick(angles=("chart", "insiders", "news"), mixed=True, rows=rows)])
    rc, out, rec = run(gp, root, capsys)
    assert rc == 2 and "1 angle(s) on the LONG side of a mixed name (total 3) [chart]" in out


def test_missing_entry_exit_vehicle_is_refused(gp, tmp_path, monkeypatch, capsys):
    root = build(tmp_path, gp, monkeypatch, ticker=lambda t: scout(t).replace('"targets":[551,575]', '"targets":[]'))
    rc, out, rec = run(gp, root, capsys)
    assert rc == 2 and bar(rec, "levels")["result"] == "REFUSE" and "missing targets" in bar(rec, "levels")["text"]


def test_chasing_line_shows_the_values(gp, tmp_path, monkeypatch, capsys):
    root = build(tmp_path, gp, monkeypatch, bid=530.0, ask=530.2)
    rc, out, rec = run(gp, root, capsys)
    assert rc == 2 and "BAR chase    REFUSE | live mid 530.10 vs top of entry zone 520.00" in out


def test_fighting_the_trend_long_defend_below_sma200(gp, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(gp, "sma200_of", lambda s: (530.0, None))
    root = build(tmp_path, gp, monkeypatch, stance="DEFEND")
    rc, out, rec = run(gp, root, capsys)
    t = bar(rec, "trend")
    assert rc == 2 and t["result"] == "REFUSE" and "price 517.00 is below SMA200 530.00 -> fighting the trend" in t["text"]
    monkeypatch.setattr(gp, "sma200_of", lambda s: (500.0, None))  # above the SMA200: not fighting
    assert bar(run(gp, root, capsys)[2], "trend")["result"] == "PASS"
    monkeypatch.setattr(gp, "sma200_of", lambda s: (None, "no data"))  # unknown SMA200 in a fighting stance: fail closed
    assert bar(run(gp, root, capsys)[2], "trend")["result"] == "REFUSE"


def unit(tmp_path, gp, vobj, facts=None, stance="SELECTIVE", px=100.0):
    root = h.make_root(tmp_path)
    merge(root, gp, [pick(sym="ABC")])
    base = {"source": "chart", "direction": "LONG", "horizon": {"target_date": "2027-03-01"}, "entry_zone": [95, 101], "break_level": 90,
            "targets": [110], "vehicle": {"kind": "SHARES", "qty": 1}, "catalysts": []}
    f = dict({"critic_verdict": "AGREE", "regime": {"stance": stance}, "quote": {"px_used": px}}, **(facts or {}))
    lines, refs = gp.scout_bar(gp.g.root_paths(str(root)), "ABC", dt.datetime(2026, 11, 9, 9, 0).astimezone(), None, dict(base, **vobj), f)
    return {b["check"]: b for b in lines}, refs


def test_fighting_the_trend_short_press_above_sma200(gp, tmp_path, monkeypatch):
    monkeypatch.setattr(gp, "sma200_of", lambda s: (90.0, None))
    lines, refs = unit(tmp_path, gp, {"direction": "SHORT", "vehicle": {"kind": "PUT", "strike": 95, "expiry": "2027-03-19"}}, stance="PRESS")
    assert lines["trend"]["result"] == "REFUSE" and "price 100.00 is above SMA200 90.00" in lines["trend"]["text"]


@pytest.mark.parametrize("expiry,res", [("2027-02-19", "REFUSE"), ("2027-03-19", "PASS")])
def test_option_expiring_before_the_thesis_date(gp, tmp_path, expiry, res):
    lines, refs = unit(tmp_path, gp, {"vehicle": {"kind": "CALL", "strike": 100, "expiry": expiry, "qty": 1}})
    assert lines["expiry"]["result"] == res
    assert (any("[expiry]" in r for r in refs)) == (res == "REFUSE")


@pytest.mark.parametrize("extra,res", [
    ({}, "REFUSE"),
    ({"earnings_edge": "implied move 4% vs typical 2.4%, thesis not about the print"}, "PASS"),
    ({"no_reason": "earnings 12-02 sit inside the hold; size is half because of the print risk"}, "PASS")])
def test_earnings_inside_the_hold_needs_a_stated_edge(gp, tmp_path, extra, res):
    lines, refs = unit(tmp_path, gp, dict({"catalysts": [{"date": "2026-12-02", "what": "Q3 earnings report"}]}, **extra))
    assert lines["earnings"]["result"] == res and "2026-12-02" in lines["earnings"]["text"]
    lines, _ = unit(tmp_path / "late", gp, {"catalysts": [{"date": "2027-05-01", "what": "Q3 earnings report"}]})  # after the target date
    assert lines["earnings"]["result"] == "PASS"


# ---- fallback-session provenance (claude -p / hermes chat) -------------------------------------------------------------
def test_fallback_sessions_pass_with_a_warn_line(gp, tmp_path, monkeypatch, capsys):
    root = build(tmp_path, gp, monkeypatch, ids=("claude-analyst-MSFT-1", "hermes-chat-7"))
    rc, out, rec = run(gp, root, capsys)
    assert rc == 0, out
    assert "WARN provenance: fallback session claude-analyst-MSFT-1 (ticker file)" in out and "fallback session hermes-chat-7 (review file)" in out


def test_agent_role_fallback_is_enough_and_strict_ids_stay_strict(gp, tmp_path, monkeypatch, capsys):
    role = lambda t: t.replace('"agent_role":"ticker-analyst"', '"agent_role":"script-fallback"')  # noqa: E731
    root = build(tmp_path, gp, monkeypatch, ticker=lambda t: role(scout(t)), ids=("odd-id-1", "SUB_B"))
    rc, out, _ = run(gp, root, capsys)
    assert rc == 0 and "fallback session odd-id-1 (ticker file)" in out and "SUB_B" not in out.split("WARN")[1]
    root = build(tmp_path / "x", gp, monkeypatch, ids=("odd-id-1", "SUB_B"))  # no fallback label, id not in state.db: still refused
    rc, out, _ = run(gp, root, capsys)
    assert rc == 2 and "odd-id-1 is not in state.db" in out


def test_fallback_still_refuses_shared_session_and_telegram_main(gp, tmp_path, monkeypatch, capsys):
    root = build(tmp_path, gp, monkeypatch, ids=("claude-same", "claude-same"))
    rc, out, _ = run(gp, root, capsys)
    assert rc == 2 and "share session claude-same" in out
    rows = ROWS + [("claude-tg", "telegram", None)]
    root = build(tmp_path / "x", gp, monkeypatch, ids=("claude-tg", "hermes-chat-7"), rows=rows)
    rc, out, _ = run(gp, root, capsys)
    assert rc == 2 and "claude-tg is a Telegram main session" in out
