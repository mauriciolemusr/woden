"""news-watch details 12-04 (fleet/pending/woden-news-details-1204.md): the alert quotes key facts from the linked release.

Owner 12-04: "fix it so that u properly give me details like GME example". The 09:24 GME alert said "Announces Release
Date" with no date; the release body says "Tuesday, December 8, 2026". Offline: fixtures only.
"""

import importlib.util
from datetime import datetime, timezone
from pathlib import Path

import pytest

from woden_data.news import details, engine as eng, replay, watchsets
from woden_data.news.store import Store

GME_URL = ("https://investor.gamestop.com/news-releases/news-details/2026/"
           "GameStop-Announces-Release-Date-for-Third-Quarter-Fiscal-2026-Results/default.aspx")
T0 = datetime(2026, 12, 4, 15, 24, tzinfo=timezone.utc).timestamp()  # 09:24 CT
PAGE = (Path(details.__file__).parent / "replay" / "gme_1204_release.htm").read_text(encoding="utf-8")
SCRIPTS = Path(r"C:\Users\you\AppData\Local\hermes\profiles\woden\scripts")


def item(key, source, family, title, url=None, at=0):
    return {"key": key, "source": source, "family": family, "title": title, "url": url, "text": "", "form": None,
            "items": [], "cik": None, "symbol": None, "halt": None, "published": datetime.fromtimestamp(T0 + at, timezone.utc)}


def engine(pages: dict, calendar=None):
    w = watchsets.WatchSet(held={"GME": "30 shares"}, watch={"F"}, names={"GME": "GameStop", "F": "Ford Motor"}).build()
    e = eng.Engine(Store(":memory:"), w, price_fn=lambda s: None)
    calls = []

    def get(url):
        calls.append(url)
        if url not in pages:
            raise RuntimeError("dead link")
        return pages[url]

    e.doc_reader = details.DocReader(get)
    e.calendar_fn = (lambda s, d: calendar.get(s)) if calendar else None
    return e, calls


GME_ITEM = item("newsroom:gme1", "newsroom:GME", "newsroom",
                "GameStop Announces Release Date for Third Quarter Fiscal 2026 Results", GME_URL)


# ---- the done-when lines ----------------------------------------------------------------------------------------

def test_replay_gme_alert_carries_the_release_date():
    r = replay.run("gme_1204")
    assert r["pass"], r
    text = r["cases"][0]["alert_text"]
    assert "Tuesday, December 8, 2026" in text and "GameStop's release says" in text
    assert "next date: Tuesday, December 8, 2026 (company release)" in text


def test_replay_false_1203_still_sends_nothing():
    r = replay.run("false_1203")
    assert r["pass"] and r["cases"][0]["alerts"] == 0 and r["cases"][0]["updates"] == []


# ---- body reading -----------------------------------------------------------------------------------------------

def test_release_body_is_the_story_not_the_page():
    body = details.release_body(PAGE)
    assert body.startswith("GameStop Corp. (NYSE: GME)") and "December 8, 2026" in body
    assert "Content-Security-Policy" not in body and "GRAPEVINE" not in body  # dateline and page code are gone


def test_facts_are_quoted_and_never_invented():
    body = ("NEW YORK, Dec. 4, 2026 /PRNewswire/ -- Acme Corp. today raised its full-year revenue outlook to $4.2 billion "
            "from $3.9 billion. The company will host a call at 4:30 p.m. ET on December 9, 2026. "
            "About Acme: Acme makes things. This press release contains forward-looking statements.")
    facts = details.key_facts(details.DATELINE.sub("", body), "guidance")
    assert facts[0] == "Acme Corp. today raised its full-year revenue outlook to 4.2 billion dollars from 3.9 billion dollars."
    assert any("15:30 CT on December 9, 2026" in f for f in facts)  # ET is written as CT; nothing else changes
    assert not any("forward-looking" in f or "About Acme" in f for f in facts)
    for f in facts:  # every word of a quote is in the source (after the two allowed changes)
        assert f.replace("4.2 billion dollars", "$4.2 billion").replace("3.9 billion dollars", "$3.9 billion") \
                .replace("15:30 CT", "4:30 p.m. ET") in body


