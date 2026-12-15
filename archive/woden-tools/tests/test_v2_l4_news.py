"""Lane v2-L4: news watcher and newsletter. Offline: fixtures and fake fetchers, no network."""

import json
import os
import subprocess
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

import news_doc_helpers as docs
from woden_data.news import dedupe, engine as eng, futures, market_data, newsletter, replay, tags, validate, wake_out, watchsets
from woden_data.news.poll import run_once
from woden_data.news.store import Store
from woden_data.sources import news_http
from woden_data.sources import news_watch_feeds as feeds

T0 = datetime(2026, 11, 24, 12, 0, tzinfo=timezone.utc).timestamp()  # 06:00 CT, Tuesday


def watch(held=None, names=None):
    return watchsets.WatchSet(held=held or {"GME": "20 shares"}, watch={"NVDA", "AAPL", "F"},
                              names=names or {"NVDA": "Nvidia", "GME": "GameStop", "AAPL": "Apple"},
                              cik={1045810: "NVDA"}).build()


def item(key, source, family, title, age=0, **kw):
    base = {"key": key, "source": source, "family": family, "title": title, "url": None, "text": "", "form": None,
            "items": [], "cik": None, "symbol": None, "halt": None,
            "published": datetime.fromtimestamp(T0 - age, timezone.utc)}
    base.update(kw)
    return base


def make(watch_set=None, **kw):
    s = Store(":memory:")
    return s, eng.Engine(s, watch_set or watch(), **kw)


# ---- tags and dedupe --------------------------------------------------------------------------------------------

def test_tags_sec_items_and_headlines():
    t, sub, mk = tags.tag_item(item("a", "sec_8k", "filing", "8-K NVIDIA CORP", form="8-K", items=["5.02", "9.01"]))
    assert t == ["officer_change"] and mk == []
    t, sub, _ = tags.tag_item(item("b", "fj", "relay", "BREAKING: NVIDIA Board reinstates Jensen Huang as CEO"))
    assert t == ["officer_change"] and sub == "reinstate"
    t, sub, _ = tags.tag_item(item("c", "fj", "relay", "Acme CEO resigns effective immediately"))
    assert sub == "resign"
    assert tags.tag_item(item("d", "fj", "relay", "Company prices $500 million convertible offering"))[0] == ["offering"]
    assert tags.tag_item(item("e", "fj", "relay", "Japanese Composite PMI Flash Actual 51.5"))[0] == []


def test_tags_market_wide_and_speaker():
    _, _, mk = tags.tag_item(item("a", "fj", "relay", "Trump: I will raise tariffs on China chips tomorrow"))
    assert "tariff" in mk and "president_remark" in mk
    _, _, mk = tags.tag_item(item("b", "fj", "relay", "Trump: nice weather in Florida today"))
    assert mk == []
    _, _, mk = tags.tag_item(item("c", "fj", "relay", "Fed announces emergency rate cut"))
    assert "fed" in mk


def test_dedupe_similarity():
    assert dedupe.same_story("BREAKING: Nvidia board reinstates Huang as CEO - Reuters", "Nvidia board reinstates Huang as CEO")
    assert not dedupe.same_story("Nvidia board reinstates Huang", "Apple opens new store in Texas")
    assert dedupe.overlap("Nvidia reinstates Huang", "Nvidia board reinstates Huang as chief executive officer today") >= 0.8


# ---- parsers ----------------------------------------------------------------------------------------------------

SEC_ATOM = """<?xml version="1.0" encoding="ISO-8859-1" ?>
<feed xmlns="http://www.w3.org/2005/Atom"><title>Latest Filings</title><entry>
<title>8-K - NVIDIA CORP (0001045810) (Filer)</title>
<link rel="alternate" type="text/html" href="https://www.sec.gov/Archives/edgar/data/1045810/000104581026000090/0001045810-26-000090-index.htm"/>
<summary type="html">&lt;b&gt;Filed:&lt;/b&gt; 2026-11-23 &lt;b&gt;AccNo:&lt;/b&gt; 0001045810-26-000090 &lt;b&gt;Size:&lt;/b&gt; 90 KB
&lt;br&gt;Item 5.02: Departure of Directors
&lt;br&gt;Item 9.01: Financial Statements and Exhibits</summary>
<updated>2026-11-23T08:57:54-05:00</updated></entry></feed>"""

