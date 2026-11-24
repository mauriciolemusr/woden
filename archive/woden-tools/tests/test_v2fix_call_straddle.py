"""v2 fix 11/24: `woden-etrade straddle` crashed on a chain whose quoteType is not REALTIME.

The code called `api._market_hours`, which v2-L1 removed. A delayed chain in the regular session now gives a warning; outside
the regular session it gives none. Offline.
"""

import types
from datetime import datetime
from zoneinfo import ZoneInfo

from conftest import R, fixture_text
from test_straddle import CHAIN, EXPIRE, QUOTE_AAPL, fx
from woden_etrade import straddle

NY = ZoneInfo("America/New_York")


def delayed(live):
    live.add(QUOTE_AAPL, fx("quote_aapl.json"))
    live.add(EXPIRE, fx("expirations.json"))
    live.add(CHAIN, R(200, fixture_text("straddle/chain.json").replace('"quoteType": "REALTIME"', '"quoteType": "DELAYED"'), "application/json"))


def test_a_delayed_chain_in_the_regular_session_warns_and_does_not_crash(run, live, monkeypatch):
    delayed(live)
    monkeypatch.setattr(straddle, "clock", types.SimpleNamespace(now=lambda: datetime(2026, 10, 13, 11, 0, tzinfo=NY)))  # Tuesday, regular session
    code, out, err = run("straddle", "AAPL", "--earnings", "2026-10-16", "--time", "AMC")
    assert code == 0 and out["ok"] is True, err
    assert any("chain quoteType is DELAYED, not REALTIME" in w for w in out["warnings"])


def test_a_delayed_chain_outside_the_regular_session_gives_no_warning(run, live, monkeypatch):
    delayed(live)
    monkeypatch.setattr(straddle, "clock", types.SimpleNamespace(now=lambda: datetime(2026, 10, 13, 22, 0, tzinfo=NY)))  # Tuesday night
    code, out, err = run("straddle", "AAPL", "--earnings", "2026-10-16", "--time", "AMC")
    assert code == 0, err
    assert not any("quoteType" in w for w in out["warnings"])