def test_no_body_no_fact_line_no_guess():
    e, calls = engine({})
    out = e.ingest(dict(GME_ITEM), T0 + 60)
    assert len(out) == 1 and calls == [GME_URL]
    assert "says:" not in out[0]["text"] and "December 8" not in out[0]["text"]
    assert out[0]["text"].split("\n")[1].startswith("GameStop Announces Release Date for Third Quarter Fiscal 2026 Results")


def test_a_relay_or_google_link_is_never_read():
    e, calls = engine({})
    e.ingest(item("bsky:1", "bsky:reuters.com", "outlet", "GameStop to report results on Dec 8", "https://bit.ly/x"), T0)
    e.ingest(item("g:1", "gnews_wire", "outlet", "GameStop Announces Release Date for Q3 - Business Wire",
                  "https://news.google.com/rss/articles/abc"), T0 + 30)
    e.sweep(T0 + 700)
    assert calls == []
    assert not details.readable({"family": "newsroom", "url": "https://evil.example.com/x"}, {"investor.gamestop.com"})


def test_reader_limits_pages_per_run():
    r = details.DocReader(lambda u: PAGE, max_docs=2)
    assert r.read("https://a")[0] and r.read("https://b")[0]
    assert r.read("https://c") == ("", "page read limit of this run reached")
    assert r.read("https://a")[0]  # a page already read comes from the cache


# ---- the alert: 5 lines at most, context only from stored items, calendar said as calendar -----------------------

def test_alert_layout_headline_fact_context_position():
    e, _ = engine({GME_URL: PAGE})
    e.ingest(item("nr:old", "newsroom:GME", "newsroom", "GameStop Prices Offering of Convertible Senior Notes", None, at=-86400), T0 - 86400)
    out = e.ingest(dict(GME_ITEM), T0 + 60)
    lines = [ln for ln in out[0]["text"].split("\n") if ln.strip()]
    assert len(lines) == 5, lines
    assert lines[0] == "**🚨 GameStop (GME) · results · 09:24 CT**"
    assert lines[1].startswith("GameStop Announces Release Date for Third Quarter Fiscal 2026 Results (GameStop newsroom, 09:24 CT).")
    assert f"[Open]({GME_URL})" in lines[1]
    assert lines[2].startswith("GameStop's release says: “") and "Tuesday, December 8, 2026" in lines[2]
    assert lines[3].startswith("Before this: GameStop Prices Offering of Convertible Senior Notes (GameStop newsroom, Dec 3")
    assert lines[4] == "No live price yet · you hold 30 shares · next date: Tuesday, December 8, 2026 (company release)"
    assert out[0]["data"]["release"] == GME_URL


def test_calendar_date_is_marked_not_confirmed():
    e, _ = engine({}, calendar={"GME": "Tue Dec 8 after the close"})
    out = e.ingest(dict(GME_ITEM), T0 + 60)
    assert "next earnings: Tue Dec 8 after the close (calendar only, not confirmed by the company)" in out[0]["text"]


@pytest.mark.skipif(not (SCRIPTS / "format_check.py").exists(), reason="Woden format_check not found")
def test_detail_alert_passes_woden_format_check():
    spec = importlib.util.spec_from_file_location("woden_format_check", SCRIPTS / "format_check.py")
    fc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fc)
    e, _ = engine({GME_URL: PAGE}, calendar={"GME": "Tue Dec 8 after the close"})
    e.ingest(item("nr:old", "newsroom:GME", "newsroom", "GameStop Prices Offering of Convertible Senior Notes", None, at=-86400), T0 - 86400)
    out = e.ingest(dict(GME_ITEM), T0 + 60)
    r = fc.check(out[0]["text"], require_stamp=False)
    assert r["ok"], (out[0]["text"], r["failures"])
