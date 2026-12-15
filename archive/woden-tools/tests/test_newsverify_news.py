"""NEWSVERIFY (owner 11/25): a filing is read before an alert is sent. Fixtures and fakes only; no network.

tests/fixtures/news_verify/ holds the real public SEC files of the ANT 8-K and the PLTR Form 4 and the replay of the
three incidents.
"""

import importlib.util
import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path

import pytest

import news_doc_helpers as docs
from woden_data.news import engine as eng, filing_read, filing_rules as rules, poll, replay, review, watchsets
from woden_data.news.store import Store
from woden_data.sources import news_watch_feeds as feeds
from woden_data.sources.news_http import FetchError

FIX = Path(__file__).parent / "fixtures" / "news_verify"
INCIDENTS = str(FIX / "incidents.json")
SCRIPTS = Path(os.environ.get("WODEN_SCRIPTS", r"C:\Users\you\AppData\Local\hermes\profiles\woden\scripts"))
T0 = datetime(2026, 11, 25, 21, 11, tzinfo=timezone.utc).timestamp()
SPECULATIVE = ("reprice", "move the stock", "dilute", "next big move", "hits the stock", "change the thesis", "lose most")


def watch(**kw):
    base = {"held": {"NVDA": "10 shares"}, "watch": {"NVDA", "AAPL", "PLTR"}, "names": {"NVDA": "Nvidia", "AAPL": "Apple"},
            "cik": {1045810: "NVDA", 320193: "AAPL", 1321655: "PLTR"}}
    base.update(kw)
    return watchsets.WatchSet(**base).build()


def filing(key, form="8-K", cik=1045810, age=60, now=T0, **kw):
    base = {"key": key, "source": "sec_8k", "family": "filing", "title": f"{form} NVIDIA CORP", "form": form, "cik": cik,
            "items": ["1.01"], "url": docs.filing_url(key), "text": "", "symbol": None, "halt": None,
            "published": datetime.fromtimestamp(now - age, timezone.utc)}
    base.update(kw)
    return base


def engine(served: dict | None = None):
    e = eng.Engine(Store(":memory:"), watch(), price_fn=lambda s: None)
    if served is not None:
        docs.attach(e, served)
    return e


def read(*sections):
    return rules.read_8k(docs.eight_k(*sections), "Acme")


# ---- 1. the TEXT decides the event, not the item code -------------------------------------------------------------

def test_item_101_is_a_deal_only_when_the_text_names_one():
    for text in (
        "On November 25, 2026, the Company entered into an Agreement and Plan of Merger with Beta Inc. for $4.2 billion.",
        "On November 25, 2026, the Company agreed to acquire Beta Inc. for $900 million in cash.",
        "On November 25, 2026, the Company entered into an Asset Purchase Agreement with Beta Inc. to sell its chip unit.",
        "On November 25, 2026, the Company completed the acquisition of Beta Inc.",
        "On November 25, 2026, Acme Inc. entered into a $4.2 billion Agreement and Plan of Merger with Beta Co.",
        "On November 25, 2026, the Company agreed to sell its networking business to Beta Inc. for $2 billion.",
    ):
        got = read(("1.01", text))
        assert (got.outcome, got.event) == ("event", "mna"), (text, got)
    for text in (
        "On November 25, 2026, the Company entered into a $5 billion revolving credit agreement with a group of banks.",
        "The credit agreement restricts the ability of the Company to agree to merge with or acquire another business.",
        "On November 25, 2026, the Company granted Beta Inc. an option to acquire 500,000 shares of common stock.",
        "On November 25, 2026, the Company completed the sale of $500 million aggregate principal amount of senior notes.",
        "On November 25, 2026, the Company entered into a supply agreement with Beta Inc. for memory chips.",
    ):
        got = read(("1.01", text))
        assert got.outcome == "held" and "1.01" in got.reason, (text, got)


