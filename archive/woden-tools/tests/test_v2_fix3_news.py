"""v2 fix 3 (geass 11/24): false Nvidia alert from an ETF pause, LULD pauses, message standard v1 alert text.

Replay rows are the real items 2410 / 2411 from var/news_watch.sqlite (11/24 09:07 CT): NVPS (PurePlay Nvidia
Ecosystem Picks & Shovels Index ETF), LULD pause. The live run sent "NVIDIA (NVDA): trading halt" for them.
"""

import importlib.util
import re
from datetime import datetime, timezone
from pathlib import Path

import pytest

import news_doc_helpers as docs
from woden_data.news import engine as eng, tags, watchsets
from woden_data.news.store import Store

T_PUB = 1795532821.0  # 2026-11-24 09:07:01 CT
T_SEEN = 1795532869.882525
NVPS_NASDAQ = {"key": "halt:NVPS:11/24/2026:10:07:01.090", "source": "halts_nasdaq", "family": "halt",
               "title": "NVPS trading halt LUDP (PurePlay Nvidia Ecosystem Picks & Shovels Index ETF)",
               "symbol": "NVPS", "halt": {"code": "LUDP", "market": "Q", "resumed": False}}
NVPS_NYSE = {"key": "halt:NVPS:2026-11-24:10:07:01", "source": "halts_nyse", "family": "halt",
             "title": "NVPS trading halt LULD Pause (PurePlay Nvidia Ecosystem Picks & Shovels Index ETF)",
             "symbol": "NVPS", "halt": {"code": "LULD Pause", "market": "P", "resumed": False}}
PRICE = {"price": 153.56, "pct": -7.0, "asOf": "2026-11-24T09:07:52-06:00", "source": "E*TRADE"}


def item(raw, pub=T_PUB):
    base = {"url": None, "text": "", "form": None, "items": [], "cik": None, "symbol": None, "halt": None,
            "published": datetime.fromtimestamp(pub, timezone.utc)}
    base.update(raw)
    return base


def wset(held=None, watch=("NVDA", "GME")):
    return watchsets.WatchSet(held=dict(held or {}), watch=set(watch),
                              names={"NVDA": "NVIDIA", "GME": "GameStop"}, cik={1045810: "NVDA"}).build()


def run(w, *raws, price=PRICE):
    s = Store(":memory:")
    e = eng.Engine(s, w, price_fn=lambda sym: price)
    docs.attach(e, {"s1": docs.NVDA_RESIGNED})
    out = []
    for r in raws:
        out += e.ingest(item(r), T_SEEN)
    return out


# ---- 1. a halt maps only to the halted symbol; fund names never map to a company -------------------------------

def test_replay_nvps_etf_pause_sends_no_nvidia_alert():
    w = wset()
    assert w.tickers_in(item(NVPS_NASDAQ)) == [] and w.tickers_in(item(NVPS_NYSE)) == []
    assert run(w, NVPS_NASDAQ, NVPS_NYSE) == []
    held = wset(held={"NVDA": "10 shares"})  # even when he holds Nvidia, an ETF pause is not Nvidia news
    assert run(held, NVPS_NASDAQ, NVPS_NYSE) == []


def test_fund_names_never_map_to_a_company_ticker():
    w = wset()
    for title in ("GraniteShares 2x Long NVDA Daily ETF hits record volume",
                  "New Nvidia Ecosystem ETF launches on Nasdaq",
                  "Inflows into (Defiance Daily Target 2X Long NVDA ETF) surge"):
        assert w.tickers_in(item({"key": "x", "source": "fj", "family": "relay", "title": title})) == [], title
    assert w.tickers_in(item({"key": "y", "source": "fj", "family": "relay", "title": "Nvidia CEO resigns"})) == ["NVDA"]
    assert w.tickers_in(item({"key": "z", "source": "fj", "family": "relay",
                              "title": "Nvidia shares fall as ETF outflows grow"})) == ["NVDA"]


# ---- 2. LULD pauses: tag "pause", alert only for held names ----------------------------------------------------

