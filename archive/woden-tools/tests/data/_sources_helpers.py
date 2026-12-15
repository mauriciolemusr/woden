"""Helpers for the tests of the catalyst commands (earnings, fundamentals, news, sentiment, macro)."""

import json

import pytest

from woden_data import http

from .conftest import FIXTURES, R

SOURCES = FIXTURES / "sources"
XML = "application/rss+xml"
CSV = "text/csv"


def text(name: str) -> str:
    return (SOURCES / name).read_text(encoding="utf-8")


def reply(name: str, ctype: str | None = None) -> R:
    kind = ctype or {".xml": XML, ".csv": CSV}.get(name[name.rfind("."):], "application/json")
    return R(200, text(name), kind)


def js(name: str):
    return json.loads(text(name))


def unavailable() -> R:
    return R(503, "down", "text/plain")


@pytest.fixture
def sec_contact(monkeypatch):
    monkeypatch.setenv("WODEN_DATA_SEC_CONTACT", "tester@woden.local")
    return "tester@woden.local"


@pytest.fixture
def cboe_redirect_host(monkeypatch):
    """The host table of the core needs a row for the host that `cdn.cboe.com` redirects to."""
    row = http.HostPolicy("browser", http.CSV_ACCEPT, 0.5)
    monkeypatch.setitem(http.HOSTS, "cdn-api.cboe.com", row)


def cboe_routes(web, vix="vix.csv", vix3m="vix3m.csv") -> None:
    """Scripted CBOE replies: the redirect from cdn.cboe.com and the CSV from the redirect target."""
    for tag, name in (("VIX3M", vix3m), ("VIX", vix)):
        web.add(
            rf"cdn\.cboe\.com/.*/{tag}_History",
            R(307, "", "text/html", {"Location": f"https://cdn-api.cboe.com/api/global/us_indices/daily_prices/{tag}_History.csv"}),
        )
        body = name if "\n" in name else text(name)
        web.add(rf"cdn-api\.cboe\.com/.*/{tag}_History", R(200, body, CSV))
