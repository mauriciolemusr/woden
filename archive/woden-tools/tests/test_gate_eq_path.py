"""Share (EQ) path of the one order gate: ticker-first research + review, gate_pitch, gate_order --type EQ.

Every gate_order run is --dry-run --no-preview: nothing is previewed, placed or cancelled. The quote is fake.
"""
import subprocess
import sys

import pytest

import gate_helpers as h

pytestmark = pytest.mark.skipif(not h.available(), reason="Woden gate scripts not on this machine")

ACCOUNT = "1744"


@pytest.fixture(scope="module")
def gp():
    return h.load("gate_pitch")


@pytest.fixture(scope="module")
def go():
    return h.load("gate_order")


def text(name):
    return (h.FIXTURES / name).read_text(encoding="utf-8")


def validator(root, *args):
    p = subprocess.run([sys.executable, "-I", str(root / "scripts" / "validate_research.py"), *args], capture_output=True, text=True, timeout=60)
    return p.returncode, p.stdout


def setup(tmp_path, gp, monkeypatch, research=None, review=None, bid=65.98, ask=66.02):
    root = h.make_root(tmp_path)
    h.put_research(root, gp.g, "MNST", research if research is not None else text("MNST.md"),
                   review if review is not None else text("MNST-review.md"))
    monkeypatch.setattr(gp.g, "stock_quote", lambda s: h.fake_quote(bid, ask))
    return root


def pitch(gp, root, *extra):
    return gp.main(["MNST", "--root", str(root), *extra])


def order(go, root, *extra, sym="MNST", qty="1", limit="66.00"):
    argv = ["--account", ACCOUNT, "--symbol", sym, "--type", "EQ", "--action", "BUY", "--qty", qty, "--limit", limit,
            "--term", "DAY", "--reason", "test dry run only", "--dry-run", "--no-preview", "--root", str(root), *extra]
    return go.main(argv)


# ---- validator
def test_v2_research_and_review_validate(tmp_path):
    root = h.make_root(tmp_path)
    assert validator(root, str(h.FIXTURES / "MNST.md"))[0] == 0
    assert validator(root, "--review", str(h.FIXTURES / "MNST-review.md"))[0] == 0


@pytest.mark.parametrize("old,new,expect", [
    ('"status": "ACT_NOW"}', '"status": "MAYBE"}', "status must be one of"),
    ('"direction": "LONG", "conviction_pct": 58', '"direction": "SHORT", "conviction_pct": 58', "SHARES needs direction LONG"),
    ("VEHICLE: SHARES 1 @ 66.00", "VEHICLE: SHARES 1", "SHARES needs a whole share count and a limit"),
    ("because horizon is months, IV rank is high (options expensive), the options sleeve is above 20 percent", "because short", "needs 'because"),
    ("## Thesis", "## Notes", "section missing (heading '## Thesis')"),
    ("- Against:", "- Risk:", "needs 'Against:'"),
    ('"sym": "MNST"', '"sym": "XYZ"', "!= the file's symbol"),
    ("- Side: call (long shares)", "- Side: put", "does not match direction"),
])
def test_v2_research_rejects(tmp_path, old, new, expect):
    root = h.make_root(tmp_path)
    f = tmp_path / "MNST.md"
    f.write_text(text("MNST.md").replace(old, new, 1), encoding="utf-8")
    rc, out = validator(root, str(f))
    assert rc == 1 and expect in out


def test_v2_research_without_vehicle_or_json_is_not_a_pass(tmp_path):
    root = h.make_root(tmp_path)
    f = tmp_path / "MNST.md"
    f.write_text(text("MNST.md").split("## Verdict")[0], encoding="utf-8")  # no JSON block, no VEHICLE: legacy rules apply and fail
    rc, out = validator(root, str(f))
    assert rc == 1


def test_vehicle_forms_parse(gp, tmp_path):
    root = h.make_root(tmp_path)
    sys.path.insert(0, str(root / "scripts"))
    vr = h.load("validate_research")
    assert vr.parse_vehicle("VEHICLE: CALL 142 2026-12-18 x2 @ 4.10 -- because the catalyst is dated inside the expiry")[0] == {
        "type": "OPTN", "right": "CALL", "strike": 142.0, "expiry": "2026-12-18", "qty": 2, "limit": 4.1}
    assert vr.parse_vehicle("VEHICLE: PUT 90 2026-12-18 -- because the view is bearish and a cash account cannot short")[0]["right"] == "PUT"
    assert vr.parse_vehicle("VEHICLE: NONE -- because no edge on the move versus the implied move")[0] == {"type": "NONE"}
    assert vr.parse_vehicle("VEHICLE: SHARES 0 @ 5 -- because zero shares is nothing")[0] is None


