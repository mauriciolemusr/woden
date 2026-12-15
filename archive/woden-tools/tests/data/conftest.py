"""Offline harness for woden-data: fake clock, temp SQLite file, scripted web replies.

No network (sockets are blocked), no real settings file, no real cache file.
"""

import json
import pathlib
import re
import socket
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit

import pytest
import requests
from requests.adapters import HTTPAdapter

from woden_data import cli, clock, config, http

FIXTURES = pathlib.Path(__file__).parent.parent / "fixtures" / "data"

# Saturday 2026-10-10 12:00 New York (EDT). The market is closed; the last bar in the
# fixtures is Friday 2026-10-09.
START = datetime(2026, 10, 10, 16, 0, tzinfo=timezone.utc)


class FakeClock:
    def __init__(self):
        self.t = 0.0
        self.sleeps: list[float] = []

    def now(self):
        return START + timedelta(seconds=self.t)

    def monotonic(self):
        return self.t

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.t += seconds


class R:
    """One scripted reply."""

    def __init__(self, status=200, body="", ctype="application/json", headers=None):
        self.status, self.body, self.ctype, self.headers = status, body, ctype, headers or {}


def fixture_text(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def ok(name: str) -> R:
    return R(200, fixture_text(name))


def chart_reply(symbol: str) -> R:
    return ok(f"yahoo_{symbol.lower()}.json")


class FakeWeb(HTTPAdapter):
    """Scripted replies per URL pattern. Replies are used in order; the last one repeats."""

    def __init__(self):
        super().__init__()
        self.routes: list[tuple[re.Pattern, list]] = []
        self.calls: list[dict] = []

    def add(self, pattern: str, *replies):
        self.routes.append((re.compile(pattern), list(replies)))

    def count(self, pattern: str = "") -> int:
        return sum(1 for c in self.calls if re.search(pattern, c["url"]))

    def send(self, request, **kwargs):
        parts = urlsplit(request.url)
        self.calls.append(
            {
                "method": request.method,
                "url": request.url,
                "host": parts.hostname,
                "query": {k: v[0] for k, v in parse_qs(parts.query).items()},
                "headers": dict(request.headers),
                "timeout": kwargs.get("timeout"),
                "at": clock.monotonic(),
            }
        )
        for pattern, replies in self.routes:
            if pattern.search(request.url):
                reply = replies.pop(0) if len(replies) > 1 else replies[0]
                if isinstance(reply, Exception):
                    raise reply
                if callable(reply):
                    reply = reply(self.calls[-1])
                resp = requests.Response()
                resp.status_code = reply.status
                resp._content = reply.body.encode("utf-8")
                resp.headers["Content-Type"] = reply.ctype
                resp.headers.update(reply.headers)
                resp.url = request.url
                resp.request = request
                return resp
        raise AssertionError(f"no scripted reply for {request.url}")


@pytest.fixture(autouse=True)
def isolate(monkeypatch, tmp_path):
    def no_network(*a, **k):
        raise RuntimeError("network is blocked in tests")

    monkeypatch.setattr(socket.socket, "connect", no_network)
    fake = FakeClock()
    monkeypatch.setattr(clock, "now", fake.now)
    monkeypatch.setattr(clock, "monotonic", fake.monotonic)
    monkeypatch.setattr(clock, "sleep", fake.sleep)
    monkeypatch.setattr(clock, "jitter", lambda: 1.0)
    monkeypatch.setenv("WODEN_DATA_DB", str(tmp_path / "data.sqlite"))
    monkeypatch.setattr(config, "CONFIG_FILE", tmp_path / "woden-data.json")
    for name in ("WODEN_DATA_BARS_SOURCE", "WODEN_DATA_SEC_CONTACT"):
        monkeypatch.delenv(name, raising=False)

    # etrade_bridge.py reaches into woden_etrade.tokens/secrets for the real
    # token state. Neither real keyring nor the real on-disk DPAPI fallback
    # (2026-10-12, woden_etrade/dpapi_store.py) may leak into these tests --
    # both must look empty here, same as "no real keyring" above.
    try:
        import keyring as _keyring
        from woden_etrade import dpapi_store as _dpapi_store

        monkeypatch.setattr(_keyring, "get_password", lambda s, n: None)
        monkeypatch.setattr(_dpapi_store, "get", lambda n: None)
        monkeypatch.setattr(_dpapi_store, "set_value", lambda n, v: None)
    except ImportError:
        pass

    return fake


@pytest.fixture
def fake_clock(isolate):
    return isolate


@pytest.fixture
def web(monkeypatch):
    adapter = FakeWeb()

    def make_session():
        session = requests.Session()
        session.mount("https://", adapter)
        session.mount("http://", adapter)
        return session

    monkeypatch.setattr(http, "make_session", make_session)
    return adapter


@pytest.fixture
def yahoo(web):
    """Scripted Yahoo chart replies for GME and NVDA."""
    web.add(r"/chart/GME\?", chart_reply("GME"))
    web.add(r"/chart/NVDA\?", chart_reply("NVDA"))
    return web


@pytest.fixture
def run(capsys):
    def runner(*argv, package=None):
        code = cli.main(list(argv), package) if package else cli.main(list(argv))
        captured = capsys.readouterr()
        out = json.loads(captured.out) if captured.out.strip() else None
        err = json.loads(captured.err) if captured.err.strip() else None
        return code, out, err

    return runner


def chart_json(rows, *, symbol="TST", market_price=None, market_time=None, tz="America/New_York"):
    """A Yahoo chart reply built from rows (date 'YYYY-MM-DD', open, high, low, close, volume).

    A close of None gives a null row, like the real source does for a day with no trades.
    """
    stamps, quote = [], {"open": [], "high": [], "low": [], "close": [], "volume": []}
    adj = []
    for day, o, h, l, c, v in rows:
        year, month, dd = (int(x) for x in day.split("-"))
        stamps.append(int(datetime(year, month, dd, 13, 30, tzinfo=timezone.utc).timestamp()))
        for key, value in zip(("open", "high", "low", "close", "volume"), (o, h, l, c, v)):
            quote[key].append(value)
        adj.append(c)
    last_close = next((r[4] for r in reversed(rows) if r[4] is not None), None)
    meta = {
        "currency": "USD",
        "symbol": symbol,
        "exchangeName": "NMS",
        "instrumentType": "EQUITY",
        "regularMarketTime": market_time or stamps[-1] + 23400,
        "exchangeTimezoneName": tz,
        "regularMarketPrice": market_price if market_price is not None else last_close,
    }
    body = {
        "chart": {
            "result": [
                {
                    "meta": meta,
                    "timestamp": stamps,
                    "indicators": {"quote": [quote], "adjclose": [{"adjclose": adj}]},
                }
            ],
            "error": None,
        }
    }
    return R(200, json.dumps(body))


def weekdays(count, end="2026-10-09"):
    """The last `count` weekday dates up to and including `end`, oldest first."""
    from datetime import date

    day = date.fromisoformat(end)
    out = []
    while len(out) < count:
        if day.weekday() < 5:
            out.append(day.isoformat())
        day -= timedelta(days=1)
    return out[::-1]


def rising_rows(count, end="2026-10-09", start_price=100.0, step=0.5, volume=1_000_000):
    rows = []
    for i, day in enumerate(weekdays(count, end)):
        close = start_price + step * i
        rows.append((day, close - 0.2, close + 1.0, close - 1.0, close, volume))
    return rows
