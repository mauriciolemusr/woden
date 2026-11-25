"""Option path of the order gate: legacy 12-section research + review, gate_pitch, gate_order OPTN.

These cases ran BEFORE and AFTER the vehicle-neutral change (item 2, 2026-11-06). They must stay green.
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


def validator(root, *args):
    p = subprocess.run([sys.executable, "-I", str(root / "scripts" / "validate_research.py"), *args], capture_output=True, text=True, timeout=60)
    return p.returncode, p.stdout


def legacy_setup(tmp_path, gp, monkeypatch, bid=0.80, ask=0.95):
    root = h.make_root(tmp_path)
    h.put_research(root, gp.g, "GME", (h.FIXTURES / "GME.md").read_text(encoding="utf-8"), (h.FIXTURES / "GME-review.md").read_text(encoding="utf-8"))
    monkeypatch.setattr(gp.g, "stock_quote", lambda s: h.fake_quote(24.00, 24.05))
    monkeypatch.setattr(gp.g, "option_quote", lambda *a: (bid, ask, None))
    return root


def order(go, root, *extra, qty="1", limit="0.875", action="BUY_OPEN"):
    argv = ["--account", ACCOUNT, "--symbol", "GME", "--type", "OPTN", "--right", "CALL", "--strike", "25", "--expiry", "2026-12-18",
            "--action", action, "--qty", qty, "--limit", limit, "--term", "DAY", "--reason", "test dry run only",
            "--dry-run", "--no-preview", "--root", str(root), *extra]
    return go.main(argv)


def test_legacy_files_validate(tmp_path):
    root = h.make_root(tmp_path)
    assert validator(root, str(h.FIXTURES / "GME.md"))[0] == 0
    assert validator(root, "--review", str(h.FIXTURES / "GME-review.md"))[0] == 0


def test_legacy_file_without_thesis_still_fails(tmp_path):
    root = h.make_root(tmp_path)
    text = (h.FIXTURES / "GME.md").read_text(encoding="utf-8")
    broken = tmp_path / "GME.md"
    broken.write_text(text.replace("## 9. Thesis", "## 9. Notes"), encoding="utf-8")
    rc, out = validator(root, str(broken))
    assert rc == 1 and "9. Thesis" in out


def test_gate_pitch_passes_a_legacy_option_file(gp, tmp_path, monkeypatch, capsys):
    root = legacy_setup(tmp_path, gp, monkeypatch)
    assert gp.main(["GME", "--root", str(root)]) == 0
    assert "GATE_PITCH PASS GME" in capsys.readouterr().out
    assert h.log_lines(root)[-1]["result"] == "PASS"


def test_option_buy_after_a_legacy_pass_reaches_dry_run_ok(gp, go, tmp_path, monkeypatch, capsys):
    root = legacy_setup(tmp_path, gp, monkeypatch)
    assert gp.main(["GME", "--root", str(root)]) == 0
    h.approve(root, gp.g, "GME")
    monkeypatch.setattr(go.g, "option_quote", lambda *a: (0.80, 0.95, None))
    assert order(go, root) == 0
    assert h.log_lines(root)[-1]["result"] == "DRY_RUN_OK"
    assert "SPREAD:" not in capsys.readouterr().out  # no quote check in the gate (11/25)


def test_option_price_at_the_ask_is_only_a_cap(gp, go, tmp_path, monkeypatch, capsys):
    # 2026-11-25 (owner 11/24 23:47): gate_order checks the approval once. work-order does the price check.
    root = legacy_setup(tmp_path, gp, monkeypatch)
    gp.main(["GME", "--root", str(root)])
    h.approve(root, gp.g, "GME")
    assert order(go, root, limit="0.95") == 0


def test_option_buy_with_no_pass_or_no_yes_is_refused(gp, go, tmp_path, monkeypatch, capsys):
    root = legacy_setup(tmp_path, gp, monkeypatch)
    assert order(go, root) == 3
    out = capsys.readouterr().out
    assert "no GATE_PITCH PASS" in out and "no explicit-yes approval" in out


def test_option_gate_does_not_read_a_quote(gp, go, tmp_path, monkeypatch, capsys):
    # 2026-11-25 (owner 11/24 23:47): gate_order checks the approval once. work-order does the price check.
    root = legacy_setup(tmp_path, gp, monkeypatch, bid=None, ask=None)
    gp.main(["GME", "--root", str(root)])
    h.approve(root, gp.g, "GME")
    monkeypatch.setattr(go.g, "option_quote", lambda *a: (None, None, "chain pull failed: down"))
    assert order(go, root) == 0
