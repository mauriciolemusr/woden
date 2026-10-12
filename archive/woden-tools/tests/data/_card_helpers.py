"""Helpers for the `card` tests: scripted Nasdaq per-symbol replies, a fake E*TRADE (fake keyring, fake web), job order."""

import json
from datetime import timedelta

import pytest

from woden_data import cardparts

from ._scanner_helpers import screen_routes
from .conftest import FIXTURES, FakeWeb, R

CARD = FIXTURES / "card"
DAY = r"calendar/earnings\?date="
ETRADE_QUOTE = r"/v1/market/quote/"


def card_text(name: str) -> str:
    return (CARD / name).read_text(encoding="utf-8")


def card_routes(web, symbol="NVDA", *, endpoint="earnings_date_nvda.json", surprise="surprise_nvda.json") -> None:
    """Every scripted reply a default `card` needs: bars, ApeWisdom, StockTwits, both feeds, the two Nasdaq endpoints."""
    screen_routes(web, (symbol,))
    if endpoint is not None:
        web.add(rf"analyst/{symbol}/earnings-date", R(200, card_text(endpoint)))
    if surprise is not None:
        web.add(rf"company/{symbol}/earnings-surprise", R(200, card_text(surprise)))


def quote_reply(symbol: str, next_date: str | None, status: str = "REALTIME") -> R:
    detail = {"lastTrade": 229.28}
    if next_date is not None:
        detail["nextEarningDate"] = next_date
    body = {"QuoteResponse": {"QuoteData": [{"dateTime": "10:00:00 EDT 10-12-2026", "quoteStatus": status,
                                              "Product": {"symbol": symbol, "securityType": "EQ"}, "All": detail}]}}
    return R(200, json.dumps(body))


def day_reply(rows: list[dict]) -> R:
    return R(200, json.dumps({"data": {"asOf": "x", "headers": {}, "rows": rows}}))


def calendar_row(symbol: str, time: str = "time-pre-market") -> dict:
    return {"symbol": symbol, "name": symbol + " Inc", "time": time, "epsForecast": "$1.50", "noOfEsts": "5",
            "fiscalQuarterEnding": "Sep/2026", "marketCap": "$1,000,000", "lastYearEPS": "$1.00"}


@pytest.fixture
def sequential(monkeypatch):
    """Run the card jobs one after the other: the same code, no thread timing."""

    def run_jobs(jobs):
        return {name: cardparts.guarded(call) for name, call in jobs.items()}

    monkeypatch.setattr(cardparts, "run_jobs", run_jobs)


class EtradeWorld:
    def __init__(self, web: FakeWeb, tokens_module, store, clock_module):
        self.web, self._tokens, self._store, self._clock = web, tokens_module, store, clock_module

    def token(self, state: str = "ACTIVE") -> None:
        now = self._clock.now().astimezone(self._tokens.NY)
        expires = self._tokens.next_ny_midnight(now)
        renewed = now
        if state == "DEAD":
            expires = now + timedelta(minutes=2)
        elif state == "IDLE_RISK":
            renewed = now - timedelta(hours=3)
        stored = self._tokens.StoredToken("AT_FAKE_token_0001", "TS_FAKE_secret_0001", now, expires, renewed)
        self._store[("woden-etrade", "ETRADE_ACCESS_TOKEN")] = stored.to_json()

    def quote(self, *replies) -> None:
        self.web.add(ETRADE_QUOTE, *replies)

    @property
    def calls(self) -> list[dict]:
        return self.web.calls


@pytest.fixture
def etrade_world(monkeypatch, fake_clock):
    """A fake keyring and a fake E*TRADE web for `etrade_bridge`. No real keyring, no network, fake keys only."""
    import keyring
    import requests

    from woden_etrade import clock as e_clock
    from woden_etrade import http as e_http
    from woden_etrade import output as e_output
    from woden_etrade import secrets as e_secrets
    from woden_etrade import tokens

    store = {
        ("woden-etrade", "ETRADE_CONSUMER_KEY"): "CK_FAKE_consumer_key_0001",
        ("woden-etrade", "ETRADE_CONSUMER_SECRET"): "CS_FAKE_consumer_secret_0001",
    }
    monkeypatch.setattr(keyring, "get_password", lambda s, n: store.get((s, n)))
    monkeypatch.setattr(keyring, "set_password", lambda s, n, v: store.__setitem__((s, n), v))
    for name in ("now", "monotonic", "sleep"):
        monkeypatch.setattr(e_clock, name, getattr(fake_clock, name))
    monkeypatch.setattr(e_clock, "jitter", lambda: 1.0)
    e_secrets.reset()
    e_output.reset()
    e_http.reset_pacing()
    adapter = FakeWeb()

    def make_session():
        session = requests.Session()
        session.mount("https://", adapter)
        return session

    monkeypatch.setattr(e_http, "make_session", make_session)
    return EtradeWorld(adapter, tokens, store, e_clock)
