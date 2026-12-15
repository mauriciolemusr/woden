"""news-watch fix 12-03: false NVDA officer-change, 'reversed' flip-flop and 'halt' alerts (ids 25, 29, 33-38).

Owner complaint 12-03 09:16 and 12:10 (fleet/notes/geass.md). Goals:
1. an officer change needs the change verb with an officer or the board as its subject (not a word like 'reinstated');
2. a 'reversed' update only from a primary source (SEC filing, company newsroom, wire release), never a relay line;
3. a halt only from an exchange halt list;
4. one story = one alert, no flip-flop chain; text never cut mid-word; every source we hold is counted.
Offline: fixtures only.
"""

from datetime import datetime, timezone

import pytest

from woden_data.news import engine as eng, replay, tags, watchsets
from woden_data.news.store import Store

T0 = datetime(2026, 12, 3, 15, 0, tzinfo=timezone.utc).timestamp()  # 09:00 CT


def watch():
    return watchsets.WatchSet(held={"NVDA": "1 shares"}, watch={"MSTR"}, names={"NVDA": "NVIDIA", "MSTR": "Strategy"}).build()


def item(key, source, family, title, at=0, **kw):
    base = {"key": key, "source": source, "family": family, "title": title, "url": None, "text": "", "form": None,
            "items": [], "cik": None, "symbol": None, "halt": None, "published": datetime.fromtimestamp(T0 + at, timezone.utc)}
    base.update(kw)
    return base


def make():
    s = Store(":memory:")
    return s, eng.Engine(s, watch())


# ---- 1. officer change comes from the event, not a word ---------------------------------------------------------

NOT_EVENTS = [  # the real headlines behind alerts 25, 29, 33, 36, 37, 38
    "Nvidia CEO Jensen Huang is set to testify before Congress this week for the first time since his alleged affair "
    "with a suspected Chinese spy led to his resignation and stunning reinstatement.",
    "The high-profile saga of Nvidia CEO Jensen Huang's exit from and return to the company may prompt major investors",
    "Jensen Huang is publicly testifying for the first time since being reinstated as Nvidia CEO — and senators seem "
    "ready with tough questions. Follow live updates.",
    "Nvidia CEO Huang: Do not believe Trump expects anything in return for getting me reinstated. $NVDA",
    "Sen. Ricketts: Propose subpoena of Nvidia board members for information about Huang resignation. $NVDA",
    "Republicans pressed Jensen Huang during his first public Congressional appearance since his return to his role as "
    "Nvidia's CEO. It highlights the GOP's waning deference to Trump, who lobbied for Huang's reinstatement",
    "Nvidia's Huang: Last time I saw Alice Huang she had resigned from Megaspeed and was thinking about what else to do",
]
EVENTS = [
    ("Nvidia CEO Jensen Huang resigns, company says in filing", "resign"),
    ("BREAKING: NVIDIA Board reinstates Jensen Huang as CEO", "reinstate"),
    ("Huang reinstated as Nvidia CEO", "reinstate"),
    ("Apple CFO Luca Maestri to step down", "resign"),
    ("Starbucks ousts CEO Laxman Narasimhan", "resign"),
    ("Nvidia names new CFO", "appoint"),
    ("Tesla names Jane Doe chief financial officer", "appoint"),
    ("Nvidia chief financial officer departs", "resign"),
]


@pytest.mark.parametrize("title", NOT_EVENTS)
def test_coverage_that_names_a_past_change_is_not_an_officer_change(title):
    t, sub, _ = tags.tag_item(item("k", "fj", "relay", title))
    assert "officer_change" not in t and sub is None, (t, sub)


@pytest.mark.parametrize("title,sub", EVENTS)
def test_a_real_change_still_tags(title, sub):
    t, got, _ = tags.tag_item(item("k", "fj", "relay", title))
    assert "officer_change" in t and got == sub


# ---- 2. 'reversed' only from a primary source, one at most -------------------------------------------------------