def test_each_event_kind_is_read_from_its_text():
    cases = {
        "officer_change": ("5.02", "On November 24, 2026, Jane Roe resigned as Chief Financial Officer of the Company."),
        "restatement": ("4.02", "The audit committee concluded that the 2025 financial statements should no longer be relied upon."),
        "bankruptcy": ("1.03", "On November 24, 2026, the Company filed voluntary petitions under Chapter 11 in Delaware."),
        "delisting": ("3.01", "On November 24, 2026, the Company received a notice that it is not in compliance with Listing Rule 5450."),
        "results": ("2.02", "On November 24, 2026, the Company issued a press release announcing its financial results for the quarter."),
        "restructuring": ("2.05", "On November 24, 2026, the Company approved a restructuring plan that cuts 900 jobs."),
        "offering": ("8.01", "On November 24, 2026, the Company priced an underwritten public offering of 10,000,000 shares at $20.00."),
    }
    for event, section in cases.items():
        got = read(section, ("9.01", "Exhibit 99.1 Press release."))
        assert (got.outcome, got.event) == ("event", event), (event, got)
        assert "$" not in got.fact and "(" not in got.fact, got.fact
    assert read(cases["officer_change"]).sub == "resign"
    assert "20.00 dollars" in read(cases["offering"]).fact
    # the heading title alone is not an event
    got = read(("5.02", "Departure of Directors; Election of Directors; Appointment of Certain Officers."))
    assert got.outcome == "held"


# ---- 2. routine filings are stored, never sent ----------------------------------------------------------------------

def test_routine_filings_never_alert():
    for sections, word in (
        ((("5.03", "On November 24, 2026, the amended and restated bylaws became effective."), ("9.01", "Exhibit 3.2 Bylaws.")), "bylaw"),
        ((("7.01", "The Company intends to use its website and social media channels to disclose material information."),), "Reg FD"),
        ((("9.01", "Exhibit 99.1 Investor materials."),), "exhibits"),
        ((("8.01", "The Company is filing as Exhibit 5.1 an opinion of counsel for its registration statement."), ("9.01", "Exhibit 5.1.")),
         "registration"),
        ((("5.03", "On November 24, 2026, the restated charter became effective."),
          ("1.01", "In connection with the closing of its initial public offering, the Company entered into a stockholders agreement."),
          ("3.02", "The Company completed a private placement of 5,000,000 shares."),
          ("5.02", "In connection with the closing of the IPO, Jane Roe was appointed as a director.")), "IPO closing"),
    ):
        got = read(*sections)
        assert got.outcome == "routine" and word in got.reason, (word, got)
    # a later offering that only mentions an old IPO is still an offering
    got = read(("8.01", "Since the closing of the IPO in 2020 the Company has grown. "
                        "On November 24, 2026, the Company priced a $1.5 billion underwritten public offering of common stock."))
    assert got.event == "offering", got
    # an IPO closing filing does not hide a real departure
    got = read(("8.01", "On November 24, 2026, the Company completed its initial public offering."),
               ("5.02", "On November 24, 2026, Jane Roe resigned as Chief Executive Officer."))
    assert got.event == "officer_change"


# ---- 3. the alert states the fact and links the filing -------------------------------------------------------------

def test_alert_states_the_fact_with_a_link_and_no_guess():
    e = engine({"k1": ("1.01", "On November 25, 2026, the Company (the \"Buyer\") agreed to acquire Beta Inc. for $4.2 billion.")})
    out = e.ingest(filing("k1"), T0)
    lines = out[0]["text"].split("\n")
    assert lines[1] == (f"On November 25, 2026, Nvidia agreed to acquire Beta Inc. for 4.2 billion dollars. "
                        f"[Read the filing]({docs.filing_url('k1')})")
    assert len(lines) == 3 and not any(w in out[0]["text"] for w in SPECULATIVE) and "8-K" not in lines[1].split("[")[0]
    assert out[0]["data"]["filing"] == docs.filing_url("k1")
    assert not any(k in eng.WHY_WORDS for k in ("officer_change", "restatement", "bankruptcy", "delisting", "mna", "results",
                                                "offering", "restructuring"))


@pytest.mark.skipif(not (SCRIPTS / "format_check.py").exists(), reason="Woden format_check not found")
def test_filing_alerts_pass_the_message_format_check():
    spec = importlib.util.spec_from_file_location("format_check_newsverify", SCRIPTS / "format_check.py")
    fc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fc)
    thiel = replay.run(INCIDENTS)["cases"][1]["alert_text"]
    deal = engine({"k1": ("2.01", "On November 25, 2026, the Board announced the completion of the acquisition of Beta Inc. "
                                  "for $4.2 billion.")}).ingest(filing("k1"), T0)[0]["text"]
    for text in (thiel, deal):
        result = fc.check(text, require_stamp=False)
        assert result["ok"], (result["failures"], text)


