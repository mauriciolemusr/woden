"""gate_pitch on v1 (woden-reports.v1) research files, CUTOVER-5 item 6.

A v1 ticker + review pair is validated by validate_report.py (not validate_research.py), then the gate maps the v1 fields
(status, vehicle, entry zone, break level, '## 0. Fit') and keeps every other check. Scratch --root, scratch state.db,
fake live quote. Nothing reaches E*TRADE; gate_order runs with --dry-run --no-preview only.
"""
import datetime as dt
import shutil
import sqlite3

import pytest

import gate_helpers as h

pytestmark = pytest.mark.skipif(
    not (h.available() and (h.SCRIPTS / "validate_report.py").is_file()), reason="Woden gate scripts not on this machine")

V1 = h.FIXTURES / "v1"


@pytest.fixture(scope="module")
def gp():
    return h.load("gate_pitch")


@pytest.fixture(scope="module")
def go():
    return h.load("gate_order")


def stamps():
    n = dt.datetime.now().astimezone()

    def f(m):
        return (n + dt.timedelta(minutes=m)).isoformat(timespec="seconds")
    return {"@@W@@": f(-30), "@@Q@@": f(-34), "@@D1@@": f(-60), "@@RW@@": f(-15), "@@RQ@@": f(-17),
            "@@RB@@": f(-20), "@@RR@@": f(-16)}


def same(t):
    return t


def build(tmp_path, gp, monkeypatch, status="ACT_NOW", result="AGREE", bid=516.9, ask=517.1,
          ticker=same, review=same, stance="SELECTIVE", sectors=None):
    root = h.make_root(tmp_path, stance=stance, sectors=sectors or {"XLK": "IMPROVING"})
    shutil.copy(h.SCRIPTS / "validate_report.py", root / "scripts" / "validate_report.py")
    con = sqlite3.connect(str(root / "state.db"))
    con.execute("create table sessions (id text primary key, source text not null, parent_session_id text)")
    con.executemany("insert into sessions values (?,?,?)", [("TG1", "telegram", None), ("SUB_A", "subagent", "TG1"), ("SUB_B", "subagent", "TG1")])
    con.commit()
    con.close()
    rep = dict(stamps(), **{"@@STATUS@@": status, "@@RESULT@@": result})

    def render(name, fn):
        t = (V1 / name).read_text(encoding="utf-8")
        for k, v in rep.items():
            t = t.replace(k, v)
        return fn(t)
    h.put_research(root, gp.g, "MSFT", render("MSFT.md", ticker), render("MSFT-review.md", review))
    monkeypatch.setattr(gp.g, "stock_quote", lambda s: h.fake_quote(bid, ask))
    return root


def run(gp, root, capsys):
    rc = gp.main(["MSFT", "--root", str(root)])
    return rc, capsys.readouterr().out, h.log_lines(root)[-1]


def test_v1_pair_passes_validator_and_reaches_the_live_quote(gp, tmp_path, monkeypatch, capsys):
    root = build(tmp_path, gp, monkeypatch)
    rc, out, rec = run(gp, root, capsys)
    assert rc == 0, out
    assert "GATE_PITCH PASS MSFT" in out and "vehicle=EQ 1 sh @ live mid at gate" in out
    f = rec["facts"]
    assert f["research_format"] == "v1" and f["validator_rc"] == 0 and f["critic_validator_rc"] == 0
    assert f["quote"]["bid"] == 516.9 and f["quote"]["px_used"] == pytest.approx(517.0)   # live-quote step ran
    assert rec["vehicle"] == {"type": "EQ", "qty": 1, "limit": None, "limit_basis": "live mid at gate"}
    assert f["provenance"] == {"ticker": "SUB_A", "review": "SUB_B"}
    assert not any("5-minute" in w for w in f.get("warnings", []))  # the fixture lists a 5m input


def armed(t):
    return t.replace('"memory_items_considered"', '"trigger":{"type":"touch","level":516,"expires":"2099-01-01"},"memory_items_considered"')


@pytest.mark.parametrize("status,fn", [("ARMED", armed), ("NO", same)])
def test_v1_armed_or_no_is_refused_but_still_reaches_the_quote(gp, tmp_path, monkeypatch, capsys, status, fn):
    root = build(tmp_path, gp, monkeypatch, status=status, ticker=fn)
    rc, out, rec = run(gp, root, capsys)
    assert rc == 2 and "research status is %s (needs ACT_NOW to pitch)" % status in out
    assert rec["result"] == "FAIL" and rec["vehicle"] is None and rec["facts"]["vehicle"]["type"] == "EQ" and "quote" in rec["facts"]


