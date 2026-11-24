"""v2-fix #8 and #11 (geass 11/24). Offline fixtures.

#8: E*TRADE writes BRK.B; every caller that asks for BRK-B gets the row back under BRK-B.
#11: pre-market, a sector or driver fund that has not traded yet shows the prior close. It is tagged, and it never ranks as a move.
"""

import sys
from datetime import datetime, timezone
from types import SimpleNamespace

from woden_data import drivers as drv
from woden_data import etrade_bridge
from woden_data.commands import market_now
from woden_data.watch import feed

sys.path.insert(0, __file__.rsplit("tests", 1)[0] + "tests")
import test_v2_l2_live_commands as l2  # noqa: E402  (fixtures: item, full_quotes, _patch_sources, Ctx)

PRE = datetime(2026, 11, 24, 13, 52, tzinfo=timezone.utc)  # Tuesday 07:52 CT, pre-market
MON_CLOSE = int(datetime(2026, 11, 23, 21, 0, tzinfo=timezone.utc).timestamp())


# ---------- #8 BRK-B ----------

def _fake_etrade(monkeypatch, asked):
    """E*TRADE as it is: only dotted share classes exist (BRK-B and BRKB are 'invalid symbol')."""
    import woden_etrade.api as api
    import woden_etrade.http as http

    class Client:
        def __init__(self, deadline):
            self.session = SimpleNamespace()

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def quotes(client, symbols, detail="ALL"):
        asked.extend(symbols)
        return SimpleNamespace(data={"quotes": [{"symbol": s, "All": {"lastTrade": 1.0}} for s in symbols if s in ("BRK.B", "AAPL")]})

    monkeypatch.setattr(http, "Client", Client)
    monkeypatch.setattr(api, "quotes", quotes)
    monkeypatch.setattr(etrade_bridge, "_Counting", lambda s: SimpleNamespace(count=1), raising=False)


def test_etrade_symbol_helper_is_the_one_spelling():
    assert etrade_bridge.etrade_symbol("brk-b") == "BRK.B" and etrade_bridge.etrade_symbol("BF-B") == "BF.B"
    assert etrade_bridge.etrade_symbol("AAPL") == "AAPL" and feed.to_etrade("BRK-B") == "BRK.B"


def test_stock_quotes_sends_the_dot_form_and_returns_the_name_asked(monkeypatch):
    asked = []
    _fake_etrade(monkeypatch, asked)
    reply = etrade_bridge.stock_quotes(["AAPL", "BRK-B"], 10)  # a caller that writes BRK-B (quote, tape-watch, call inputs, pack)
    assert reply.status == "ok" and asked == ["AAPL", "BRK.B"]
    assert [q["symbol"] for q in reply.quotes] == ["AAPL", "BRK-B"]


def test_sweep_feed_returns_every_name_including_brk_b(monkeypatch):
    asked = []
    _fake_etrade(monkeypatch, asked)
    monkeypatch.setattr(etrade_bridge, "token_state", lambda: etrade_bridge.ACTIVE)
    got = feed.fetch(["AAPL", "BRK-B"], 20)
    assert sorted(got.items) == ["AAPL", "BRK-B"] and not got.errors


# ---------- #11 pre-market sectors and drivers ----------

def _pre_quotes(traded):
    """Every fund has last year's Monday close; the funds in `traded` also have a pre-market trade."""
    q = {}
    for s in market_now.INDEXES + market_now.SECTORS + ["USO", "GLD"]:
        ext = {"lastPrice": 101.0, "percentChange": 1.0, "timeOfLastTrade": int(PRE.timestamp()) - 5, "quoteStatus": "EH_REALTIME"} if s in traded else None
        q[s] = drv.etrade_row(l2.item(s, 100.0, 100.0, 0.0, ts=MON_CLOSE, ext=ext), PRE)
    for s, v in (("VIX", 20.0), ("VIX9D", 19.0), ("VIX3M", 22.0)):
        q[s] = drv.etrade_row(l2.item(s, v, v, 0.0, kind="INDX", ts=int(PRE.timestamp())), PRE)
    q["TNX"] = drv.etrade_row(l2.item("TNX", 49.0, 48.0, 2.0, kind="INDX", ts=int(PRE.timestamp())), PRE)
    for s in ("UUP", "HYG", "LQD"):
        q[s] = drv.etrade_row(l2.item(s, 50.0, 49.0, 2.0, ts=int(PRE.timestamp())), PRE)
    for s in market_now.FUTURES:
        q[s] = dict(drv.etrade_row(l2.item(s, 10.0, 9.0, 11.0, ts=int(PRE.timestamp())), PRE), source=drv.YAHOO)
    return q


def _run_pre(monkeypatch, traded):
    quotes = _pre_quotes(traded)
    l2._patch_sources(monkeypatch, quotes)
    ctx = l2.Ctx()
    ctx.now = lambda: PRE
    return market_now.run(l2.args(), ctx)


def test_premarket_sector_without_a_trade_is_tagged_and_never_ranked(monkeypatch):
    result = _run_pre(monkeypatch, traded={"SPY", "XLK", "XLF", "XLE", "XLV", "USO"})
    sectors = result.data["sectors"]
    rows = {r["symbol"]: r for r in sectors["rows"]}
    assert rows["XLK"]["priceBasis"] == "extended" and rows["XLK"]["changePct"] == 1.0
    assert rows["XLU"]["priceBasis"] is None and rows["XLU"]["noPremarketTrade"] is True  # prior close shown, not a move
    assert "XLU" not in sectors["leaders"] + sectors["laggards"]  # a 0.00% prior-close row is not a leader or a laggard
    text = result.data["text"]
    xlu = next(t for t in text if t.strip().startswith("XLU "))
    xlk = next(t for t in text if t.strip().startswith("XLK "))
    assert "no pre-market trade" in xlu and "no pre-market trade" not in xlk
    assert sectors["noPremarketTrade"] == sorted(s for s in market_now.SECTORS if s not in {"XLK", "XLF", "XLE", "XLV"})


def test_premarket_drivers_use_the_extended_trade_or_are_tagged(monkeypatch):
    result = _run_pre(monkeypatch, traded={"SPY", "USO"})
    crude = next(r for r in result.data["drivers"]["crude"] if r["symbol"] == "USO")
    gold = next(r for r in result.data["drivers"]["gold"] if r["symbol"] == "GLD")
    assert crude["priceBasis"] == "extended" and crude["changePct"] == 1.0
    assert gold["priceBasis"] is None and gold["noPremarketTrade"] is True
    text = result.data["text"]
    assert "no pre-market trade" in next(t for t in text if "GLD" in t and "[" in t)
    assert "no pre-market trade" not in next(t for t in text if " USO " in t)


def test_regular_session_sectors_are_unchanged(monkeypatch):
    l2._patch_sources(monkeypatch, l2.full_quotes())
    result = market_now.run(l2.args(), l2.Ctx())
    sectors = result.data["sectors"]
    assert sectors["noPremarketTrade"] is None
    assert all("noPremarketTrade" not in r or not r["noPremarketTrade"] for r in sectors["rows"])
    assert "no pre-market trade" not in "\n".join(result.data["text"])
