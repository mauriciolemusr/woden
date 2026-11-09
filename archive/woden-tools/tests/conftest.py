"""Offline test harness: fake keyring, fake clock, scripted E*TRADE replies.

No network (sockets are blocked), no real keyring, fake values only.
"""

import json
import pathlib
import re
import socket
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit

import keyring
import pytest
import requests
from requests.adapters import HTTPAdapter

from woden_etrade import cli, clock, dpapi_store, http, output, secrets, tokens

FIXTURES = pathlib.Path(__file__).parent / "fixtures"

FAKE_CONSUMER_KEY = "CK_FAKE_consumer_key_0001"
FAKE_CONSUMER_SECRET = "CS_FAKE_consumer_secret_0001"
FAKE_TOKEN = "AT_FAKE_access_token_0001"
FAKE_TOKEN_SECRET = "TS_FAKE_token_secret_0001"
ALL_FAKE_SECRETS = (FAKE_CONSUMER_KEY, FAKE_CONSUMER_SECRET, FAKE_TOKEN, FAKE_TOKEN_SECRET)

# Monday 2026-10-12 10:00 New York (EDT), market hours.
START = datetime(2026, 10, 12, 14, 0, tzinfo=timezone.utc)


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

    def __init__(self, status=200, body="", ctype="application/json"):
        self.status, self.body, self.ctype = status, body, ctype