# ---- gate_pitch
def test_pitch_passes_a_one_share_play_and_carries_the_vehicle(gp, tmp_path, monkeypatch, capsys):
    root = setup(tmp_path, gp, monkeypatch)
    assert pitch(gp, root, "--type", "EQ") == 0
    out = capsys.readouterr().out
    assert "GATE_PITCH PASS MNST" in out and "vehicle=EQ 1 sh @ 66.0" in out
    rec = h.log_lines(root)[-1]
    assert rec["result"] == "PASS" and rec["vehicle"] == {"type": "EQ", "qty": 1, "limit": 66.0}
    assert rec["facts"]["quote"]["spread_pct"] == pytest.approx(0.06, abs=0.01)


def test_pitch_type_assertion_fails_on_a_different_vehicle(gp, tmp_path, monkeypatch, capsys):
    root = setup(tmp_path, gp, monkeypatch)
    assert pitch(gp, root, "--type", "OPTN") == 2
    assert "--type OPTN but the research file's vehicle is EQ" in capsys.readouterr().out


def test_pitch_fails_closed_with_no_live_quote(gp, tmp_path, monkeypatch, capsys):
    root = setup(tmp_path, gp, monkeypatch)
    monkeypatch.setattr(gp.g, "stock_quote", lambda s: (None, None, "quote pull failed: down"))
    assert pitch(gp, root) == 2
    assert "quote pull failed" in capsys.readouterr().out


@pytest.mark.parametrize("bid,ask", [(None, 66.02), (0, 66.02), (66.10, 66.02)])
def test_pitch_fails_closed_on_an_unusable_bid_ask(gp, tmp_path, monkeypatch, capsys, bid, ask):
    root = setup(tmp_path, gp, monkeypatch)
    monkeypatch.setattr(gp.g, "stock_quote", lambda s: ({"All": {"bid": bid, "ask": ask, "lastTrade": 66.0}, "dateTime": "t"}, 1.0, None))
    assert pitch(gp, root) == 2
    assert "no valid live bid/ask" in capsys.readouterr().out


def test_pitch_refuses_a_limit_at_the_ask(gp, tmp_path, monkeypatch, capsys):
    root = setup(tmp_path, gp, monkeypatch, research=text("MNST.md").replace("SHARES 1 @ 66.00", "SHARES 1 @ 66.02"))
    assert pitch(gp, root) == 2
    assert "at or above the live ask" in capsys.readouterr().out


def test_pitch_refuses_status_no_and_vehicle_none(gp, tmp_path, monkeypatch, capsys):
    no = text("MNST.md").replace('"status": "ACT_NOW"', '"status": "NO"').replace(
        "VEHICLE: SHARES 1 @ 66.00 -- because horizon", "VEHICLE: NONE -- because horizon")
    root = setup(tmp_path, gp, monkeypatch, research=no)
    assert pitch(gp, root) == 2
    assert "research status is NO" in capsys.readouterr().out


def test_pitch_refuses_when_the_review_is_an_option_style_review(gp, tmp_path, monkeypatch, capsys):
    root = setup(tmp_path, gp, monkeypatch, review=text("GME-review.md"))
    assert pitch(gp, root) == 2
    assert "review" in capsys.readouterr().out


def test_pitch_refuses_agree_with_a_different_vehicle(gp, tmp_path, monkeypatch, capsys):
    other = text("MNST-review.md").replace("VEHICLE: SHARES 1 @ 66.00 -- because the view is months long",
                                           "VEHICLE: CALL 70 2027-03-19 -- because the view is months long")
    root = setup(tmp_path, gp, monkeypatch, review=other)
    assert pitch(gp, root) == 2
    assert "says AGREE but its own vehicle" in capsys.readouterr().out


def test_pitch_refuses_a_disagree_review(gp, tmp_path, monkeypatch, capsys):
    root = setup(tmp_path, gp, monkeypatch, review=text("MNST-review.md").replace("Verdict: AGREE", "Verdict: DISAGREE"))
    assert pitch(gp, root) == 2
    assert "review verdict is DISAGREE" in capsys.readouterr().out


def test_pitch_type_eq_on_a_legacy_option_file_fails(gp, tmp_path, monkeypatch, capsys):
    root = h.make_root(tmp_path)
    h.put_research(root, gp.g, "GME", text("GME.md"), text("GME-review.md"))
    monkeypatch.setattr(gp.g, "stock_quote", lambda s: h.fake_quote(24.0, 24.05))
    assert gp.main(["GME", "--type", "EQ", "--root", str(root)]) == 2
    assert "a 12-section option file" in capsys.readouterr().out


# ---- gate_order --type EQ
def passed(gp, go, tmp_path, monkeypatch, **kw):
    root = setup(tmp_path, gp, monkeypatch, **kw)
    assert pitch(gp, root) == 0
    h.approve(root, gp.g, "MNST")
    monkeypatch.setattr(go.g, "stock_quote", lambda s: h.fake_quote(65.98, 66.02))
    return root


def test_one_share_eq_dry_run_passes(gp, go, tmp_path, monkeypatch, capsys):
    root = passed(gp, go, tmp_path, monkeypatch)
    capsys.readouterr()
    assert order(go, root) == 0
    out = capsys.readouterr().out
    assert "DRY-RUN OK BUY MNST x1 @ 66.00" in out and "SPREAD: bid 65.9800 / ask 66.0200" in out
    rec = h.log_lines(root)[-1]
    assert rec["result"] == "DRY_RUN_OK" and rec["facts"]["pitch_vehicle"] == "EQ 1 sh" and rec["order"]["type"] == "EQ"


