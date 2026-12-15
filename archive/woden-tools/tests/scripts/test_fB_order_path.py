"""Lane fB: every order goes through gate_order.py; an approved test order carries a decision id.

Scripts live in the Woden profile (not in git); tests skip if they are missing.
FAKES ONLY: `g.etrade` and `g.stock_quote` are replaced. No order is previewed, placed or cancelled.
"""
import importlib.util
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

SCRIPTS = Path("C:/Users/you/AppData/Local/hermes/profiles/woden/scripts")
pytestmark = pytest.mark.skipif(
    not all((SCRIPTS / n).is_file() for n in ("gate_order.py", "governance_audit.py", "gov_common.py")),
    reason="Woden scripts not on this machine",
)


def _load(name):
    sys.path.insert(0, str(SCRIPTS))
    try:
        spec = importlib.util.spec_from_file_location(name + "_fB", SCRIPTS / (name + ".py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        sys.path.pop(0)


@pytest.fixture(scope="module")
def go():
    return _load("gate_order")


@pytest.fixture(scope="module")
def audit():
    return _load("governance_audit")


def q(bid, ask, age=1.0):
    return ({"All": {"bid": bid, "ask": ask}}, age, None)


class FakeEtrade:
    """Stands in for g.etrade: records every call, replies with fixed JSON. Nothing leaves the process."""

    def __init__(self, order_id=229, cancel_ok=True):
        self.calls, self.order_id, self.cancel_ok = [], order_id, cancel_ok

    def __call__(self, args, timeout=90):
        self.calls.append(list(args))
        if args[0] == "preview":
            return {"ok": True, "data": {"previewId": "777"}}
        if args[0] == "place":
            return {"ok": True, "data": {"orderId": self.order_id}}
        if args[0] == "cancel":
            return {"ok": self.cancel_ok, "data": {"orderId": self.order_id}}
        if args[0] == "work-order":
            return {"ok": True, "data": {"orderIds": [self.order_id], "state": "filled", "filledQty": 1, "steps": []}}
        return {"ok": False}

    def names(self):
        return [c[0] for c in self.calls]


def make_root(tmp_path, go, decision_line=None, buy_approval=False):
    root = tmp_path / "woden"
    (root / "workspace" / "governance").mkdir(parents=True)
    (root / "fleet").mkdir()
    day = go.g.now().date().isoformat()
    lines = []
    if decision_line:
        lines.append(decision_line.replace("{day}", day))
    if buy_approval:
        lines.append('- %s 09:00 | TEST | Owner: "yes buy it" | Meaning: approved' % day)
        (root / "workspace" / "governance" / "gate-log.jsonl").write_text(
            json.dumps({"gate": "pitch", "sym": "TEST", "result": "PASS", "epoch": time.time(), "token": "t",
                        "vehicle": {"type": "EQ", "qty": 1, "limit": 10.05}}) + "\n")
    (root / "fleet" / "decisions.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return root, day


TEST_LINE = ('- {day} 23:12 CDT | order path test | Owner: "u can set up a buy order outside market hours and then cancel it" '
             '| Meaning: test place+cancel with a 1-share DAY limit at $1.00, cancel at once | To: woden | Logged by: woden')


def log_rows(root):
    p = root / "workspace" / "governance" / "gate-log.jsonl"
    return [json.loads(x) for x in p.read_text().splitlines()]


def run_gate(go, root, monkeypatch, capsys, fake, quote, *, sym="MNST", action="BUY", qty="1", limit="1.00",
             extra=(), dry=False):
    monkeypatch.setattr(go.g, "etrade", fake)
    monkeypatch.setattr(go.g, "stock_quote", lambda s: quote)
    argv = ["--account", "1744", "--symbol", sym, "--type", "EQ", "--action", action, "--qty", qty,
            "--limit", limit, "--term", "DAY", "--reason", "fB test run reason", "--root", str(root), *extra]
    if dry:
        argv.append("--dry-run")
    rc = go.main(argv)
    return rc, capsys.readouterr().out


# ---- gate_order: normal order places only with a gate token -------------------------------------------


def test_a_normal_order_goes_to_work_order_with_a_gate_token(go, tmp_path, monkeypatch, capsys):
    root, _ = make_root(tmp_path, go, buy_approval=True)
    fake = FakeEtrade(order_id=901)
    rc, out = run_gate(go, root, monkeypatch, capsys, fake, q(10.0, 10.1), sym="TEST", limit="10.05")
    assert rc == 0 and "GATE_ORDER PLACED" in out and "orderId=901" in out
    assert fake.names() == ["work-order"]  # one step; a normal order is never cancelled by the gate
    rows = log_rows(root)
    auth = next(r for r in rows if r["result"] == "WORK_AUTHORIZED")
    args = fake.calls[0]
    assert args[args.index("--gate-token") + 1] == auth["work_token"]
    assert args[args.index("--max-price") + 1] == "10.05"
    placed = next(r for r in rows if r["result"] == "PLACED")
    assert placed["orderId"] == 901 and placed["gate"] == "order" and not placed["facts"].get("test_order")
    assert rows[-1]["result"] == "WORK_DONE"


def test_dry_run_never_authorizes_a_place(go, tmp_path, monkeypatch, capsys):
    root, _ = make_root(tmp_path, go, buy_approval=True)
    fake = FakeEtrade()
    rc, _ = run_gate(go, root, monkeypatch, capsys, fake, q(10.0, 10.1), sym="TEST", limit="10.05", dry=True)
    assert rc == 0 and fake.names() == ["preview"]
    assert all(r["result"] != "PLACE_AUTHORIZED" for r in log_rows(root))


def test_the_token_gate_gate_order_writes_is_the_one_the_repo_work_order_check_accepts(go, tmp_path, monkeypatch, capsys):
    """The two sides agree on the record format: gate_order's record satisfies work_order.verify_authorization."""
    from woden_etrade import clock, work_order
    from woden_etrade.errors import UsageError

    root, _ = make_root(tmp_path, go, buy_approval=True)
    fake = FakeEtrade()
    run_gate(go, root, monkeypatch, capsys, fake, q(10.0, 10.1), sym="TEST", limit="10.05")
    token = next(r for r in log_rows(root) if r["result"] == "WORK_AUTHORIZED")["work_token"]
    monkeypatch.setenv("WODEN_GATE_LOG", str(root / "workspace" / "governance" / "gate-log.jsonl"))
    monkeypatch.setattr(clock, "now", lambda: datetime.now(timezone.utc))
    job = work_order.make_job(symbol="TEST", type="EQ", side="BUY", qty=1, max_price="10.05")
    work_order.verify_authorization(job, "1744", token)
    for bad_job, account, tok in (
        (job, "1744", "not-the-token"),
        (job, "9999", token),
        (work_order.make_job(symbol="TEST", type="EQ", side="BUY", qty=1, max_price="10.06"), "1744", token),
        (work_order.make_job(symbol="TEST", type="EQ", side="BUY", qty=2, max_price="10.05"), "1744", token),
        (work_order.make_job(symbol="TEST", type="EQ", side="SELL", qty=1, min_price="10.05"), "1744", token),
    ):
        with pytest.raises(UsageError):
            work_order.verify_authorization(bad_job, account, tok)


# ---- gate_order: the approved test order --------------------------------------------------------------


def test_an_approved_test_order_is_placed_cancelled_and_logged_with_its_decision_id(go, tmp_path, monkeypatch, capsys):
    root, day = make_root(tmp_path, go, decision_line=TEST_LINE)
    fake = FakeEtrade(order_id=229)
    decision = day + "-2312"
    rc, out = run_gate(go, root, monkeypatch, capsys, fake, q(45.0, 45.1),
                       extra=("--test-order", "--decision", decision))
    assert rc == 0, out
    assert fake.names() == ["preview", "place", "cancel"]
    assert fake.calls[2][-2:] == ["--order-id", "229"]
    rows = log_rows(root)
    assert [r["result"] for r in rows] == ["PLACE_AUTHORIZED", "PLACED", "TEST_CANCELLED"]
    placed = rows[1]
    assert placed["facts"]["test_order"] is True and placed["facts"]["decision_id"] == decision
    assert placed["orderId"] == 229
    assert "TEST ORDER CANCELLED" in out


def test_a_failed_test_cancel_is_loud(go, tmp_path, monkeypatch, capsys):
    root, day = make_root(tmp_path, go, decision_line=TEST_LINE)
    fake = FakeEtrade(order_id=230, cancel_ok=False)
    rc, out = run_gate(go, root, monkeypatch, capsys, fake, q(45.0, 45.1),
                       extra=("--test-order", "--decision", day + "-2312"))
    assert rc == 6 and "cancel it by hand NOW" in out
    assert log_rows(root)[-1]["result"] == "TEST_CANCEL_FAILED"


@pytest.mark.parametrize("name,kw,extra,why", [
    ("no decision id", {}, ("--test-order",), "decision id must look like"),
    ("unknown decision", {}, ("--test-order", "--decision", "2020-01-01-0000"), "no line starts with"),
    ("decision without --test-order", {}, ("--decision", "2026-11-08-2312"), "only for --test-order"),
    ("limit near market", {"limit": "40.00"}, ("--test-order", "--decision", "{day}-2312"), "not far from market"),
    ("qty 2", {"qty": "2"}, ("--test-order", "--decision", "{day}-2312"), "--qty 1"),
    ("sell", {"action": "SELL"}, ("--test-order", "--decision", "{day}-2312"), "BUY only"),
])
def test_a_test_order_that_breaks_a_rule_is_refused_and_sends_nothing(go, tmp_path, monkeypatch, capsys, name, kw, extra, why):
    root, day = make_root(tmp_path, go, decision_line=TEST_LINE)
    fake = FakeEtrade()
    extra = tuple(x.replace("{day}", day) for x in extra)
    rc, out = run_gate(go, root, monkeypatch, capsys, fake, q(45.0, 45.1), extra=extra, **kw)
    assert rc == 3 and why in out
    assert fake.calls == []
    assert log_rows(root)[-1]["result"] == "REFUSED"


def test_a_decision_line_without_owner_words_or_the_word_test_is_not_a_test_approval(go, tmp_path):
    root, day = make_root(tmp_path, go, decision_line='- {day} 23:12 CDT | MNST | Owner: "yes buy it" | Meaning: approved | To: x')
    line, why = go.approved_test_decision(str(root / "fleet" / "decisions.md"), day + "-2312", go.g.now())
    assert line is None and "does not say it is a test" in why
    (root / "fleet" / "decisions.md").write_text('- %s 23:12 CDT | order path test | Meaning: test only | To: woden\n' % day)
    line, why = go.approved_test_decision(str(root / "fleet" / "decisions.md"), day + "-2312", go.g.now())
    assert line is None and "no quoted Owner words" in why


# ---- governance_audit: TEST vs VIOLATION ---------------------------------------------------------------


def audit_orders(audit, monkeypatch, root, logrecs, oid="229"):
    order = {"orderId": oid, "action": "BUY", "symbol": "MNST", "limitPrice": 1.0, "status": "CANCELLED",
             "placedTime": "2026-11-09T00:12:24-05:00", "quantity": {"ordered": 1}}
    monkeypatch.setattr(audit.g, "etrade", lambda *a, **k: {"ok": True, "data": {"orders": [order]}})
    return audit.check_orders(audit.g.root_paths(str(root)), "2026-11-09", None, logrecs)


def placed_record(oid=229, **facts):
    return {"gate": "order", "result": "PLACED", "orderId": oid, "ts": "2026-11-08T23:12:24-06:00", "facts": facts}


def test_audit_reports_an_approved_test_order_as_test_not_violation(go, audit, tmp_path, monkeypatch):
    root, day = make_root(tmp_path, go, decision_line=TEST_LINE)
    rec = placed_record(test_order=True, decision_id=day + "-2312")
    out = audit_orders(audit, monkeypatch, root, [rec])
    assert out["violations"] == [] and out["buys"] == []  # no research-file check for a test
    assert len(out["tests"]) == 1 and out["tests"][0].startswith("TEST (approved: %s-2312)" % day)


def test_audit_keeps_an_order_with_no_gate_record_as_violation(go, audit, tmp_path, monkeypatch):
    root, _ = make_root(tmp_path, go, decision_line=TEST_LINE)
    out = audit_orders(audit, monkeypatch, root, [])
    assert len(out["violations"]) == 1 and "NO gate_order record" in out["violations"][0]
    assert out["tests"] == [] and len(out["buys"]) == 1


def test_audit_keeps_a_test_record_with_no_valid_decision_as_violation(go, audit, tmp_path, monkeypatch):
    root, day = make_root(tmp_path, go, decision_line=TEST_LINE)
    for facts, why in (({"test_order": True}, "no decision id"),
                       ({"test_order": True, "decision_id": "2020-01-01-0000"}, "not in decisions.md")):
        out = audit_orders(audit, monkeypatch, root, [placed_record(**facts)])
        assert len(out["violations"]) == 1 and why in out["violations"][0] and out["tests"] == []


def test_audit_treats_a_decision_id_on_a_non_test_record_as_a_normal_gate_order(go, audit, tmp_path, monkeypatch):
    root, day = make_root(tmp_path, go, decision_line=TEST_LINE)
    out = audit_orders(audit, monkeypatch, root, [placed_record(decision_id=day + "-2312")])
    assert out["tests"] == [] and len(out["ok"]) == 1 and out["violations"] == []