def test_relay_lines_never_flip_a_story_and_one_reversal_at_most():
    s, e = make()
    assert len(e.ingest(item("a", "fj", "relay", "BREAKING: Nvidia CEO Jensen Huang resigns"), T0)) == 1
    assert e.ingest(item("b", "bsky:nytimes.com", "outlet", "Nvidia board reinstates Huang as CEO", at=60), T0 + 60) == []
    assert e.ingest(item("c", "fj", "relay", "Nvidia CEO Huang steps down again", at=120), T0 + 120) == []
    rev = e.ingest(item("d", "newsroom:NVDA", "newsroom", "NVIDIA Board reinstates Jensen Huang as CEO", symbol="NVDA",
                        at=180), T0 + 180)
    assert [u["kind"] for u in rev] == ["reversed"]
    assert e.ingest(item("e", "newsroom:NVDA", "newsroom", "NVIDIA CEO Jensen Huang resigns", symbol="NVDA", at=240),
                    T0 + 240) == []  # no flip-flop chain


# ---- 3. a halt only from an exchange halt list -------------------------------------------------------------------

def test_halted_in_a_headline_is_not_a_trading_halt():
    s, e = make()
    t = "Lutnick and deputies impeded probes into Nvidia chip smuggling; dozens of Nvidia export control probes halted last year - CBS. $NVDA"
    assert "halt" not in tags.tag_item(item("h", "fj", "relay", t))[0]
    assert e.ingest(item("h", "fj", "relay", t), T0) == []
    real = e.ingest(item("x", "halts_nasdaq", "halt", "NVDA trading halt T1 (NVIDIA Corp)", symbol="NVDA",
                         halt={"code": "T1", "resumed": False}), T0 + 60)
    assert len(real) == 1 and real[0]["event"] == "halt"


def test_plain_word_company_name_does_not_map():
    w = watch()
    assert w.tickers_in(item("m", "prn", "wire", "Fullcast Acquires Zilliant and Unveils AI-Native Revenue Platform Strategy")) == []
    assert w.tickers_in(item("m", "prn", "wire", "Strategy Inc buys more bitcoin")) == ["MSTR"]
    assert w.tickers_in(item("m", "fj", "relay", "MSTR shares drop")) == ["MSTR"]


# ---- 4. full text, source count, no repeat of a story ------------------------------------------------------------

def test_text_is_never_cut_mid_word_and_every_source_is_counted():
    long_t = ("Nvidia CEO Jensen Huang resigns after the board finds he misled directors about a personal relationship, "
              "the company said in a statement late Thursday")
    s2, e2 = make()
    e2.store.add_item(item("o0", "bsky:cbs.com", "outlet", long_t), T0 - 30, ["NVDA"], [], [], None, None)
    a = e2.ingest(item("o1", "fj", "relay", long_t), T0)
    assert len(a) == 1
    text = a[0]["text"]
    assert "…" not in text and "the company said in a statement late Thursday" in text, text
    assert "Not confirmed yet, only" not in text and "Bluesky (cbs.com)" in text, text


def test_a_story_already_alerted_is_not_alerted_again():
    s, e = make()
    t1 = "Nvidia CEO Jensen Huang resigns, company says"
    assert len(e.ingest(item("a", "fj", "relay", t1), T0)) == 1
    later = T0 + 7 * 3600  # outside the 6-hour limit, same story
    assert e.ingest(item("b", "bsky:wsj.com", "outlet", "Nvidia CEO Jensen Huang resigns, company says", at=7 * 3600), later) == []


# ---- the replay: alerts 33-38 of 12-03 -------------------------------------------------------------------------

def test_replay_of_alerts_33_to_38_sends_nothing():
    res = replay.run("false_1203")
    case = res["cases"][0]
    assert case["alerts"] == 0 and case["updates"] == [], case


def test_old_replays_still_pass():
    for name in ("nvidia", "nvps_luld"):
        assert replay.run(name)["pass"], name