HALTS = """<?xml version="1.0" encoding="utf-8"?><rss version="2.0" xmlns:ndaq="http://www.nasdaqtrader.com/"><channel><title>x</title>
<item><title>GME</title><ndaq:HaltDate>11/23/2026</ndaq:HaltDate><ndaq:HaltTime>19:50:00.000</ndaq:HaltTime>
<ndaq:IssueSymbol>GME</ndaq:IssueSymbol><ndaq:IssueName>GameStop</ndaq:IssueName><ndaq:Market>NYSE</ndaq:Market>
<ndaq:ReasonCode>T1</ndaq:ReasonCode><ndaq:ResumptionTradeTime /></item></channel></rss>"""

FJ = """<rss version="2.0"><channel><title>FJ</title><item><title>FinancialJuice: BREAKING: Acme CEO resigns</title>
<link>https://www.financialjuice.com/News/1/x.aspx?xy=rss</link><pubDate>Tue, 24 Nov 2026 12:00:00 GMT</pubDate></item></channel></rss>"""


def test_parsers():
    row = feeds.parse_sec_atom(SEC_ATOM)[0]
    assert row["cik"] == 1045810 and row["items"] == ["5.02", "9.01"] and row["key"] == "sec:0001045810-26-000090"
    assert row["published"].isoformat() == "2026-11-23T13:57:54+00:00"  # acceptance time to the second
    h = feeds.parse_halts_nasdaq(HALTS)[0]
    assert h["symbol"] == "GME" and h["halt"]["code"] == "T1" and h["published"].isoformat() == "2026-11-24T00:50:00+00:00"
    f = feeds.parse_fj_rss(FJ)[0]
    assert f["title"] == "BREAKING: Acme CEO resigns" and "?" not in f["url"]
    with pytest.raises(Exception):
        feeds.parse_sec_atom("<rss/>")


def test_watchsets_load_and_match(tmp_path):
    (tmp_path / "state").mkdir()
    (tmp_path / "state" / "portfolio_state.json").write_text(json.dumps(
        {"stock": {"positions": [{"symbol": "GME", "quantity": 20.0}]}, "options": {"positions": [{"underlying": "GME", "quantity": 4.0}]}}))
    (tmp_path / "state" / "ticker_names.json").write_text(json.dumps({"NVDA": "NVIDIA Corporation", "GME": "GameStop Corp."}))
    (tmp_path / "watchlist-etrade.txt").write_text("# comment\nNVDA GME VIX F\n")
    w = watchsets.load(tmp_path)
    assert w.held == {"GME": "20 shares and 4 option contracts"} and w.watch == {"NVDA", "GME", "F"}
    assert w.names["NVDA"] == "NVIDIA" and w.label("NVDA") == "NVIDIA (NVDA)"
    assert w.tickers_in({"title": "Nvidia unveils chips", "text": ""}) == ["NVDA"] or w.tickers_in({"title": "NVIDIA unveils chips"}) == ["NVDA"]
    assert w.tickers_in({"title": "Ford beats estimates (F)", "text": ""}) == ["F"]
    assert w.tickers_in({"title": "F-35 order", "text": ""}) == []


# ---- alert rule -------------------------------------------------------------------------------------------------

def test_primary_source_alerts_once_and_followups_stay_quiet():
    s, e = make()
    docs.attach(e, {"s1": docs.NVDA_RESIGNED})
    a = e.ingest(item("s1", "sec_8k", "filing", "8-K NVIDIA CORP", form="8-K", items=["5.02"], cik=1045810,
                      url=docs.filing_url("s1")), T0)
    assert len(a) == 1 and a[0]["confirmed"] and a[0]["symbol"] == "NVDA" and a[0]["text"].startswith("**🚨 Nvidia (NVDA)")
    assert e.ingest(item("b1", "bsky:wsj.com", "outlet", "Nvidia CEO resigns", age=-30), T0 + 30) == []
    assert e.ingest(item("s1", "sec_8k", "filing", "8-K NVIDIA CORP"), T0 + 60) == []  # same key
    assert s.counts()["alerts"] == 1


