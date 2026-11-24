"""v2 fix 11/24 (items 1, 2, 3): fund names never map to a company; LULD pauses alert only for held names; alert text = message standard v1."""

import importlib.util
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

from woden_data.news import engine as eng, render, replay, tags, validate, wake_out, watchsets
from woden_data.news.store import Store

T0 = datetime(2026, 11, 24, 15, 7, 49, tzinfo=timezone.utc).timestamp()  # 09:07:49 CT
PUB = datetime(2026, 11, 24, 15, 7, 1, tzinfo=timezone.utc)

# Items 2410 and 2411 of var/news_watch.sqlite (copied rows): the false NVDA alert.
ROWS_2410_2411 = [
    {"id": 2410, "key": "halt:NVPS:11/24/2026:10:07:01.090", "source": "halts_nasdaq", "family": "halt",
     "title": "NVPS trading halt LUDP (PurePlay Nvidia Ecosystem Picks & Shovels Index ETF)", "published_at": 1795532821.0,
     "code": "LUDP"},
    {"id": 2411, "key": "halt:NVPS:2026-11-24:10:07:01", "source": "halts_nyse", "family": "halt",
     "title": "NVPS trading halt LULD Pause (PurePlay Nvidia Ecosystem Picks & Shovels Index ETF)", "published_at": 1795532821.0,
     "code": "LULD Pause"},
]


def watch(held=None):
    return watchsets.WatchSet(held=held if held is not None else {"NVDA": "10 shares", "GME": "20 shares"},
                              watch={"NVDA", "GME", "AAPL"}, names={"NVDA": "Nvidia", "GME": "GameStop", "AAPL": "Apple"},
                              cik={1045810: "NVDA"}).build()


def item(key, source, family, title, symbol=None, code=None, **kw):
    base = {"key": key, "source": source, "family": family, "title": title, "url": None, "text": "", "form": None, "items": [],
            "cik": None, "symbol": symbol, "halt": {"code": code, "resumed": False} if code else None, "published": PUB}
    base.update(kw)
    return base


def make(w=None, **kw):
    s = Store(":memory:")
    return s, eng.Engine(s, w or watch(), **kw)


def row_item(r, code=None):
    return item(r["key"], r["source"], r["family"], r["title"], symbol="NVPS", code=code or r["code"],
                published=datetime.fromtimestamp(r["published_at"], timezone.utc))


# ---- item 1: a fund name is not a company --------------------------------------------------------------------------

def test_items_2410_2411_replay_gives_no_alert_for_the_fund():
    s, e = make()
    out = []
    for r in ROWS_2410_2411:
        out += e.ingest(row_item(r), T0)
    assert out == [] and s.counts()["items"] == 2  # stored, never alerted
    s2, e2 = make()
    out2 = [a for r in ROWS_2410_2411 for a in e2.ingest(row_item(r, code="T1"), T0)]  # a non-LULD code too: still no NVDA
    assert out2 == []
    assert all("NVDA" not in json.loads(x["tickers"]) for x in s.db.execute("SELECT tickers FROM items").fetchall())


def test_builtin_replay_nvps_luld_passes():
    res = replay.run("nvps_luld")
    assert res["pass"], res
    assert [c["alerts"] for c in res["cases"]] == [0, 0, 1]


@pytest.mark.parametrize("title,expect", [
    ("Direxion Daily NVDA Bull 2X Shares announces distribution", []),
    ("YieldMax NVDA Option Income Strategy ETF declares payout", []),
    ("PurePlay Nvidia Ecosystem Picks & Shovels Index ETF hits record", []),
    ("Nvidia unveils new chips", ["NVDA"]),
    ("Nvidia Shares Jump As ETF Flows Surge", ["NVDA"]),  # a company headline that names an ETF word: still the company
    ("NVIDIA (NVDA) CEO resigns", ["NVDA"]),
])
def test_fund_names_never_map_to_a_company(title, expect):
    assert watch().tickers_in({"title": title, "text": ""}) == expect


def test_a_halt_maps_only_to_the_halted_symbol():
    w = watch()
    assert w.tickers_in(item("h", "halts_nasdaq", "halt", "GME trading halt T1 (GameStop Corp.)", symbol="GME", code="T1")) == ["GME"]
    assert w.tickers_in(item("h", "halts_nasdaq", "halt", "ZZZZ trading halt T1 (Nvidia Apple Fund)", symbol="ZZZZ", code="T1")) == []


# ---- item 2: LULD pauses --------------------------------------------------------------------------------------------

def test_luld_code_detection():
    for code in ("LUDP", "LULD Pause", "luld pause", "M", "LUDS"):
        assert tags.is_luld({"code": code}), code
    for code in ("T1", "T12", "News Pending", "H11", "Regulatory Concern", None, ""):
        assert not tags.is_luld({"code": code}), code