@pytest.mark.parametrize("qty,expect", [("2", "covers EQ 1 sh"), ("0", "--qty must be a whole number"), ("1.5", "--qty must be a whole number")])
def test_eq_order_with_a_different_qty_is_refused(gp, go, tmp_path, monkeypatch, capsys, qty, expect):
    root = passed(gp, go, tmp_path, monkeypatch)
    capsys.readouterr()
    assert order(go, root, qty=qty) == 3
    assert expect in capsys.readouterr().out


def test_option_order_after_an_eq_pass_is_refused(gp, go, tmp_path, monkeypatch, capsys):
    root = passed(gp, go, tmp_path, monkeypatch)
    capsys.readouterr()
    monkeypatch.setattr(go.g, "option_quote", lambda *a: (1.0, 1.2, None))
    rc = go.main(["--account", ACCOUNT, "--symbol", "MNST", "--type", "OPTN", "--right", "CALL", "--strike", "70", "--expiry", "2027-03-19",
                  "--action", "BUY_OPEN", "--qty", "1", "--limit", "1.10", "--term", "DAY", "--reason", "test dry run only",
                  "--dry-run", "--no-preview", "--root", str(root)])
    assert rc == 3 and "covers EQ 1 sh" in capsys.readouterr().out


def test_eq_order_with_strike_or_expiry_is_refused(gp, go, tmp_path, monkeypatch, capsys):
    root = passed(gp, go, tmp_path, monkeypatch)
    capsys.readouterr()
    assert order(go, root, "--strike", "70") == 3
    assert "EQ takes no --right, --strike or --expiry" in capsys.readouterr().out


def test_eq_order_with_no_live_quote_fails_closed(gp, go, tmp_path, monkeypatch, capsys):
    root = passed(gp, go, tmp_path, monkeypatch)
    capsys.readouterr()
    monkeypatch.setattr(go.g, "stock_quote", lambda s: (None, None, "quote pull failed: down"))
    assert order(go, root) == 3
    assert "fail closed" in capsys.readouterr().out


def test_eq_order_at_the_ask_is_refused(gp, go, tmp_path, monkeypatch, capsys):
    root = passed(gp, go, tmp_path, monkeypatch)
    capsys.readouterr()
    assert order(go, root, limit="66.02") == 3
    assert "outside the live spread" in capsys.readouterr().out


def test_eq_order_without_a_yes_is_refused(gp, go, tmp_path, monkeypatch, capsys):
    root = setup(tmp_path, gp, monkeypatch)
    assert pitch(gp, root) == 0
    monkeypatch.setattr(go.g, "stock_quote", lambda s: h.fake_quote(65.98, 66.02))
    capsys.readouterr()
    assert order(go, root) == 3
    assert "no explicit-yes approval" in capsys.readouterr().out


def test_a_pass_without_a_vehicle_never_covers_shares(go, tmp_path, monkeypatch, capsys):
    root = h.make_root(tmp_path)
    h.approve(root, go.g, "MNST")
    import json
    import time
    (root / "workspace/governance/gate-log.jsonl").write_text(
        json.dumps({"gate": "pitch", "sym": "MNST", "result": "PASS", "epoch": time.time(), "token": "old"}) + "\n")
    monkeypatch.setattr(go.g, "stock_quote", lambda s: h.fake_quote(65.98, 66.02))
    assert order(go, root) == 3
    assert "covers OPTN (legacy file)" in capsys.readouterr().out


def test_gme_shares_need_mauricios_yes_today(gp, go, tmp_path, monkeypatch, capsys):
    gme = text("MNST.md").replace("MNST (Monster Beverage)", "GME (GameStop)").replace('"sym": "MNST"', '"sym": "GME"')
    gme_rev = text("MNST-review.md").replace("MNST (Monster Beverage)", "GME (GameStop)").replace('"sym": "MNST"', '"sym": "GME"').replace("MNST.md", "GME.md")
    root = h.make_root(tmp_path)
    h.put_research(root, gp.g, "GME", gme, gme_rev)
    monkeypatch.setattr(gp.g, "stock_quote", lambda s: h.fake_quote(65.98, 66.02))
    assert gp.main(["GME", "--root", str(root)]) == 0
    monkeypatch.setattr(go.g, "stock_quote", lambda s: h.fake_quote(65.98, 66.02))
    capsys.readouterr()
    assert order(go, root, sym="GME") == 3  # no yes line for GME today
    assert "no explicit-yes approval line for GME" in capsys.readouterr().out
    h.approve(root, go.g, "GME", quote="I never said yes")  # a refusal does not count
    assert order(go, root, sym="GME") == 3
    h.approve(root, go.g, "GME", quote="yes buy the shares")
    assert order(go, root, sym="GME") == 0