def test_relay_on_held_name_tier1_alerts_unconfirmed_then_confirmed_update():
    w = watch(held={"NVDA": "5 shares"})
    s, e = make(w)
    a = e.ingest(item("f1", "fj", "relay", "BREAKING: Nvidia CEO resigns"), T0)
    assert len(a) == 1 and not a[0]["confirmed"] and "Not confirmed yet" in a[0]["text"] and "you hold 5 shares" in a[0]["text"]
    docs.attach(e, {"s1": docs.NVDA_RESIGNED})
    up = e.ingest(item("s1", "sec_8k", "filing", "8-K NVIDIA CORP", form="8-K", items=["5.02"], cik=1045810, age=-60,
                       url=docs.filing_url("s1")), T0 + 60)
    assert [u["kind"] for u in up] == ["confirmed"]
    assert e.ingest(item("s2", "sec_8k", "filing", "8-K/A NVIDIA", form="8-K", items=["5.02"], cik=1045810), T0 + 70) == []


def test_relay_on_watchlist_name_waits_for_second_source_or_price_move():
    s, e = make(move_fn=lambda sym: 2.5)
    assert e.ingest(item("f1", "fj", "relay", "Nvidia to acquire Acme in all-stock deal"), T0) == []
    assert e.sweep(T0 + 300) == []  # inside the 10-minute wait
    out = e.sweep(T0 + 601)
    assert len(out) == 1 and not out[0]["confirmed"] and "2.5%" in out[0]["why"]
    s2, e2 = make(move_fn=lambda sym: 0.4)
    e2.ingest(item("f1", "fj", "relay", "Nvidia to acquire Acme in all-stock deal"), T0)
    assert e2.sweep(T0 + 601) == [] and s2.pending_clusters() == []
    s3, e3 = make()
    e3.ingest(item("f1", "fj", "relay", "Nvidia to acquire Acme in all-stock deal"), T0)
    assert len(e3.ingest(item("g1", "gnews_wire", "outlet", "Nvidia to acquire Acme - Reuters", age=-60), T0 + 60)) == 1


def test_six_hour_limit_reversal_and_old_items():
    s, e = make()
    assert len(e.ingest(item("a", "newsroom:NVDA", "newsroom", "Nvidia CEO resigns", symbol="NVDA"), T0)) == 1
    rev = e.ingest(item("b", "newsroom:NVDA", "newsroom", "NVIDIA Board reinstates Jensen Huang as CEO", symbol="NVDA", age=-120), T0 + 120)
    assert [u["kind"] for u in rev] == ["reversed"]
    assert e.ingest(item("c", "newsroom:NVDA", "newsroom", "Nvidia names new CFO", symbol="NVDA", age=-5 * 3600), T0 + 5 * 3600) == []
    new = e.ingest(item("d", "newsroom:NVDA", "newsroom", "Nvidia chief financial officer departs", symbol="NVDA", age=-6 * 3600 - 5), T0 + 6 * 3600 + 5)
    assert len(new) == 1  # a new 6-hour window
    s2, e2 = make()
    assert e2.ingest(item("o", "sec_8k", "filing", "8-K NVIDIA", form="8-K", items=["5.02"], cik=1045810, age=7200), T0) == []
    assert e2.stats["stale"] == 1