def test_luld_pause_tag_and_held_only():
    gme = {"key": "halt:GME:1", "source": "halts_nasdaq", "family": "halt", "title": "GME trading halt LUDP (GameStop Corp)",
           "symbol": "GME", "halt": {"code": "LUDP", "resumed": False}}
    assert tags.tag_item(item(gme))[0] == ["pause"]
    assert tags.tag_item(item(NVPS_NYSE))[0] == ["pause"]
    assert run(wset(), gme) == []  # watchlist only: no alert
    a = run(wset(held={"GME": "20 shares"}), gme)
    assert len(a) == 1 and a[0]["event"] == "pause" and "you hold 20 shares" in a[0]["text"]
    news = {**gme, "key": "halt:GME:2", "title": "GME trading halt T1 (GameStop Corp)", "halt": {"code": "T1", "resumed": False}}
    assert tags.tag_item(item(news))[0] == ["halt"]
    assert len(run(wset(), news)) == 1  # a news halt on a watchlist name still alerts


# ---- 3. message standard v1 --------------------------------------------------------------------------------------

RAW = re.compile(r"\b(Source|Price|Position):|\bLU[DL][PS]?\b|\bLULD\b|\bT1\b|Woden analysis started|MISSING")


def _std_ok(text):
    lines = text.split("\n")
    assert re.fullmatch(r"\*\*🚨 .+ · \d\d:\d\d CT\*\*", lines[0]), lines[0]
    assert not RAW.search(text), text
    assert len(lines) <= 3
    return lines


def test_alert_text_follows_message_standard():
    gme = {"key": "halt:GME:3", "source": "halts_nasdaq", "family": "halt", "title": "GME trading halt T1 (GameStop Corp)",
           "symbol": "GME", "halt": {"code": "T1", "resumed": False}}
    a = run(wset(held={"GME": "20 shares"}), gme, price={**PRICE, "price": 24.1, "pct": 3.2})
    lines = _std_ok(a[0]["text"])
    assert lines[0] == "**🚨 GameStop (GME) · trading halt · 09:07 CT**"
    assert lines[1].startswith("Nasdaq stopped trading (news pending).")
    assert lines[2] == "$24.10 · **+3.2%** today (09:07 CT) · you hold 20 shares"
    p = run(wset(held={"GME": "20 shares"}), {**gme, "key": "halt:GME:4", "halt": {"code": "LUDP", "resumed": False}})
    _std_ok(p[0]["text"])
    assert "paused trading for 5 minutes" in p[0]["text"]
    f = run(wset(), {"key": "s1", "source": "sec_8k", "family": "filing", "title": "8-K NVIDIA CORP", "form": "8-K",
                     "items": ["5.02"], "cik": 1045810, "url": docs.filing_url("s1")})
    lines = _std_ok(f[0]["text"])
    assert lines[1].startswith("On November 24, 2026, Jensen Huang resigned") and "on your watchlist" in lines[2]
    nop = run(wset(), {**gme, "key": "halt:GME:5"}, price=None)
    assert "No live price yet" in nop[0]["text"]


SCRIPTS = Path(r"C:\Users\you\AppData\Local\hermes\profiles\woden\scripts")


@pytest.mark.skipif(not (SCRIPTS / "format_check.py").exists(), reason="Woden format_check not found")
def test_alert_text_passes_woden_format_check():
    spec = importlib.util.spec_from_file_location("woden_format_check", SCRIPTS / "format_check.py")
    fc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fc)
    gme = {"key": "halt:GME:6", "source": "halts_nasdaq", "family": "halt", "title": "GME trading halt T1 (GameStop Corp)",
           "symbol": "GME", "halt": {"code": "T1", "resumed": False}}
    for a in run(wset(held={"GME": "20 shares"}), gme) + run(wset(), {"key": "w", "source": "wh0", "family": "gov",
                                                                       "title": "Fact Sheet: tariff action on semiconductors"}):
        r = fc.check(a["text"], require_stamp=False)
        assert r["ok"], (a["text"], r["failures"])
