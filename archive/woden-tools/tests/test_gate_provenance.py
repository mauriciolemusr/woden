"""A6 provenance in gate_pitch (lane armed). Scratch --root, a scratch state.db, a fake quote. Nothing reaches E*TRADE.

v1 file: both session ids must be subagent sessions in state.db, different from each other.
P0 file (no v1 header): old behaviour plus a WARN line.
"""
import sqlite3

import pytest

import gate_helpers as h

pytestmark = pytest.mark.skipif(not h.available(), reason="Woden gate scripts not on this machine")


@pytest.fixture(scope="module")
def gp():
    return h.load("gate_pitch")


def text(name):
    return (h.FIXTURES / name).read_text(encoding="utf-8")


def v1(body, sid):
    return body.replace('{"sym": "MNST",', '{"schema": "woden-reports.v1", "session_id": "%s", "parent_session_id": "TG1", "sym": "MNST",' % sid, 1)


def make_db(root, rows):
    con = sqlite3.connect(str(root / "state.db"))
    con.execute("create table sessions (id text primary key, source text not null, parent_session_id text)")
    con.executemany("insert into sessions values (?,?,?)", rows)
    con.commit()
    con.close()


ROWS = [("TG1", "telegram", None), ("SUB_A", "subagent", "TG1"), ("SUB_B", "subagent", "TG1"), ("DESK", "desktop", "TG1")]


def setup(tmp_path, gp, monkeypatch, ticker_sid, review_sid, rows=ROWS):
    root = h.make_root(tmp_path)
    make_db(root, rows)
    h.put_research(root, gp.g, "MNST", v1(text("MNST.md"), ticker_sid), v1(text("MNST-review.md"), review_sid))
    monkeypatch.setattr(gp.g, "stock_quote", lambda s: h.fake_quote(65.98, 66.02))
    return root


def test_main_session_file_is_refused(gp, tmp_path, monkeypatch, capsys):
    root = setup(tmp_path, gp, monkeypatch, "TG1", "SUB_B")
    assert gp.main(["MNST", "--root", str(root)]) == 2
    out = capsys.readouterr().out
    assert "GATE_PITCH REFUSED MNST" in out and "ticker file session TG1 is a Telegram main session" in out
    assert h.log_lines(root)[-1]["result"] == "REFUSED"


def test_desktop_session_and_unknown_session_are_refused(gp, tmp_path, monkeypatch, capsys):
    root = setup(tmp_path, gp, monkeypatch, "DESK", "SUB_B")
    assert gp.main(["MNST", "--root", str(root)]) == 2
    assert "not a subagent session" in capsys.readouterr().out
    root = setup(tmp_path / "x", gp, monkeypatch, "SUB_A", "NOPE")
    assert gp.main(["MNST", "--root", str(root)]) == 2
    assert "review file session_id NOPE is not in state.db" in capsys.readouterr().out


def test_same_session_for_both_files_is_refused(gp, tmp_path, monkeypatch, capsys):
    root = setup(tmp_path, gp, monkeypatch, "SUB_A", "SUB_A")
    assert gp.main(["MNST", "--root", str(root)]) == 2
    assert "share session SUB_A" in capsys.readouterr().out


def test_two_distinct_subagent_sessions_pass_the_provenance_check(gp, tmp_path, monkeypatch, capsys):
    root = setup(tmp_path, gp, monkeypatch, "SUB_A", "SUB_B")
    assert gp.main(["MNST", "--root", str(root)]) == 0
    out = capsys.readouterr().out
    assert "GATE_PITCH PASS MNST" in out and "no provenance" not in out
    assert h.log_lines(root)[-1]["facts"]["provenance"] == {"ticker": "SUB_A", "review": "SUB_B"}


def test_p0_file_warns_and_keeps_its_p0_result(gp, tmp_path, monkeypatch, capsys):
    root = h.make_root(tmp_path)
    h.put_research(root, gp.g, "MNST", text("MNST.md"), text("MNST-review.md"))
    monkeypatch.setattr(gp.g, "stock_quote", lambda s: h.fake_quote(65.98, 66.02))
    assert gp.main(["MNST", "--root", str(root)]) == 0          # no state.db at all: a P0 file never reads it
    assert "WARN no provenance (P0 format)" in capsys.readouterr().out


def test_v1_file_with_no_state_db_fails_closed_and_a_v1_review_without_header_is_refused(gp, tmp_path, monkeypatch, capsys):
    root = h.make_root(tmp_path)
    h.put_research(root, gp.g, "MNST", v1(text("MNST.md"), "SUB_A"), v1(text("MNST-review.md"), "SUB_B"))
    monkeypatch.setattr(gp.g, "stock_quote", lambda s: h.fake_quote(65.98, 66.02))
    assert gp.main(["MNST", "--root", str(root)]) == 2
    assert "state.db not found" in capsys.readouterr().out
    root = setup(tmp_path / "y", gp, monkeypatch, "SUB_A", "SUB_B")
    h.put_research(root, gp.g, "MNST", v1(text("MNST.md"), "SUB_A"), text("MNST-review.md"))   # review has no v1 header
    assert gp.main(["MNST", "--root", str(root)]) == 2
    assert "review file has no v1 header session_id" in capsys.readouterr().out