def test_market_shock_needs_second_source_or_government_source():
    s, e = make()
    assert e.ingest(item("f1", "fj", "relay", "Trump: new tariffs on all chip imports starting Monday"), T0) == []
    out = e.ingest(item("r1", "bsky:reuters.com", "outlet", "Trump says new tariffs on chip imports start Monday", age=-120), T0 + 120)
    assert len(out) == 1 and out[0]["name"] == "MARKET" and out[0]["confirmed"]
    s2, e2 = make()
    assert len(e2.ingest(item("w1", "wh0", "gov", "Fact Sheet: tariff action on semiconductors"), T0)) == 1
    s3, e3 = make()
    e3.ingest(item("f1", "fj", "relay", "Trump: new tariffs on all chip imports starting Monday"), T0)
    assert e3.ingest(item("r1", "bsky:reuters.com", "outlet", "Trump says new tariffs on chip imports start Monday", age=-900), T0 + 900) == []


def test_halt_on_watched_name_and_resumed_halt():
    s, e = make()
    h = item("h1", "halts_nasdaq", "halt", "GME trading halt T1", symbol="GME", halt={"code": "T1", "resumed": False})
    a = e.ingest(h, T0)
    assert len(a) == 1 and a[0]["event"] == "halt" and "you hold" in a[0]["text"]
    s2, e2 = make()
    assert e2.ingest(item("h2", "halts_nyse", "halt", "GME trading halt", symbol="GME", halt={"code": "T1", "resumed": True}), T0) == []


# ---- futures shock ------------------------------------------------------------------------------------------------

def test_futures_shock_rules():
    pts = [(int(T0) + i * 300, 7000.0 + (i * 1.0)) for i in range(40)]
    assert futures.evaluate_futures("ES=F", "S&P 500 futures", pts, T0 + 12000) == []
    drop = pts[:-1] + [(pts[-1][0], 6900.0)]
    out = futures.evaluate_futures("ES=F", "S&P 500 futures", drop, pts[-1][0])
    assert out and out[0]["direction"] == "down" and out[0]["event"] == "futures_shock"
    assert futures.evaluate_day_move("CL=F", "Crude oil", "crude_shock", 66.0, 60.0, 5.0)["pct"] == 10.0
    assert futures.evaluate_day_move("CL=F", "Crude oil", "crude_shock", 61.0, 60.0, 5.0) is None
    y = futures.evaluate_day_move("^TNX", "10-year yield", "yield_shock", 4.40, 4.20, 15.0, unit_scale=100.0)
    assert y and y["pct"] == 20.0 and "basis points" in y["text"]
    assert futures.in_session(datetime(2026, 11, 24, 15, 0, tzinfo=timezone.utc).timestamp())  # 09:00 CT Tuesday
    assert not futures.in_session(datetime(2026, 11, 22, 17, 0, tzinfo=timezone.utc).timestamp())  # Sunday


def test_engine_shock_limit_six_hours():
    s, e = make()
    sh = {"name": "MARKET", "event": "futures_shock", "symbol": "ES=F", "direction": "down", "pct": -1.2, "price": 6900.0,
          "asOf": "2026-11-24T06:00:00-06:00", "source": "Yahoo", "window": "in 60 minutes", "text": "S&P 500 futures down 1.2% in 60 minutes"}
    assert len(e.shock(sh, T0)) == 1
    assert e.shock(sh, T0 + 600) == []
    assert e.shock({**sh, "symbol": "NQ=F"}, T0 + 600) == []  # same event, 6 hours


# ---- replay of the 2 Nvidia filings -----------------------------------------------------------------------------

def test_nvidia_replay_one_alert_each_within_three_minutes():
    r = replay.run("nvidia")
    assert r["pass"]
    by = {c["case"]: c for c in r["cases"]}
    assert by["nvda-1112-resignation"]["alerts"] == 1 and by["nvda-1112-resignation"]["delay_s"] <= 180
    assert by["nvda-1123-reinstatement"]["alerts"] == 1 and by["nvda-1123-reinstatement"]["delay_s"] <= 180
    assert all(c["updates"] == [] for c in r["cases"])


# ---- poll end to end with a fake fetcher --------------------------------------------------------------------------