def test_luld_on_watched_name_that_is_not_held_is_stored_and_logged_not_alerted():
    s, e = make(watch(held={"GME": "20 shares"}))
    out = e.ingest(item("a", "halts_nasdaq", "halt", "NVDA trading halt LUDP (NVIDIA Corp)", symbol="NVDA", code="LUDP"), T0)
    assert out == [] and s.counts()["items"] == 1
    assert e.quiet == [{"symbol": "NVDA", "code": "LUDP", "held": False, "at": "09:07 CT", "source": "halts_nasdaq", "alert": False}]
    assert e.stats["luld_logged"] == 1


def test_luld_on_held_name_alerts_once_in_plain_words_and_does_not_block_a_real_halt():
    s, e = make()
    a = e.ingest(item("a", "halts_nasdaq", "halt", "GME trading halt LUDP (GameStop Corp.)", symbol="GME", code="LUDP"), T0)
    assert len(a) == 1 and a[0]["event"] == "luld"
    for bad in ("LUDP", "LULD"):
        assert bad not in a[0]["text"]
    assert "paused for 5 minutes" in a[0]["text"] and "You hold 20 shares." in a[0]["text"]
    assert e.ingest(item("b", "halts_nyse", "halt", "GME trading halt LULD Pause (GameStop Corp.)", symbol="GME", code="LULD Pause"), T0 + 5) == []
    real = e.ingest(item("c", "halts_nasdaq", "halt", "GME trading halt T1 (GameStop Corp.)", symbol="GME", code="T1"), T0 + 400)
    assert len(real) == 1 and real[0]["event"] == "halt"  # the other halt codes keep today's rule


def test_other_halt_codes_on_a_watched_name_still_alert():
    s, e = make()
    a = e.ingest(item("a", "halts_nasdaq", "halt", "AAPL trading halt News Pending (Apple Inc.)", symbol="AAPL", code="News Pending"), T0)
    assert len(a) == 1 and "halted while company news is pending" in a[0]["text"] and "News Pending" not in a[0]["text"]


def test_validation_does_not_expect_an_alert_for_a_luld_pause_on_a_name_not_held():
    s, e = make(watch(held={"GME": "20 shares"}))
    e.ingest(item("a", "halts_nasdaq", "halt", "NVDA trading halt LUDP (NVIDIA Corp)", symbol="NVDA", code="LUDP"), T0)
    e.ingest(item("b", "halts_nasdaq", "halt", "GME trading halt LUDP (GameStop Corp.)", symbol="GME", code="LUDP"), T0)
    ev = validate.halt_events(s, watch(held={"GME": "20 shares"}), PUB.timestamp() - 10, PUB.timestamp() + 10)
    assert [x["name"] for x in ev] == ["GME"]


# ---- item 3: message standard v1 ------------------------------------------------------------------------------------

