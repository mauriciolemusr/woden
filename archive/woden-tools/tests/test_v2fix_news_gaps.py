"""v2 fix news gaps left by fix 3 (items 1-3): fund names in every name->ticker path, every alert kind passes format_check,
the cron script prints no raw labels or codes. tests/test_v2_fix3_news.py is the base and stays unchanged."""

import importlib.util
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

import news_doc_helpers as docs
from woden_data.news import engine as eng, replay, watchsets
from woden_data.news.store import Store

T0 = datetime(2026, 11, 24, 15, 7, 49, tzinfo=timezone.utc).timestamp()  # 09:07:49 CT
PUB = datetime(2026, 11, 24, 15, 7, 1, tzinfo=timezone.utc)
PRICE = {"price": 186.22, "pct": 2.49, "asOf": "2026-11-24T09:07:52-06:00", "source": "E*TRADE"}
SCRIPTS = Path(os.environ.get("WODEN_SCRIPTS", r"C:\Users\you\AppData\Local\hermes\profiles\woden\scripts"))
RAW = re.compile(r"\b(Source|Price|Position):|\bLU[DL][PS]?\b|\bLULD\b|\bT1\b|\b5\.02\b|Woden analysis started|MISSING|\bUNCONFIRMED\b")


def watch(held=None):
    return watchsets.WatchSet(held=held if held is not None else {"NVDA": "10 shares", "GME": "20 shares"},
                              watch={"NVDA", "GME", "AAPL"}, names={"NVDA": "Nvidia", "GME": "GameStop", "AAPL": "Apple"},
                              cik={1045810: "NVDA"}).build()


def item(key, source, family, title, symbol=None, code=None, **kw):
    base = {"key": key, "source": source, "family": family, "title": title, "url": None, "text": "", "form": None, "items": [],
            "cik": None, "symbol": symbol, "halt": {"code": code, "resumed": False} if code else None, "published": PUB}
    base.update(kw)
    return base


def make(price=PRICE):
    e = eng.Engine(Store(":memory:"), watch(), price_fn=lambda s: price)
    docs.attach(e, {"f": docs.NVDA_RESIGNED, "c": docs.NVDA_RESIGNED})
    return e