def fixture_text(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def ok(name: str) -> R:
    return R(200, fixture_text(name), "application/json")


def text(name: str, ctype="text/plain") -> R:
    return R(200, fixture_text(name), ctype)


def html(status: int, name: str) -> R:
    return R(status, fixture_text(name), "text/html;charset=utf-8")


def err_json(status: int, name: str) -> R:
    return R(status, fixture_text(name), "application/json")


NO_CONTENT = R(204, "", "application/json")


class FakeEtrade(HTTPAdapter):
    """Scripted replies per path. Replies are used in order; the last repeats."""

    def __init__(self):
        super().__init__()
        self.routes: list[tuple[re.Pattern, list]] = []
        self.calls: list[dict] = []

    def add(self, pattern: str, *replies):
        self.routes.append((re.compile(pattern), list(replies)))

    def paths(self) -> list[str]:
        return [c["path"] for c in self.calls]

    def count(self, pattern: str) -> int:
        return sum(1 for c in self.calls if re.search(pattern, c["path"]))

    def send(self, request, **kwargs):
        parts = urlsplit(request.url)
        self.calls.append(
            {
                "method": request.method,
                "path": parts.path,
                "raw_url": request.url,
                "body": request.body,
                "query": {k: v[0] for k, v in parse_qs(parts.query).items()},
                "headers": dict(request.headers),
                "timeout": kwargs.get("timeout"),
            }
        )
        for pattern, replies in self.routes:
            if pattern.search(parts.path):
                reply = replies.pop(0) if len(replies) > 1 else replies[0]
                if isinstance(reply, Exception):
                    raise reply
                if callable(reply):
                    reply = reply(self.calls[-1])
                resp = requests.Response()
                resp.status_code = reply.status
                resp._content = reply.body.encode("utf-8")
                resp.headers["Content-Type"] = reply.ctype
                resp.url = request.url
                resp.request = request
                return resp
        raise AssertionError(f"no scripted reply for {parts.path}")


@pytest.fixture(autouse=True)
def isolate(monkeypatch, tmp_path):
    # Never touch the real preview store (var/etrade-previews.sqlite) from a test.
    monkeypatch.setenv("WODEN_ETRADE_PREVIEW_DB", str(tmp_path / "previews.sqlite"))
    # Never read the real gate log (Woden profile) from a test.
    monkeypatch.setenv("WODEN_GATE_LOG", str(tmp_path / "gate-log.jsonl"))
    # Never write the real Woden portfolio_state.json from a test.
    monkeypatch.setenv("WODEN_PORTFOLIO_STATE_FILE", str(tmp_path / "portfolio_state.json"))
    monkeypatch.setenv("WODEN_PORTFOLIO_PLAN_FILE", str(tmp_path / "portfolio_plan.json"))
    store: dict[tuple[str, str], str] = {}
    monkeypatch.setattr(keyring, "get_password", lambda s, n: store.get((s, n)))
    monkeypatch.setattr(keyring, "set_password", lambda s, n, v: store.__setitem__((s, n), v))
    monkeypatch.setattr(keyring, "delete_password", lambda s, n: store.pop((s, n), None))

    def no_network(*a, **k):
        raise RuntimeError("network is blocked in tests")

    monkeypatch.setattr(socket.socket, "connect", no_network)

    fake = FakeClock()
    monkeypatch.setattr(clock, "now", fake.now)
    monkeypatch.setattr(clock, "monotonic", fake.monotonic)
    monkeypatch.setattr(clock, "sleep", fake.sleep)
    monkeypatch.setattr(clock, "jitter", lambda: 1.0)
    secrets.reset()
    output.reset()
    http.reset_pacing()
    store[("woden-etrade", "ETRADE_CONSUMER_KEY")] = FAKE_CONSUMER_KEY
    store[("woden-etrade", "ETRADE_CONSUMER_SECRET")] = FAKE_CONSUMER_SECRET

    # DPAPI fallback: separate in-memory store, empty by default. Real
    # CryptProtectData/file I/O never runs in tests.
    dpapi: dict[str, str] = {}
    monkeypatch.setattr(dpapi_store, "get", dpapi.get)
    monkeypatch.setattr(dpapi_store, "set_value", lambda n, v: dpapi.__setitem__(n, v))

    return store


@pytest.fixture
def store(isolate):
    return isolate


@pytest.fixture
def dpapi_fallback(monkeypatch):
    """Empty-by-default DPAPI fallback dict; same one `isolate` installed."""
    d: dict[str, str] = {}
    monkeypatch.setattr(dpapi_store, "get", d.get)
    monkeypatch.setattr(dpapi_store, "set_value", lambda n, v: d.__setitem__(n, v))
    return d


@pytest.fixture
def fake_clock(monkeypatch):
    # the same FakeClock the isolate fixture installed
    return clock.sleep.__self__


@pytest.fixture
def etrade(monkeypatch):
    adapter = FakeEtrade()

    def make_session():
        session = requests.Session()
        session.mount("https://", adapter)
        return session

    monkeypatch.setattr(http, "make_session", make_session)
    return adapter


def put_token(store, *, obtained=None, expires=None, renewed=None, token=FAKE_TOKEN, secret=FAKE_TOKEN_SECRET):
    now = clock.now().astimezone(tokens.NY)
    obtained = obtained or now
    stored = tokens.StoredToken(
        token,
        secret,
        obtained,
        expires or tokens.next_ny_midnight(now),
        renewed or obtained,
    )
    store[("woden-etrade", "ETRADE_ACCESS_TOKEN")] = stored.to_json()
    return stored


def stored_token_json(store) -> str | None:
    return store.get(("woden-etrade", "ETRADE_ACCESS_TOKEN"))


@pytest.fixture
def live(store, etrade):
    """A live stored token and the accounts list route."""
    put_token(store)
    etrade.add(r"/v1/accounts/list$", ok("accounts.json"))
    return etrade


def authorize_preview(preview_id: str, token: str = "TESTTOKEN0001", **over) -> str:
    """Write the PLACE_AUTHORIZED record that scripts/gate_order.py writes. Fake data only."""
    import os

    from woden_etrade import previews

    request = previews.get(preview_id).request
    order = request["Order"][0]  # a tampered store may hold two; the gate tests do not care
    leg = order["Instrument"][0]
    row = {
        "gate": "order",
        "result": "PLACE_AUTHORIZED",
        "previewId": preview_id,
        "place_token": token,
        "epoch": clock.now().timestamp(),
        "order": {
            "symbol": leg["Product"]["symbol"],
            "type": request["orderType"],
            "action": leg["orderAction"],
            "qty": str(leg["quantity"]),
            "limit": order["limitPrice"],
        },
    }
    row.update(over)
    with open(os.environ["WODEN_GATE_LOG"], "a", encoding="utf-8") as handle:
        handle.write(json.dumps(row) + "\n")
    return token


@pytest.fixture
def run(capsys):
    """Runs the CLI. A bare `place --preview-id X` is first authorised in the fake gate log.

    `run.raw(...)` runs the CLI as given (no authorisation): the gate tests use it.
    """

    def raw(*argv):
        code = cli.main(list(argv))
        captured = capsys.readouterr()
        out = json.loads(captured.out) if captured.out.strip() else None
        err = json.loads(captured.err) if captured.err.strip() else None
        for secret in ALL_FAKE_SECRETS:
            assert secret not in captured.out + captured.err
        return code, out, err

    def runner(*argv):
        argv = list(argv)
        if argv[:1] == ["place"] and "--gate-token" not in argv and "--preview-id" in argv:
            pid = argv[argv.index("--preview-id") + 1]
            from woden_etrade import previews

            if previews.get(pid) is None:  # only a stored preview can be authorised
                return raw(*argv)  # unknown id: let the CLI say so
            argv += ["--gate-token", authorize_preview(pid)]
        return raw(*argv)

    runner.raw = raw
    return runner