# ---- 4 and 6. the three incidents ----------------------------------------------------------------------------------

def test_replay_of_the_three_incidents():
    res = replay.run(INCIDENTS)
    assert res["pass"], res
    ant, thiel, nvps = res["cases"]
    assert ant["alerts"] == 0 and ant["filings"][0]["outcome"] == "routine" and "IPO closing" in ant["filings"][0]["reason"]
    assert nvps["alerts"] == 0
    text = thiel["alert_text"]
    for fact in ("Peter Thiel (director) bought 850,100 shares", "143.81 dollars a share", "on 11/20, filed 11/24",
                 "10b5-1", "Alexander C. Karp (CEO and director) sold 253,319", "Shyam Sankar", "sold 25,253",
                 "Ryan D. Taylor", "David A. Glazer", "Jeffrey Buckley", "0001211060-26-000012-index.htm"):
        assert fact in text, fact


def test_halt_rows_from_the_real_feed_shape_never_map_to_nvidia():
    xml = ('<rss xmlns:ndaq="x"><channel><item><title>NVPS</title><ndaq:HaltDate>11/24/2026</ndaq:HaltDate>'
           '<ndaq:HaltTime>10:07:01.090</ndaq:HaltTime><ndaq:IssueSymbol>NVPS</ndaq:IssueSymbol>'
           '<ndaq:IssueName>PurePlay Nvidia Ecosystem Picks &amp; Shovels Index ETF</ndaq:IssueName>'
           '<ndaq:ReasonCode>T1</ndaq:ReasonCode></item></channel></rss>')
    row = feeds.parse_halts_nasdaq(xml)[0]
    assert watch().tickers_in(row) == []
    assert engine().ingest(row, row["published"].timestamp() + 30) == []


def test_a_filing_maps_only_to_its_filer():
    w = watch()
    other = filing("a", cik=1418121, title="8-K Apple Hospitality REIT, Inc.")
    assert w.tickers_in(other) == []
    assert w.tickers_in(filing("b", cik=320193, title="8-K Apple Inc.")) == ["AAPL"]
    assert watch(cik={}).tickers_in(other) == ["AAPL"]  # no CIK map yet: the old name match


# ---- 5. no text, no alert; the reason is stored ---------------------------------------------------------------------

def test_unreadable_filings_are_held_with_a_reason_and_listed_for_review():
    e = engine({"nohead": ("1.01", "x")})
    served = docs.pages({"nohead": ("1.01", "x")})
    served[docs.doc_url("nohead")] = "<html><body><p>A scanned page.</p></body></html>"
    calls = []

    def get(url):
        calls.append(url)
        if url not in served:
            raise FetchError("HTTP 503 from www.sec.gov")
        return served[url]

    e.reader = filing_read.FilingReader(get, e.store)
    assert e.ingest(filing("down", items=["1.03"]), T0) == []
    assert e.ingest(filing("nohead"), T0) == []
    assert e.ingest(filing("six", form="6-K"), T0) == []
    assert e.read_pending(T0 + 60) == [] and len(calls) == 3  # final: no retry
    held = {r["url"]: r["reason"] for r in review.rows(e.store, 0)}
    assert held[docs.filing_url("down")] == "fetch failed: HTTP 503 from www.sec.gov"
    assert held[docs.filing_url("nohead")] == "no Item heading found in the document"
    assert held[docs.filing_url("six")] == "the watcher does not read form 6-K"


def test_engine_without_a_reader_never_alerts_from_item_codes():
    e = engine()
    assert e.ingest(filing("k1", items=["1.01", "5.02"]), T0) == [] and e.store.counts()["alerts"] == 0
    assert [r["outcome"] for r in e.store.filings_since(0)] == ["pending"]


# ---- limits: time per request and per run, one fetch per filing ----------------------------------------------------

