"""Offline tests for trade.py (one-step buy / sell_now) and the owner-trade path of gate_order.py.

Both scripts live outside this repo (Woden profile). Tests skip if they are missing.
E*TRADE is mocked: `gov_common.etrade`, `stock_quote` and `option_quote` are replaced. NOTHING is ever placed:
the fake `etrade` raises AssertionError if it is called with `place`, except in the one test that passes --place on purpose
(still a mock: no network).
"""
import datetime as dt
import importlib.util
import json
import sys
import time
from pathlib import Path

import pytest

SCRIPTS = Path("C:/Users/you/AppData/Local/hermes/profiles/woden/scripts")
FIX = Path(__file__).parent / "fixtures"
pytestmark = pytest.mark.skipif(
    not all((SCRIPTS / n).is_file() for n in ("trade.py", "gate_order.py", "gov_common.py")),
    reason="Woden scripts not on this machine",
)


def _load(name):
    sys.path.insert(0, str(SCRIPTS))
    spec = importlib.util.spec_from_file_location(name + "_trade_test", SCRIPTS / (name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def tr():
    return _load("trade")


@pytest.fixture(scope="module")
def go():
    return _load("gate_order")


TNOW = dt.datetime(2026, 11, 9, 10, 0).astimezone()
DAY = "2026-11-09"


def line(day, hm, topic, quote, meaning):
    return '- %s %s CT | %s | Owner: "%s" | Meaning: %s | To: woden | Logged by: woden\n' % (day, hm, topic, quote, meaning)


def decisions(tmp_path, *lines):
    p = tmp_path / "decisions.md"
    p.write_text("".join(lines), encoding="utf-8")
    return str(p)


# ---------------------------------------------------------------- limit rule
@pytest.mark.parametrize("bid,ask,side,kind,want", [
    (10.00, 10.10, "BUY", "EQ", 10.05),      # mid
    (46.51, 46.52, "BUY", "EQ", 46.51),      # one-cent spread: buy rests at the bid
    (46.51, 46.52, "SELL", "EQ", 46.52),     # one-cent spread: sale rests at the ask
    (10.00, 10.03, "BUY", "EQ", 10.01),      # no exact mid: nearest tick inside, buy takes the lower one
    (10.00, 10.03, "SELL", "EQ", 10.02),     # sale takes the higher one
    (3.00, 3.20, "BUY", "OPTN", 3.10),       # option over $3 ticks by 5 cents
    (1.80, 1.86, "SELL", "OPTN", 1.83),      # option under $3 ticks by 1 cent
])
def test_pick_limit_stays_strictly_inside_or_on_own_side(tr, bid, ask, side, kind, want):
    lim, _ = tr.pick_limit(bid, ask, side, kind)
    assert lim == pytest.approx(want)
    if ask - bid > 0.0101:
        assert bid < lim < ask  # never at either edge on a wide spread


# -------------------------------------------------------- live position match
def _positions():
    return json.loads((FIX / "ps_portfolio.json").read_text())["PortfolioResponse"]["AccountPortfolio"][0]["Position"]


def test_find_position_option_by_description_and_by_fields(tr):
    pos = _positions()
    hit = tr.find_position(pos, "GME", "OPTN", "CALL", "25", "2026-12-18")  # expiry read from "GME Dec 18 2026 $25 Call"
    assert hit and tr.held_qty(hit) == 6
    assert tr.find_position(pos, "GME", "OPTN", "CALL", "30", "2026-12-18") is None   # other strike
    assert tr.find_position(pos, "GME", "OPTN", "PUT", "25", "2026-12-18") is None    # other right
    assert tr.find_position(pos, "GME", "OPTN", "CALL", "25", "2027-01-15") is None   # other expiry
    p2 = [{"quantity": 2, "positionType": "LONG",
           "Product": {"symbol": "X", "securityType": "OPTN", "callPut": "PUT", "strikePrice": 5.5,
                       "expiryYear": 2026, "expiryMonth": 12, "expiryDay": 18}}]
    assert tr.find_position(p2, "X", "OPTN", "PUT", "5.5", "2026-12-18")


def test_find_position_equity_and_short_ignored(tr):
    pos = _positions()
    assert tr.held_qty(tr.find_position(pos, "MNST", "EQ")) == 1
    assert tr.find_position(pos, "TSLA", "EQ") is None
    short = [{"quantity": 3, "positionType": "SHORT", "Product": {"symbol": "ZZ", "securityType": "EQ"}}]
    assert tr.find_position(short, "ZZ", "EQ") is None


# ------------------------------------------------- owner yes line (gate_order)
GOOD = line(DAY, "09:00", "GME sell", "yes, sell", "approved sale of 6 GME Dec18 25C today")


@pytest.mark.parametrize("text,sym,side,qty,ok", [
    (GOOD, "GME", "SELL", 6, True),
    (GOOD, "GME", "SELL", 25, False),   # 25 is the strike, not a qty
    (GOOD, "GME", "SELL", 5, False),    # different qty
    (GOOD, "GME", "BUY", 6, False),     # different side
    (GOOD, "MNST", "SELL", 6, False),   # different symbol
    (line("2026-11-08", "09:00", "GME sell", "yes, sell", "approved sale of 6 GME"), "GME", "SELL", 6, False),  # another day
    (line(DAY, "11:30", "GME sell", "yes, sell", "approved sale of 6 GME"), "GME", "SELL", 6, False),          # logged AFTER now (10:00)
    ("- %s | GME sell | Owner: \"yes, sell\" | Meaning: sale of 6 GME\n" % DAY, "GME", "SELL", 6, False),      # no HH:MM
    (line(DAY, "09:00", "MNST", "yes buy it", "buy 1 MNST"), "MNST", "BUY", 1, True),
    (line(DAY, "09:00", "MNST", "yes", "buy 1 MNST and sell 1 MNST"), "MNST", "BUY", 1, False),               # both sides
    (line(DAY, "09:00", "MNST", "yes", "buy 1 or 2 MNST"), "MNST", "BUY", 1, False),                          # two qtys
    (line(DAY, "09:00", "MNST", "maybe later", "buy 1 MNST"), "MNST", "BUY", 1, False),                       # no explicit yes
    (GOOD + line(DAY, "09:30", "GME sell", "no, don't sell", "NOT approved: sale of 6 GME"), "GME", "SELL", 6, False),  # revoked
    ("- %s 09:00 CT | GME | Woden note: sell 6 GME | Meaning: plan\n" % DAY, "GME", "SELL", 6, False),         # no Owner quote
])
def test_owner_approval_rules(go, tmp_path, text, sym, side, qty, ok):
    appr, why = go.owner_approval(decisions(tmp_path, text), sym, side, qty, DAY, TNOW)
    assert bool(appr) is ok, why


# ------------------------------------------------------------------- harness
class Et:
    """Fake E*TRADE. Records every call. `place` raises unless allow_place."""

    def __init__(self, positions=None, allow_place=False):
        self.calls, self.positions, self.allow_place = [], positions if positions is not None else _positions(), allow_place

    def __call__(self, args, *a, **k):
        self.calls.append(list(args))
        c = args[0]
        if c == "portfolio":
            return {"ok": True, "data": {"positions": self.positions}}
        if c == "preview":
            return {"ok": True, "data": {"previewId": 777, "estimate": {"total": 46.5}}}
        if c == "place":
            assert self.allow_place, "place endpoint was called without --place"
            return {"ok": True, "data": {"orderId": 901}}
        if c == "work-order":
            assert self.allow_place, "a live work-order was started without --place"
            return {"ok": True, "data": {"orderIds": [901], "state": "filled", "filledQty": 1, "steps": []}}
        if c == "orders":
            return {"ok": True, "data": {"orders": [{"orderId": 901, "status": "EXECUTED", "quantity": {"ordered": 1, "filled": 1}}]}}
        raise AssertionError("unexpected etrade call %r" % args)

    def names(self):
        return [c[0] for c in self.calls]


def setup(tmp_path, monkeypatch, tr, go, yes=None, bid=46.50, ask=46.60, pass_row=None, et=None):
    root = tmp_path / "woden"
    (root / "workspace" / "governance").mkdir(parents=True)
    (root / "fleet").mkdir()
    if yes:
        (root / "fleet" / "decisions.md").write_text(yes, encoding="utf-8")
    if pass_row:
        (root / "workspace" / "governance" / "gate-log.jsonl").write_text(json.dumps(dict(
            pass_row, gate="pitch", result="PASS", epoch=time.time(), token="t")) + "\n")
    et = et or Et()
    monkeypatch.setattr(tr.g, "etrade", et)
    monkeypatch.setattr(tr.g, "stock_quote", lambda s: ({"All": {"bid": bid, "ask": ask}}, 1.0, None))
    monkeypatch.setattr(tr.g, "option_quote", lambda *a: (bid, ask, None))
    monkeypatch.setattr(tr.time, "sleep", lambda s: None)
    return root, et


def today():
    return dt.datetime.now().astimezone().date().isoformat()


def my_yes(sym, side_word, qty):  # logged at 00:00, so always "before the order"
    return line(today(), "00:00", sym, "yes " + side_word, "%s %s %s" % (side_word, qty, sym))


def run(tr, capsys, *argv):
    rc = tr.main(list(argv))
    return rc, capsys.readouterr().out


# --------------------------------------------------------- gate_order owner path
def test_gate_owner_trade_needs_no_pitch_pass_but_needs_his_yes(tr, go, tmp_path, monkeypatch, capsys):
    root, et = setup(tmp_path, monkeypatch, tr, go, yes=my_yes("MNST", "buy", 1))
    rc, out = run(tr, capsys, "buy", "MNST", "--qty", "1", "--owner-trade", "--root", str(root))
    assert rc == 0 and "DRY-RUN" in out and "previewId=777" in out
    (root / "fleet" / "decisions.md").write_text("", encoding="utf-8")
    rc, out = run(tr, capsys, "buy", "MNST", "--qty", "1", "--owner-trade", "--root", str(root))
    assert rc == 3 and "REFUSED" in out and "no valid yes line" in out and et.names().count("preview") == 1


def test_gate_without_owner_flag_still_needs_pitch_pass(tr, go, tmp_path, monkeypatch, capsys):
    root, et = setup(tmp_path, monkeypatch, tr, go, yes=my_yes("MNST", "buy", 1))
    rc, out = run(tr, capsys, "buy", "MNST", "--qty", "1", "--root", str(root))
    assert rc == 3 and "no GATE_PITCH PASS" in out and "preview" not in et.names()


def test_buy_qty_differs_from_pitch_pass_is_refused(tr, go, tmp_path, monkeypatch, capsys):
    row = {"sym": "MNST", "vehicle": {"type": "EQ", "qty": 1, "limit": 46.5}}
    root, et = setup(tmp_path, monkeypatch, tr, go, yes=my_yes("MNST", "buy", 2), pass_row=row)
    rc, out = run(tr, capsys, "buy", "MNST", "--qty", "2", "--root", str(root))
    assert rc == 3 and "covers EQ 1 sh" in out and "preview" not in et.names()


# ------------------------------------------------------------- trade.py: dry-run
def test_buy_dry_run_prints_steps_and_total_and_never_places(tr, go, tmp_path, monkeypatch, capsys):
    root, et = setup(tmp_path, monkeypatch, tr, go, yes=my_yes("MNST", "buy", 1))
    rc, out = run(tr, capsys, "buy", "MNST", "--qty", "1", "--owner-trade", "--root", str(root))
    assert rc == 0
    for tag in ("START", "QUOTE", "GATE", "STOP", "TOTAL"):
        assert tag in out
    assert "limit 46.55" in out and "wall time" in out and "NOTHING placed" in out
    assert "place" not in et.names() and et.names().count("preview") == 1
    assert "portfolio" not in et.names()  # buys do not pull positions


def test_tripwire_blocks_a_place_call_without_place_flag(tr, go, tmp_path, monkeypatch, capsys):
    root, et = setup(tmp_path, monkeypatch, tr, go, yes=my_yes("MNST", "buy", 1))

    def sneaky(argv):
        tr.g.etrade(["place", "--preview-id", "777"])
        return 0
    monkeypatch.setattr(tr.go, "main", sneaky)
    with pytest.raises(RuntimeError, match="without --place"):
        tr.main(["buy", "MNST", "--qty", "1", "--owner-trade", "--root", str(root)])
    assert "place" not in et.names()
    assert tr.g.etrade is et  # tripwire removed after the run


def test_option_buy_dry_run(tr, go, tmp_path, monkeypatch, capsys):
    root, et = setup(tmp_path, monkeypatch, tr, go, yes=my_yes("GME", "buy", 1), bid=1.80, ask=1.86)
    rc, out = run(tr, capsys, "buy", "GME", "--qty", "1", "--type", "OPTN", "--strike", "25", "--expiry", "2026-12-18",
                  "--call", "--owner-trade", "--root", str(root))
    assert rc == 0 and "limit 1.83" in out
    pv = next(c for c in et.calls if c[0] == "preview")
    assert "BUY_OPEN" in pv and "CALL" in pv and "2026-12-18" in pv


def test_usage_errors_refuse_before_any_network(tr, go, tmp_path, monkeypatch, capsys):
    root, et = setup(tmp_path, monkeypatch, tr, go)
    rc, out = run(tr, capsys, "buy", "GME", "--qty", "1", "--type", "OPTN", "--owner-trade", "--root", str(root))
    assert rc == 2 and et.calls == []


# ------------------------------------------------- trade.py: live position guard
def test_sell_pulls_live_positions_and_prints_qty(tr, go, tmp_path, monkeypatch, capsys):
    root, et = setup(tmp_path, monkeypatch, tr, go, yes=my_yes("MNST", "sell", 1))
    rc, out = run(tr, capsys, "sell_now", "MNST", "--qty", "1", "--owner-trade", "--root", str(root))
    assert rc == 0 and "LIVE E*TRADE: MNST shares held 1" in out
    assert et.names()[0] == "portfolio" and "place" not in et.names()
    assert "SELL" in next(c for c in et.calls if c[0] == "preview")


def test_sell_more_than_held_is_refused_before_quote_and_gate(tr, go, tmp_path, monkeypatch, capsys):
    root, et = setup(tmp_path, monkeypatch, tr, go, yes=my_yes("GME", "sell", 7))
    rc, out = run(tr, capsys, "sell_now", "GME", "--qty", "7", "--type", "OPTN", "--strike", "25", "--expiry", "2026-12-18",
                  "--call", "--owner-trade", "--root", str(root))
    assert rc == 3 and "held 6, selling 7" in out and "held qty 6 is below sell qty 7" in out
    assert et.names() == ["portfolio"]


def test_sell_position_not_found_is_refused(tr, go, tmp_path, monkeypatch, capsys):
    root, et = setup(tmp_path, monkeypatch, tr, go, yes=my_yes("GME", "sell", 1), et=Et(positions=[]))
    rc, out = run(tr, capsys, "sell_now", "GME", "--qty", "1", "--type", "OPTN", "--strike", "25", "--expiry", "2026-12-18",
                  "--call", "--owner-trade", "--root", str(root))
    assert rc == 3 and "position not found" in out and "preview" not in et.names()


def test_gme_sale_without_his_yes_line_is_refused_but_with_it_previews(tr, go, tmp_path, monkeypatch, capsys):
    args = ["sell_now", "GME", "--qty", "1", "--type", "OPTN", "--strike", "25", "--expiry", "2026-12-18", "--call", "--owner-trade"]
    root, et = setup(tmp_path, monkeypatch, tr, go, bid=1.80, ask=1.86)
    rc, out = run(tr, capsys, *args, "--root", str(root))
    assert rc == 3 and "no valid yes line from him" in out and "preview" not in et.names()
    (root / "fleet" / "decisions.md").write_text(my_yes("GME", "sell", 1), encoding="utf-8")
    rc, out = run(tr, capsys, *args, "--root", str(root))
    assert rc == 0 and "held 6, selling 1" in out and "previewId=777" in out and "place" not in et.names()


def test_gme_sale_needs_owner_flag_even_with_a_yes_line(tr, go, tmp_path, monkeypatch, capsys):
    root, et = setup(tmp_path, monkeypatch, tr, go, yes=my_yes("GME", "sell", 1), bid=1.80, ask=1.86)
    rc, out = run(tr, capsys, "sell_now", "GME", "--qty", "1", "--type", "OPTN", "--strike", "25", "--expiry", "2026-12-18",
                  "--call", "--root", str(root))
    assert rc == 3 and "pass --owner-trade" in out and "preview" not in et.names()


# --------------------------------------------------------- trade.py: --place (mock)
def test_place_flag_places_once_and_polls_status(tr, go, tmp_path, monkeypatch, capsys):
    et = Et(allow_place=True)
    root, _ = setup(tmp_path, monkeypatch, tr, go, yes=my_yes("MNST", "buy", 1), et=et)
    rc, out = run(tr, capsys, "buy", "MNST", "--qty", "1", "--owner-trade", "--place", "--root", str(root))
    assert rc == 0 and et.names().count("work-order") == 1 and "order 901 EXECUTED" in out and "FINAL" in out
    assert et.names().index("work-order") < et.names().index("orders") and "place" not in et.names()
