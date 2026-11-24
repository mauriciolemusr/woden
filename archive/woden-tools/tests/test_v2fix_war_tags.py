"""v2 fix 12: news-watch sent "Market: war or attack" for an RTX / Raytheon submarine-missile CONTRACT headline.
The market shock tags matched single loose words ("missile", "tariff", "rate", "export control", "mines in").
A business headline must not fire a market tag. A real attack, strike or war headline must still fire."""

from datetime import datetime, timezone

import pytest

from woden_data.news import engine as eng, tags, watchsets
from woden_data.news.store import Store

# The real rows of 2026-11-24 (var/news_watch.sqlite, items 1669 and 414/705/1227/1243/1867).
RTX = {"key": "wire:www.prnewswire.com/news-releases/rtxs-raytheon-selected-to-advance-development-of-new-submarine-launched-missile-for-us-navy-302948503.html",
       "source": "prn", "family": "wire",
       "title": "RTX's Raytheon selected to advance development of new submarine-launched missile for U.S. Navy",
       "published": datetime(2026, 11, 24, 13, 0, tzinfo=timezone.utc)}  # 07:00 CT
REAL_WAR = [
    ("fj", "relay", "US official tells Al Hadath: We are ready to launch a large-scale military strike against Iran at any time"),
    ("bsky:cnbc.com", "outlet", "Iran says three tankers hit mines in Hormuz despite U.S. escort, as Treasury widens sanctions"),
    ("fj", "relay", "An Israeli airstrike kills senior Hamas security official in Gaza - Hamas sources"),
    ("fj", "relay", "Iran's IRGC: Another tanker hit mine in Hormuz Tuesday - Fars"),
    ("bsky:reuters.com", "outlet", "Ukraine's foreign minister said a drone attack against a Russian military vessel and cargo ship "
                                  "in Libyan waters at the weekend was a legitimate act of self-defence"),
]
MORE_REAL_WAR = [  # more shapes of a real event
    "Russia launches missile barrage on Kyiv, power out in several districts",
    "North Korea test-fires ballistic missile toward Sea of Japan",
    "China fires missiles over Taiwan as troops mass on the coast",
    "Iran fires missiles at US Navy destroyer in Gulf of Oman",
    "Israel declares war on Hezbollah after rocket attack on Haifa",
    "Russian invasion of Moldova reported by Kyiv officials",
    "Houthi missiles hit tanker in Red Sea",
]
# defense contracts, product news, tests, earnings: no market tag
BUSINESS_NOT_WAR = [
    RTX["title"],
    "Lockheed Martin awarded $2.1 billion contract for missile production line",
    "Raytheon completes successful test of new missile seeker for the Navy",
    "Northrop Grumman unveils new hypersonic missile prototype",
    "RTX raises full-year guidance on missile demand, backlog hits record",
    "Boeing machinists strike against company enters second week",
    "Army selects Anduril for new counter-drone missile program",
    "Sudi arabia asks allies for more missile interceptors - Semafor",
    "Barrick mines in Nevada expand output in third quarter",
    "Trade war with Amazon: Walmart cuts prices again",
    "New war on cancer: Pfizer reports quarterly earnings beat",
    "Raytheon tests missile at White Sands",
]


def tag(title, family="relay", source="fj"):
    return tags.tag_item({"title": title, "family": family, "source": source, "halt": None, "items": [], "text": ""})[2]


def test_rtx_contract_headline_gets_no_market_tag():
    assert tag(RTX["title"], "wire", "prn") == []  # failed before the fix: ["war"]


def test_rtx_contract_headline_sends_no_market_alert():
    store = Store(":memory:")
    e = eng.Engine(store, watchsets.WatchSet(held={}, watch=set(), names={}, cik={}).build(), replay=True)
    item = {**RTX, "url": None, "text": "", "form": None, "items": [], "cik": None, "symbol": None, "halt": None}
    now = RTX["published"].timestamp() + 169  # the real alert came 169 s after publication
    assert e.ingest(item, now) == []
    assert e.stats["alerts"] == 0


@pytest.mark.parametrize("source,family,title", REAL_WAR)
def test_real_war_headlines_still_fire(source, family, title):
    assert "war" in tag(title, family, source)


@pytest.mark.parametrize("title", MORE_REAL_WAR)
def test_more_real_war_shapes_fire(title):
    assert "war" in tag(title)


@pytest.mark.parametrize("title", BUSINESS_NOT_WAR)
def test_business_headlines_do_not_fire_war(title):
    assert "war" not in tag(title)


def test_real_war_alert_goes_through_the_engine():
    store = Store(":memory:")
    e = eng.Engine(store, watchsets.WatchSet(held={}, watch=set(), names={}, cik={}).build(), replay=True)
    t0 = datetime(2026, 11, 24, 15, 0, tzinfo=timezone.utc)
    mk = lambda key, src, fam: {"key": key, "source": src, "family": fam, "url": None, "text": "", "form": None, "items": [],
                                 "cik": None, "symbol": None, "halt": None, "published": t0,
                                 "title": "US official: ready to launch a large-scale military strike against Iran"}
    out = e.ingest(mk("a", "fj", "relay"), t0.timestamp() + 20)  # one relay: pending
    out += e.ingest(mk("b", "bsky:reuters.com", "outlet"), t0.timestamp() + 60)  # a second source: alert
    assert [(a["name"], a["event"]) for a in out] == [("MARKET", "war")]


# ---- the same weakness in the other market tags ------------------------------------------------------------------------

@pytest.mark.parametrize("title", [
    "NVIDIA Board of Directors Establishes National Security and Export Control Oversight Committee",  # real, 2026-11-24
    "Japan accelerates ICC funding as US sanctions threaten court",  # real, 2026-11-24
    "Acme says tariffs cut second-quarter earnings, lowers guidance",
    "Acme upgraded on tariff relief, price target raised",
    "Fed cuts expected in March, traders bet",
])
def test_loose_words_in_tariff_and_fed_tags_do_not_fire(title):
    assert tag(title) == []


@pytest.mark.parametrize("title,expect", [
    ("US prepares to raise tariffs on China, EU, 14 countries - WSJ.", "tariff"),
    ("U.S. adds Megaspeed to trade blacklist over export control concerns amid Nvidia controversy", "tariff"),
    ("Iran says three tankers hit mines in Hormuz despite U.S. escort, as Treasury widens sanctions", "tariff"),
    ("Treasury imposes new sanctions on Russian oil exporters", "tariff"),
    ("Commerce announces new export controls on AI chips", "tariff"),
    ("Fed announces emergency rate cut", "fed"),
    ("FOMC cuts rates by 50 basis points", "fed"),
])
def test_real_policy_headlines_still_fire(title, expect):
    assert expect in tag(title)


@pytest.mark.parametrize("title,fires", [
    ("Trump: We must separate the corporate tax from the rest", True),  # "tax" is a whole word
    ("Trump: He made a great corporate deal for a separate firm", False),  # "rate" inside "corporate" / "separate" only
    ("Trump: Huang is already thinking three chips into the future. $NVDA", False),  # bare "chips"
    ("Trump: Working on trade deal involving soybeans.", True),
    ("Trump: tariffs on China chips go up tomorrow", True),
    ("Trump: nice weather in Florida today", False),
    ("Powell: rate path depends on inflation data", True),
])
def test_president_remark_uses_whole_words(title, fires):
    assert ("president_remark" in tag(title)) is fires