def test_v1_validator_failure_is_reported_with_validate_report(gp, tmp_path, monkeypatch, capsys):
    root = build(tmp_path, gp, monkeypatch, ticker=lambda t: t.replace("## 5. Flows and sentiment", "## 5. Something else"))
    rc, out, _ = run(gp, root, capsys)
    assert rc == 2 and "FAILS validate_report.py ticker" in out and "validate_research" not in out


@pytest.mark.parametrize("bid,ask,why", [(530.0, 530.2, "above the entry zone 515-520: do not chase"),
                                         (506.0, 506.2, "at or below the break level 507")])
def test_v1_price_outside_entry_zone_or_below_break_is_refused(gp, tmp_path, monkeypatch, capsys, bid, ask, why):
    root = build(tmp_path, gp, monkeypatch, bid=bid, ask=ask)
    rc, out, _ = run(gp, root, capsys)
    assert rc == 2 and why in out


def test_v1_review_disagree_or_vehicle_mismatch_is_refused(gp, tmp_path, monkeypatch, capsys):
    root = build(tmp_path, gp, monkeypatch, result="DISAGREE")
    rc, out, _ = run(gp, root, capsys)
    assert rc == 2 and "review verdict is DISAGREE" in out
    root = build(tmp_path / "x", gp, monkeypatch, review=lambda t: t.replace('"vehicle_opinion":"SHARES"', '"vehicle_opinion":"CALL"'))
    rc, out, _ = run(gp, root, capsys)
    assert rc == 2 and "compare.vehicle_opinion is CALL" in out


def test_v1_stance_change_and_wrong_fit_text_are_refused(gp, tmp_path, monkeypatch, capsys):
    root = build(tmp_path, gp, monkeypatch, stance="DEFEND")
    rc, out, _ = run(gp, root, capsys)
    assert rc == 2 and "research stance SELECTIVE != current stance DEFEND" in out
    root = build(tmp_path / "x", gp, monkeypatch, ticker=lambda t: t.replace("WITH the market and WITH the sector", "AGAINST the market and WITH the sector"))
    rc, out, _ = run(gp, root, capsys)
    assert rc == 2 and "[0. Fit]" in out


def test_v1_review_must_be_v1_when_research_is_v1(gp, tmp_path, monkeypatch, capsys):
    root = build(tmp_path, gp, monkeypatch)
    (root / "workspace" / "research" / "daily" / gp.g.current_session_day().isoformat() / "MSFT-review.md").write_text(
        (h.FIXTURES / "MNST-review.md").read_text(encoding="utf-8"), encoding="utf-8")
    rc, out, _ = run(gp, root, capsys)
    assert rc == 2 and "review file has no v1 header session_id" in out  # provenance refuses first


@pytest.mark.parametrize("veh,want", [
    ({"kind": "SHARES", "qty": 3, "limit_basis": "mid"}, {"type": "EQ", "qty": 3, "limit": None, "limit_basis": "mid"}),
    ({"kind": "CALL", "qty": 2, "strike": 25, "expiry": "2026-12-18"},
     {"type": "OPTN", "right": "CALL", "strike": 25.0, "expiry": "2026-12-18", "qty": 2, "limit_basis": None}),
    ({"kind": "PUT", "strike": 90, "expiry": "2026-12-18"},
     {"type": "OPTN", "right": "PUT", "strike": 90.0, "expiry": "2026-12-18", "qty": 1, "limit_basis": None}),
    ({"kind": "NONE"}, None), ({"kind": "SHARES"}, None), ({"kind": "CALL", "qty": 1}, None), (None, None)])
def test_v1_vehicle_mapping(gp, veh, want):
    got, prob = gp.v1_vehicle(veh)
    assert got == want and (prob is None) == (want is not None)


def test_pass_feeds_gate_order_and_qty_must_match(gp, go, tmp_path, monkeypatch, capsys):
    root = build(tmp_path, gp, monkeypatch)
    assert gp.main(["MSFT", "--root", str(root)]) == 0
    capsys.readouterr()
    h.approve(root, gp.g, "MSFT")
    monkeypatch.setattr(go.g, "stock_quote", lambda s: h.fake_quote(516.9, 517.1))
    base = ["--account", "1744", "--symbol", "MSFT", "--type", "EQ", "--action", "BUY", "--limit", "517.00", "--term", "DAY",
            "--reason", "v1 pitch test", "--dry-run", "--no-preview", "--root", str(root)]
    assert go.main(base + ["--qty", "1"]) == 0 and "DRY-RUN OK" in capsys.readouterr().out
    assert go.main(base + ["--qty", "2"]) == 3 and "covers EQ 1 sh" in capsys.readouterr().out