def _format_check():
    path = Path(os.environ.get("WODEN_SCRIPTS", r"C:\Users\you\AppData\Local\hermes\profiles\woden\scripts")) / "format_check.py"
    if not path.exists():
        pytest.skip("format_check.py not found")
    spec = importlib.util.spec_from_file_location("format_check_v2fix", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["format_check_v2fix"] = mod
    spec.loader.exec_module(mod)
    return mod


RAW = ("Source:", "Price:", "Position:", "Woden analysis", "LUDP", "LULD", "5.02", "8-K", "MISSING", "UNCONFIRMED", "held (")
PRICE = {"price": 186.22, "pct": 2.49, "asOf": "x", "source": "E*TRADE"}


def all_kinds():
    """One alert of every kind news-watch sends: halt, LULD, filing, relay (unconfirmed), follow-ups, market, shock."""
    out = {}
    w = watch(held={"NVDA": "10 shares", "GME": "20 shares"})
    s, e = make(w, price_fn=lambda sym: PRICE)
    out["halt"] = e.ingest(item("h", "halts_nasdaq", "halt", "GME trading halt T1 (GameStop Corp.)", symbol="GME", code="T1"), T0)[0]
    out["luld"] = e.ingest(item("l", "halts_nasdaq", "halt", "NVDA trading halt LUDP (NVIDIA Corp)", symbol="NVDA", code="LUDP"), T0)[0]
    out["filing"] = e.ingest(item("f", "sec_8k", "filing", "8-K APPLE INC", form="8-K", items=["5.02", "9.01"], symbol="AAPL"), T0)[0]
    s2, e2 = make(w, price_fn=lambda sym: PRICE)
    out["relay"] = e2.ingest(item("r", "fj", "relay", "BREAKING: Nvidia CEO resigns after $500 million probe"), T0)[0]
    out["confirmed"] = e2.ingest(item("c", "sec_8k", "filing", "8-K NVIDIA", form="8-K", items=["5.02"], cik=1045810), T0 + 60)[0]
    s3, e3 = make(w)
    e3.ingest(item("a", "newsroom:NVDA", "newsroom", "Nvidia CEO resigns", symbol="NVDA"), T0)
    out["reversed"] = e3.ingest(item("b", "newsroom:NVDA", "newsroom", "NVIDIA Board reinstates Jensen Huang as CEO", symbol="NVDA"), T0 + 60)[0]
    s4, e4 = make(w)
    e4.ingest(item("t1", "fj", "relay", "Trump: new tariffs on all chip imports starting Monday"), T0)
    out["market"] = e4.ingest(item("t2", "bsky:reuters.com", "outlet", "Trump says new tariffs on chip imports start Monday"), T0 + 60)[0]
    out["shock"] = e4.shock({"event": "futures_shock", "symbol": "ES=F", "direction": "down", "text": "S&P 500 futures down 2.1% in 60 minutes, now 6,900.00",
                             "source": "Yahoo", "asOf": "2026-11-24T09:07:00-06:00", "pct": -2.1, "price": 6900.0, "window": "60m"}, T0)[0]
    return out


def test_every_alert_kind_passes_format_check_and_has_no_raw_labels_or_codes():
    fc = _format_check()
    kinds = all_kinds()
    assert set(kinds) == {"halt", "luld", "filing", "relay", "confirmed", "reversed", "market", "shock"}
    for kind, a in kinds.items():
        res = fc.check(a["text"])
        assert res["ok"], (kind, res["failures"], a["text"])
        for bad in RAW:
            assert bad not in a["text"], (kind, bad, a["text"])
        lines = a["text"].splitlines()
        assert lines[0].startswith("**🚨 ") and lines[0].endswith(" CT**"), (kind, lines[0])


def test_alert_layout_title_plain_line_and_live_price():
    kinds = all_kinds()
    t = kinds["halt"]["text"].splitlines()
    assert t[0] == "**🚨 GameStop (GME) · trading halt · 09:07 CT**" and t[1] == ""
    assert t[2] == "Trading is halted while company news is pending. You cannot trade it until it resumes. You hold 20 shares."
    assert t[3] == "$186.22 · **+2.5%**" and len(t) == 4
    r = kinds["relay"]["text"]
    assert "unconfirmed" in r.splitlines()[0] and "Only FinancialJuice reports it so far." in r and "500 million dollars" in r
    assert kinds["filing"]["text"].splitlines()[2].startswith("Apple filed an SEC report on a leadership change.")
    assert "$" not in kinds["market"]["text"] and "$" not in kinds["shock"]["text"]  # market alerts carry no stock price line


def test_price_line_and_percent_text():
    assert render.price_line({"price": 1234.5, "pct": -1.26}) == "$1,234.50 · **-1.3%**"
    assert render.price_line({"price": 10.0, "pct": -0.04}) == "$10.00 · **0.0%**"  # never "-0.0%"
    assert render.price_line({"price": 10.0, "pct": None}) is None and render.price_line(None) is None


def test_no_quote_means_no_price_line_and_no_label():
    s, e = make(price_fn=lambda sym: None)
    a = e.ingest(item("h", "halts_nasdaq", "halt", "GME trading halt T1 (GameStop Corp.)", symbol="GME", code="T1"), T0)[0]
    assert len(a["text"].splitlines()) == 3 and "MISSING" not in a["text"] and "Price" not in a["text"]


def test_wake_summary_is_the_title_and_plain_line(tmp_path, monkeypatch):
    monkeypatch.setenv("WODEN_WAKE_DIR", str(tmp_path))
    a = all_kinds()["halt"]
    p = wake_out.emit(a)
    body = json.loads(p.read_text())
    assert body["summary"].startswith("🚨 GameStop (GME) · trading halt · 09:07 CT. Trading is halted") and "**" not in body["summary"]


SCRIPT = Path(os.environ.get("WODEN_SCRIPTS", r"C:\Users\you\AppData\Local\hermes\profiles\woden\scripts")) / "news_watch.py"


@pytest.mark.skipif(not SCRIPT.exists(), reason="Woden scripts folder not found")
def test_script_logs_quiet_luld_pauses_and_sends_nothing(tmp_path):
    import subprocess
    payload = {"ok": True, "data": {"alerts": [], "health": [], "failures": [],
                                    "quiet": [{"symbol": "NVPS", "code": "LUDP", "held": False, "at": "09:07 CT", "alert": False}]}}
    py = f"import json,sys; print({json.dumps(json.dumps(payload))})"
    env = {**os.environ, "NW_COMMAND": json.dumps([sys.executable, "-c", py]), "NW_STATE_DIR": str(tmp_path / "st"), "NW_LOG": str(tmp_path / "log.txt")}
    r = subprocess.run([sys.executable, str(SCRIPT)], capture_output=True, text=True, env=env, timeout=60)
    assert r.returncode == 0 and r.stdout == ""
    assert "LULD NVPS code=LUDP held=False" in (tmp_path / "log.txt").read_text(encoding="utf-8")


def test_headline_cleaner_drops_links_dollars_and_extra_sentences():
    assert render.clean_headline("Norway's Equinor signs 18-year gas supply deal with Germany's VNG reut.rs/3VNSqOS") == \
        "Norway's Equinor signs 18-year gas supply deal with Germany's VNG."
    assert render.clean_headline("**BREAKING:** Intel prices $20 billion stock offering. Shares fall after the news.") == \
        "Intel prices 20 billion dollars stock offering."
    long = "Nvidia reinstated Jensen Huang just 11 days after his resignation, capping a dramatic turnaround that followed pressure from President Trump and big investors"
    out = render.clean_headline(long)
    assert out.endswith("…") and len(out) <= 152 and "...." not in out