class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def test_run_limit_defers_to_the_next_run_and_a_filing_is_fetched_one_time():
    sec = {k: docs.NVDA_RESIGNED for k in ("a", "b")}
    served, calls, clock = docs.pages(sec), [], Clock()

    def get(url):
        calls.append(url)
        clock.t += 5.0  # a slow SEC
        return served[url]

    e = eng.Engine(Store(":memory:"), watch(), price_fn=lambda s: None)
    e.defer_reads = True
    e.ingest(filing("a", age=120), T0)
    e.ingest(filing("b"), T0)
    e.reader = filing_read.FilingReader(get, e.store, monotonic=clock)
    first = e.read_pending(T0)  # a: 10 s. b: the index at 10 s, then 0 s are left of the 15 s
    assert len(first) == 1 and len(calls) == 3
    assert e.store.filing("b")["outcome"] == "pending" and e.store.filing("b")["doc_url"] == docs.doc_url("b")
    e.reader = filing_read.FilingReader(get, e.store, monotonic=clock)
    assert e.read_pending(T0 + 60) == []  # b: same name and event inside 6 hours
    assert e.store.filing("b")["outcome"] == "event" and calls.count(docs.filing_url("b")) == 1 and len(calls) == 4
    assert e.read_pending(T0 + 120) == [] and len(calls) == 4
    late = filing("c", age=0)
    e.ingest(late, T0)
    e.read_pending(T0 + 3600)
    assert e.store.filing("c")["outcome"] == "held" and "not read within 30 minutes" in e.store.filing("c")["reason"]


def test_a_hung_request_is_cut_by_the_wall_clock_limit(monkeypatch):
    monkeypatch.setattr(filing_read, "REQUEST_LIMIT", 0.2)
    monkeypatch.setattr(filing_read, "MIN_LEFT", 0.05)
    release = threading.Event()
    reader = filing_read.FilingReader(lambda url: release.wait(5) and "", Store(":memory:"))
    got = reader.read({"key": "k", "form": "8-K", "url": docs.filing_url("k")}, "Acme")
    release.set()
    assert got.outcome == "held" and "no reply from SEC" in got.reason


def test_sec_person_names_are_put_in_reading_order():
    assert rules.person("THIEL PETER") == "Peter Thiel" and rules.person("Taylor Ryan D.") == "Ryan D. Taylor"
    assert rules.person("Smith John Jr.") == "John Smith Jr." and rules.person("PLTR Holdings LLC") == "PLTR Holdings LLC"


# ---- Form 4 -----------------------------------------------------------------------------------------------------

def test_form4_with_no_open_market_trade_is_routine():
    text = (FIX / "form4-0001211060-26-000012.txt").read_text(encoding="utf-8")
    grant = text.replace("<transactionCode>P</transactionCode>", "<transactionCode>A</transactionCode>")
    store = Store(":memory:")
    got = filing_read.FilingReader(lambda url: grant, store).read(
        {"key": "sec:0001211060-26-000012", "form": "4", "cik": 1321655, "url": docs.filing_url("x")}, "Palantir")
    assert got.outcome == "routine" and "no open-market buy or sale" in got.reason


def test_form4_item_alerts_from_the_xml_and_lists_other_insiders():
    """A Form 4 item (no feed adds one today) goes through the same read-first path as an 8-K."""
    spec = json.loads((FIX / "incidents.json").read_text(encoding="utf-8"))
    served = {url: (FIX / d["file"]).read_text(encoding="utf-8") for url, d in spec["docs"].items()}

    def get(url):
        if url not in served:
            raise FetchError("HTTP 404 from test")
        return served[url]

    e = engine()
    e.reader = filing_read.FilingReader(get, e.store)
    accn = "0001211060-26-000012"
    item = filing("sec:" + accn, form="4", cik=1321655, title="4 CIK 1321655", source="sec_4",
                  url=f"https://www.sec.gov/Archives/edgar/data/1321655/{accn.replace('-', '')}/{accn}-index.htm")
    out = e.ingest(item, datetime.fromisoformat("2026-11-24T19:44:00-06:00").timestamp())
    assert [(a["symbol"], a["event"]) for a in out] == [("PLTR", "insider_buy")]
    assert "Peter Thiel" in out[0]["text"] and "Same day, other insiders" in out[0]["text"]
