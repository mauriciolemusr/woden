"""gate_pitch reads the memory register and the portfolio-fit file (lane reg, blueprint 2d + 1f).

Scratch --root only. The live register is never touched. The quote is fake; nothing reaches E*TRADE.
"""
import datetime as dt
import json

import pytest

import gate_helpers as h

pytestmark = pytest.mark.skipif(not h.available() or not (h.SCRIPTS / "memory_register.py").is_file(),
                                reason="Woden gate scripts not on this machine")


@pytest.fixture(scope="module")
def gp():
    return h.load("gate_pitch")


def text(name):
    return (h.FIXTURES / name).read_text(encoding="utf-8")


def setup(tmp_path, gp, monkeypatch):
    root = h.make_root(tmp_path)
    h.put_research(root, gp.g, "MNST", text("MNST.md"), text("MNST-review.md"))
    monkeypatch.setattr(gp.g, "stock_quote", lambda s: h.fake_quote(65.98, 66.02))
    return root


def put_item(root, **kw):
    today = dt.date.today()
    it = {"id": "MEM-0001", "kind": "pause", "scope": {"type": "ticker", "value": "MNST"}, "text": "not buying MNST rn",
          "quote": "dont buy mnst rn", "decision_ref": today.isoformat() + " 09:00", "effect": ["no_new_pitch", "research_only"],
          "created": today.isoformat(), "expires": {"date": (today + dt.timedelta(days=5)).isoformat(), "event": None}, "status": "active"}
    it.update(kw)
    st = root / "workspace" / "state"
    st.mkdir(parents=True, exist_ok=True)
    (st / "memory-register.json").write_text(json.dumps({"items": [it], "history": [], "meta": {}}))
    return it


def test_active_pause_refuses_with_id_and_expiry_and_expired_pause_is_ignored(gp, tmp_path, monkeypatch, capsys):
    root = setup(tmp_path, gp, monkeypatch)
    it = put_item(root)
    assert gp.main(["MNST", "--root", str(root)]) == 2
    out = capsys.readouterr().out
    assert "GATE_PITCH REFUSED MNST" in out and "MEM-0001" in out and it["expires"]["date"] in out and "dont buy mnst rn" in out
    assert h.log_lines(root)[-1]["result"] == "REFUSED"
    put_item(root, expires={"date": (dt.date.today() - dt.timedelta(days=1)).isoformat(), "event": None})   # expired by code, still in items[]
    assert gp.main(["MNST", "--root", str(root)]) == 0
    assert "GATE_PITCH PASS MNST" in capsys.readouterr().out
    put_item(root, scope={"type": "ticker", "value": "GME"})                                             # another ticker: no effect
    assert gp.main(["MNST", "--root", str(root)]) == 0


def test_fit_file_does_not_fit_refuses_and_a_missing_one_only_warns(gp, tmp_path, monkeypatch, capsys):
    root = setup(tmp_path, gp, monkeypatch)
    assert gp.main(["MNST", "--root", str(root)]) == 0
    assert "WARN no MNST-fit.json" in capsys.readouterr().out                                        # REQUIRE_FIT is off
    folder = root / "workspace" / "research" / "daily" / gp.g.current_session_day().isoformat()
    (folder / "MNST-fit.json").write_text(json.dumps({"result": "DOES_NOT_FIT", "notes": ["options sleeve over the 20% cap"]}))
    assert gp.main(["MNST", "--root", str(root)]) == 2
    assert "REFUSED by portfolio-fit" in capsys.readouterr().out
    (folder / "MNST-fit.json").write_text(json.dumps({"result": "FITS_WITH_NOTE", "notes": ["cushion"]}))
    assert gp.main(["MNST", "--root", str(root)]) == 0
    monkeypatch.setattr(gp, "REQUIRE_FIT", True)
    (folder / "MNST-fit.json").unlink()
    assert gp.main(["MNST", "--root", str(root)]) == 2 and "REQUIRE_FIT is on" in capsys.readouterr().out
