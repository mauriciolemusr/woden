"""Helpers for the scanner tests: fixtures of `options.txt`, ApeWisdom pages and a thread-safe scripted web."""

import json
import threading

import pytest

from woden_data.commands import screen

from .conftest import FIXTURES, R, chart_reply

SCANNER = FIXTURES / "scanner"
SOURCES = FIXTURES / "sources"

OPTIONS_URL = r"nasdaqtrader\.com/dynamic/SymDir/options\.txt"
DAY = r"calendar/earnings\?date="
APE = r"apewisdom\.io/api/v1\.0/filter/all-stocks/page/"
STOCKTWITS = r"api\.stocktwits\.com/api/2/streams/symbol/"
YAHOO_RSS = r"feeds\.finance\.yahoo\.com/rss/2\.0/headline"
NASDAQ_RSS = r"www\.nasdaq\.com/feed/rssoutbound"


def scanner_text(name: str) -> str:
    return (SCANNER / name).read_text(encoding="utf-8")


def source_text(name: str) -> str:
    return (SOURCES / name).read_text(encoding="utf-8")


def options_reply(name: str = "options_small.txt") -> R:
    return R(200, scanner_text(name), "text/plain")


def big_options(count: int) -> str:
    """An `options.txt` text with `count` unique underlyings, two rows each."""
    head = (
        "Root Symbol|Options Closing Type|Options Type|Expiration Date|Explicit Strike Price|"
        "Underlying Symbol|Underlying Issue Name|Pending"
    )
    names = [f"S{n:05d}" for n in range(count)]
    lines = [f"{s}|N|C|10/16/2026|10.000|{s}|ISSUER {s}|N" for s in names for _ in (0, 1)]
    return "\n".join([head, *lines, "File Creation Time: 1009202621:32|||"]) + "\n"


@pytest.fixture
def sweb(web):
    """The scripted web, safe for threads, and with bodies that can be streamed."""
    lock = threading.Lock()
    inner = web.send

    def send(request, **kwargs):
        with lock:
            resp = inner(request, **kwargs)
        resp._content_consumed = True
        return resp

    web.send = send
    return web


@pytest.fixture
def one_after_another(monkeypatch):
    """Run the screen workers one after the other: the same code, no thread timing."""
    monkeypatch.setattr(screen, "_run_jobs", lambda jobs: [job() for job in jobs])


def screen_routes(web, symbols=("GME", "NVDA")) -> None:
    """Scripted replies for a full `screen` of the fixture symbols: bars, ApeWisdom (2 pages), StockTwits, 2 feeds."""
    for symbol in symbols:
        web.add(rf"/chart/{symbol}\?", chart_reply(symbol))
    web.add(APE + "1", R(200, scanner_text("apewisdom_a1.json")))
    web.add(APE + "2", R(200, scanner_text("apewisdom_a2.json")))
    web.add(STOCKTWITS, R(200, source_text("stocktwits_gme.json")))
    web.add(YAHOO_RSS, R(200, source_text("yahoo_gme.xml"), "application/rss+xml"))
    web.add(NASDAQ_RSS, R(200, source_text("nasdaq_gme.xml"), "application/rss+xml"))


def write_list(tmp_path, lines, name="list.txt"):
    path = tmp_path / name
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return str(path)


def write_json(tmp_path, body, name="window.json"):
    path = tmp_path / name
    path.write_text(json.dumps(body), encoding="utf-8")
    return str(path)