class FakeFetcher:
    requests_made = 0

    def __init__(self, replies):
        self.replies = replies
        self.calls = []

    def get_text(self, url, accept="*/*"):
        self.calls.append(url)
        for frag, body in self.replies.items():
            if frag in url:
                if isinstance(body, Exception):
                    raise body
                return body
        raise news_http.FetchError("HTTP 404 from test")


def test_poll_run_once_alerts_and_respects_poll_gaps():
    now = datetime(2026, 11, 24, 14, 0, tzinfo=timezone.utc).timestamp()  # 08:00 CT
    sec = SEC_ATOM.replace("2026-11-23T08:57:54-05:00", datetime.fromtimestamp(now - 30, timezone.utc).isoformat())
    url = "https://www.sec.gov/Archives/edgar/data/1045810/000104581026000090/0001045810-26-000090-index.htm"
    page = docs.index_page("0001045810-26-000090")
    f = FakeFetcher({url: page, "-main.htm": docs.eight_k(docs.NVDA_RESIGNED), "type=8-K": sec, "financialjuice.com/feed": FJ.replace("Tue, 24 Nov 2026 12:00:00 GMT", "Tue, 24 Nov 2026 13:59:00 GMT"),
                     "company_tickers": json.dumps({"0": {"cik_str": 1045810, "ticker": "NVDA", "title": "NVIDIA CORP"}})})
    s = Store(":memory:")
    out = run_once(s, watch(), f, now, do_shock=False)
    assert len(out["alerts"]) == 1 and out["alerts"][0]["symbol"] == "NVDA"
    assert any(p["source"] == "sec_8k" and p["new"] == 1 for p in out["polled"])
    failing = [p["source"] for p in out["polled"] if p["error"]]
    assert "halts_nasdaq" in failing  # a down source is listed, not hidden
    again = run_once(s, watch(), f, now + 20, do_shock=False)
    assert again["polled"] == [] and again["alerts"] == []  # inside the 60-second gap


def test_fetcher_allowlist():
    with pytest.raises(news_http.FetchError):
        news_http.check_url("https://example.com/feed")
    with pytest.raises(news_http.FetchError):
        news_http.check_url("http://www.sec.gov/x")
    assert news_http.check_url("https://data.sec.gov/submissions/CIK0001045810.json") == "data.sec.gov"


# ---- newsletter, validation, wake, script -----------------------------------------------------------------------

def test_newsletter_build_and_render(monkeypatch):
    now = datetime(2026, 11, 24, 12, 50, tzinfo=timezone.utc).timestamp()  # 06:50 CT Tuesday
    s, e = make()
    e.ingest(item("w1", "wh0", "gov", "Fact Sheet: tariff action on semiconductors", age=3600), now - 3600)
    e.ingest(item("n1", "newsroom:NVDA", "newsroom", "Nvidia names new CFO", symbol="NVDA", age=7200), now - 7200)
    chart = json.dumps({"chart": {"result": [{"meta": {"chartPreviousClose": 100.0}, "timestamp": [1, 2],
                                              "indicators": {"quote": [{"close": [101.0, 102.0]}]}}]}})
    f = FakeFetcher({"ES=F": chart, "NQ=F": chart, "CL=F": chart, "GC=F": chart})  # the rest fail -> MISSING
    d = newsletter.build(s, watch(), f, now, include_calendar=False,
                         quote_fn=lambda syms: {"NVDA": {"symbol": "NVDA", "price": 170.0, "pct": 3.1, "asOf": "x", "source": "E*TRADE"}})
    lines = d["text"].splitlines()
    assert len(lines) <= 30 and "S&P fut +2.00%" in d["text"] and "MISSING" in d["text"]
    assert d["stories"][0]["name"] == "MARKET" and d["names"]["gaps"][0]["symbol"] == "NVDA"
    assert d["coversHours"] == 24