def _fc():
    path = SCRIPTS / "format_check.py"
    if not path.exists():
        pytest.skip("format_check.py not found")
    spec = importlib.util.spec_from_file_location("format_check_gaps", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ---- (a) fund names in every name -> ticker path ---------------------------------------------------------------------

@pytest.mark.parametrize("title,expect", [
    ("Direxion Daily NVDA Bull 2X Shares announces distribution", []),  # a leveraged fund named "... Shares"
    ("Roundhill Nvidia WeeklyPay ETF pays out", []),
    ("T-Rex 2X Long Nvidia Daily Target ETF launches", []),
    ("Nvidia Shares Jump As ETF Flows Surge", ["NVDA"]),  # a title-case company headline that names an ETF: still the company
    ("Nvidia Stock Rises As ETF Buyers Pile In", ["NVDA"]),
    ("Nvidia unveils new chips", ["NVDA"]),
])
def test_fund_names_in_the_name_paths(title, expect):
    assert watch().tickers_in(item("k", "fj", "relay", title)) == expect


# ---- (b) every alert kind passes format_check ------------------------------------------------------------------------

def _kinds():
    out = {}
    e = make()
    out["halt"] = e.ingest(item("h", "halts_nasdaq", "halt", "GME trading halt T1 (GameStop Corp.)", "GME", "T1"), T0)[0]
    out["pause"] = e.ingest(item("l", "halts_nasdaq", "halt", "NVDA trading halt LUDP (NVIDIA Corp)", "NVDA", "LUDP"), T0)[0]
    out["filing"] = e.ingest(item("f", "sec_8k", "filing", "8-K APPLE INC", form="8-K", items=["5.02", "9.01"], symbol="AAPL",
                                  url=docs.filing_url("f")), T0)[0]
    e2 = make()
    out["relay"] = e2.ingest(item("r", "fj", "relay", "BREAKING: Nvidia CEO resigns after $500 million probe"), T0)[0]
    out["confirmed"] = e2.ingest(item("c", "sec_8k", "filing", "8-K NVIDIA", form="8-K", items=["5.02"], cik=1045810,
                                      url=docs.filing_url("c")), T0 + 60)[0]
    e3 = make()
    e3.ingest(item("a", "newsroom:NVDA", "newsroom", "Nvidia CEO resigns", symbol="NVDA"), T0)
    out["reversed"] = e3.ingest(item("b", "newsroom:NVDA", "newsroom", "NVIDIA Board reinstates Jensen Huang as CEO", symbol="NVDA"), T0 + 60)[0]
    e4 = make()
    e4.ingest(item("t1", "fj", "relay", "Trump: new tariffs on $2.5 billion of chip imports starting Monday"), T0)
    out["market"] = e4.ingest(item("t2", "bsky:reuters.com", "outlet", "Trump says new tariffs on chip imports start Monday"), T0 + 60)[0]
    out["shock"] = e4.shock({"event": "futures_shock", "symbol": "ES=F", "direction": "down", "text": "S&P 500 futures down 2.1% in 60 minutes, now 6,900.00",
                             "source": "Yahoo", "asOf": "2026-11-24T09:07:00-06:00", "pct": -2.1, "price": 6900.0, "window": "60m"}, T0)[0]
    return out


def test_every_alert_kind_passes_format_check_and_has_no_raw_labels_or_codes():
    fc = _fc()
    kinds = _kinds()
    assert set(kinds) == {"halt", "pause", "filing", "relay", "confirmed", "reversed", "market", "shock"}
    for kind, a in kinds.items():
        r = fc.check(a["text"], require_stamp=False)
        assert r["ok"], (kind, r["failures"], a["text"])
        assert not RAW.search(a["text"]), (kind, a["text"])
        assert "8-K" not in a["text"].split("\n", 1)[-1] or kind == "filing", (kind, a["text"])
    assert "500 million dollars" in kinds["relay"]["text"] and "stepping down" in kinds["reversed"]["text"]
    assert "an SEC filing" in kinds["confirmed"]["text"]


def test_price_line_never_prints_minus_zero_or_a_made_up_percent():
    fc = _fc()
    flat = {**PRICE, "pct": -0.04}
    a = make(flat).ingest(item("h", "halts_nasdaq", "halt", "GME trading halt T1 (GameStop Corp.)", "GME", "T1"), T0)[0]["text"]
    assert "**0.0%**" in a and "-0.0%" not in a and fc.check(a, require_stamp=False)["ok"], a
    nochg = make({**PRICE, "pct": None}).ingest(item("h", "halts_nasdaq", "halt", "GME trading halt T1 (GameStop Corp.)", "GME", "T1"), T0)[0]["text"]
    assert "No live price yet" in nochg and "0.0%" not in nochg and fc.check(nochg, require_stamp=False)["ok"], nochg


# ---- (d) replay of items 2410 / 2411 -----------------------------------------------------------------------------

def test_builtin_replay_of_items_2410_2411_gives_no_alert():
    res = replay.run("nvps_luld")
    assert res["pass"], res
    assert [c["alerts"] for c in res["cases"]] == [0, 0, 1]


# ---- (c) the cron script prints no raw labels or codes ---------------------------------------------------------------

SCRIPT = SCRIPTS / "news_watch.py"


@pytest.mark.skipif(not SCRIPT.exists(), reason="Woden scripts folder not found")
def test_script_prints_engine_text_word_for_word_and_logs_a_format_problem(tmp_path):
    good = make().ingest(item("h", "halts_nasdaq", "halt", "GME trading halt T1 (GameStop Corp.)", "GME", "T1"), T0)[0]["text"]
    bad = "Nvidia (NVDA): trading halt.\nSource: Nasdaq halt feed.\nPrice: MISSING"  # the old format
    payload = {"ok": True, "data": {"alerts": [{"text": good, "name": "GME", "event": "halt"}, {"text": bad, "name": "NVDA", "event": "halt"}],
                                    "health": [], "failures": []}}
    py = f"import json,sys; print({json.dumps(json.dumps(payload))})"
    env = {**os.environ, "NW_COMMAND": json.dumps([sys.executable, "-c", py]), "NW_STATE_DIR": str(tmp_path / "st"), "NW_LOG": str(tmp_path / "log.txt")}
    r = subprocess.run([sys.executable, str(SCRIPT)], capture_output=True, text=True, env=env, timeout=60)
    assert r.returncode == 0 and good in r.stdout
    log = (tmp_path / "log.txt").read_text(encoding="utf-8")
    assert "FORMAT NVDA:halt" in log and "FORMAT GME:halt" not in log  # the full format check runs; only the bad text is flagged