def test_validation_table_passes_and_fails():
    base = datetime(2026, 11, 23, 13, 0, tzinfo=timezone.utc).timestamp()
    events = [{"name": "NVDA", "event": "officer_change", "t": base + i * 900, "kind": "sec", "ref": str(i), "items": [], "tier1": True}
              for i in range(10)]
    alerts = [{"id": i, "name": "NVDA", "event": "officer_change", "sent_at": base + i * 900 + 100, "first_public": None, "text": "x"}
              for i in range(10)]
    built = {"2026-11-23": base - 3600 * 7, "2026-11-24": base + 86400 - 3600 * 7}
    ok = validate.evaluate(events, alerts, date(2026, 11, 23), date(2026, 11, 24), built, "07:00")
    assert ok["pass"], ok["table"]
    bad = validate.evaluate(events, alerts[:8], date(2026, 11, 23), date(2026, 11, 24), built, "07:00")
    assert not bad["pass"] and [r for r in bad["table"] if r["check"] == "Misses"][0]["pass"] is False
    slow = validate.evaluate(events, [{**a, "sent_at": a["sent_at"] + 400} for a in alerts], date(2026, 11, 23), date(2026, 11, 24), built)
    assert not slow["pass"]


def test_wake_file_written_and_deduped(tmp_path, monkeypatch):
    monkeypatch.setenv("WODEN_WAKE_DIR", str(tmp_path))
    a = {"kind": "alert", "event": "officer_change", "symbol": "NVDA", "text": "Nvidia (NVDA): officer change.\nmore",
         "dedupe_key": "news:NVDA:officer_change", "data": {"x": 1}}
    p = wake_out.emit(a)
    body = json.loads(p.read_text())
    assert body["v"] == 1 and body["source"] == "news-watch" and body["kind"] == "news" and body["symbol"] == "NVDA"
    assert wake_out.emit(a) is None
    assert wake_out.emit({**a, "kind": "confirmed"}) is None


SCRIPT = Path(os.environ.get("WODEN_SCRIPTS", r"C:\Users\you\AppData\Local\hermes\profiles\woden\scripts")) / "news_watch.py"


def _run_script(tmp_path, payload, code=0):
    py = f"import json,sys; print({json.dumps(json.dumps(payload))}); sys.exit({code})"
    env = {**os.environ, "NW_COMMAND": json.dumps([sys.executable, "-c", py]), "NW_STATE_DIR": str(tmp_path / "st"),
           "NW_LOG": str(tmp_path / "log.txt")}
    return subprocess.run([sys.executable, str(SCRIPT)], capture_output=True, text=True, env=env, timeout=60)


@pytest.mark.skipif(not SCRIPT.exists(), reason="Woden scripts folder not found")
def test_script_prints_alert_text_only_and_stays_silent_otherwise(tmp_path):
    msg = "Nvidia (NVDA): officer or director change. 8-K filed (Items 5.02).\nSource: SEC 8-K at 07:52:41 CT."
    r = _run_script(tmp_path, {"ok": True, "data": {"alerts": [{"text": msg, "name": "NVDA", "event": "officer_change"}],
                                                    "health": ["fj: ERROR x"], "failures": [], "polled": 3, "newItems": 2}})
    assert r.returncode == 0 and r.stdout.strip() == msg and "ERROR" not in r.stdout  # health never reaches the chat
    assert json.loads((tmp_path / "st" / "news_watch_health.json").read_text())["health"] == ["fj: ERROR x"]
    quiet = _run_script(tmp_path, {"ok": True, "data": {"alerts": [], "health": [], "failures": []}})
    assert quiet.returncode == 0 and quiet.stdout == ""
    bad = _run_script(tmp_path, {"ok": False}, code=6)
    assert bad.returncode == 1 and "news_watch FAIL" in bad.stdout


def test_run_lock_blocks_a_second_run_and_stale_lock_is_taken(tmp_path):
    a, b = Store(tmp_path / "n.sqlite"), Store(tmp_path / "n.sqlite")
    assert a.try_lock() and not b.try_lock()  # a second cron run skips: no double alert
    old = tmp_path / "n.lock"
    os.utime(old, (1, 1))
    assert b.try_lock()  # a crashed run leaves a stale lock; it is taken after 120 s
    a.close(); b.close()
    assert not old.exists()
