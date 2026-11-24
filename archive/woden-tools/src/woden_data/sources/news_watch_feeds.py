"""Feeds of the news watcher (lane v2-L4): the source table and one parser per feed shape.

Each parser takes the reply text and returns a list of items:
    {key, source, family, title, url, published (aware UTC datetime or None), text, form, items, cik, symbol, halt}
`family` says how far the watcher trusts one item alone:
    filing, newsroom, gov, halt, wire = primary (confirms itself)
    relay (FinancialJuice, Telegram), outlet (Bluesky, Google News) = needs a second source or a price move.
Sources and poll times: v2 design 6.2, v1 3.3, benchmark `deep-b-sources.md`. No X, no Truth Social, $0.
"""

from __future__ import annotations

import html
import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from ..errors import SourceError
from . import rss
from ._util import strip_html, xml_root

NY = ZoneInfo("America/New_York")
PRIMARY = {"filing", "newsroom", "gov", "halt", "wire"}

SEC_URL = "https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&type={form}&owner=include&count=100&output=atom"
FJ_URL = "https://www.financialjuice.com/feed.ashx?xy=rss"
FJ_TG_URL = "https://t.me/s/financialjuice"
NASDAQ_HALTS_URL = "https://www.nasdaqtrader.com/rss.aspx?feed=tradehalts"
NYSE_HALTS_URL = "https://www.nyse.com/api/trade-halts/current"
WH_URLS = (
    "https://www.whitehouse.gov/news/feed/",
    "https://www.whitehouse.gov/presidential-actions/feed/",
    "https://www.whitehouse.gov/briefings-statements/feed/",
)
PRN_URL = "https://www.prnewswire.com/rss/news-releases-list.rss"
FED_URL = "https://www.federalreserve.gov/feeds/press_all.xml"
GNEWS_WIRE_URL = (
    "https://news.google.com/rss/search?q=site:globenewswire.com+OR+site:businesswire.com+OR+site:accessnewswire.com"
    "+when:1h&hl=en-US&gl=US&ceid=US:en"
)
BSKY_URL = "https://public.api.bsky.app/xrpc/app.bsky.feed.getAuthorFeed?actor={actor}&limit=15&filter=posts_no_replies"
BSKY_ACCOUNTS = ("reuters.com", "wsj.com", "financialtimes.com", "cnbc.com", "marketwatch.com", "apnews.com", "bloomberg.com", "nytimes.com")

# Company newsroom feeds (checked live 2026-11-23). Only held and watchlist names are read.
NEWSROOMS = {
    "NVDA": "https://nvidianews.nvidia.com/rss.xml",
    "AAPL": "https://www.apple.com/newsroom/rss-feed.rss",
    "MSFT": "https://news.microsoft.com/source/feed/",
    "META": "https://about.fb.com/news/feed/",
    "GOOG": "https://blog.google/rss/",
    "GME": "https://investor.gamestop.com/rss/pressrelease.aspx",
    "AMD": "https://ir.amd.com/news-events/press-releases/rss",
    "INTC": "https://www.intc.com/news-events/press-releases/rss",
    "NFLX": "https://ir.netflix.net/rss/pressrelease.aspx",
}


@dataclass(frozen=True)
class SourceDef:
    id: str
    family: str
    url: str
    parser: str  # key of PARSERS
    day: int  # poll gap in seconds, 06:00 to 19:00 CT
    night: int  # poll gap in seconds, other hours
    symbol: str | None = None  # newsroom: the name the feed belongs to
    form: str | None = None


def source_table(watch_symbols: set[str] | frozenset[str] = frozenset()) -> list[SourceDef]:
    """Every source with its poll gaps. Design 6.2: 60 s feeds always; the rest 2 to 5 minutes (5 minutes at night)."""
    table = [
        SourceDef("sec_8k", "filing", SEC_URL.format(form="8-K"), "sec_atom", 60, 300, form="8-K"),
        SourceDef("sec_6k", "filing", SEC_URL.format(form="6-K"), "sec_atom", 60, 300, form="6-K"),
        SourceDef("fj", "relay", FJ_URL, "fj_rss", 60, 60),
        SourceDef("halts_nasdaq", "halt", NASDAQ_HALTS_URL, "halts_nasdaq", 60, 300),
        SourceDef("halts_nyse", "halt", NYSE_HALTS_URL, "halts_nyse", 60, 300),
    ]
    for n, url in enumerate(WH_URLS):
        table.append(SourceDef(f"wh{n}", "gov", url, "rss", 60, 60))
    table.append(SourceDef("fed", "gov", FED_URL, "rss_nodate", 120, 300))
    table.append(SourceDef("prn", "wire", PRN_URL, "rss", 120, 300))
    table.append(SourceDef("gnews_wire", "outlet", GNEWS_WIRE_URL, "rss", 300, 300))
    for actor in BSKY_ACCOUNTS:
        table.append(SourceDef(f"bsky:{actor}", "outlet", BSKY_URL.format(actor=actor), "bsky", 300, 300))
    for sym, url in sorted(NEWSROOMS.items()):
        if not watch_symbols or sym in watch_symbols:
            table.append(SourceDef(f"newsroom:{sym}", "newsroom", url, "rss", 120, 300, symbol=sym))
    return table


def _item(source: str, family: str, key: str, title: str, url: str | None, published, **extra) -> dict:
    row = {
        "key": key, "source": source, "family": family, "title": title, "url": url, "published": published,
        "text": "", "form": None, "items": [], "cik": None, "symbol": None, "halt": None,
    }
    row.update(extra)
    return row


# ---- SEC 8-K / 6-K atom ---------------------------------------------------------------------------------------

_SEC_TITLE = re.compile(r"^(?P<form>\S+)\s+-\s+(?P<company>.+?)\s+\((?P<cik>\d{4,10})\)\s+\((?P<role>[^)]*)\)\s*$")
_SEC_ITEM = re.compile(r"Item\s+(\d\.\d{2})", re.I)
_SEC_ACCN = re.compile(r"AccNo:\s*(\d{10}-\d{2}-\d{6})")


def parse_sec_atom(text: str, source: str = "sec_8k", family: str = "filing", **_) -> list[dict]:
    root = xml_root(text, "SEC current filings")
    if not root.tag.endswith("feed"):
        raise SourceError("SEC current filings is not an atom feed (the shape changed)")
    out, seen = [], set()
    for entry in root:
        if not entry.tag.endswith("entry"):
            continue
        kids = {c.tag.rsplit("}", 1)[-1]: c for c in entry}
        m = _SEC_TITLE.match(strip_html(kids["title"].text) if "title" in kids else "")
        if not m:
            continue
        summary = (kids["summary"].text or "") if "summary" in kids else ""
        plain = strip_html(summary)
        accn = _SEC_ACCN.search(plain)
        if not accn or accn.group(1) in seen:
            continue
        seen.add(accn.group(1))
        stamp = rss.parse_date((kids["updated"].text if "updated" in kids else None))
        link = kids.get("link")
        codes = sorted(set(_SEC_ITEM.findall(html.unescape(summary))))
        out.append(_item(
            source, family, f"sec:{accn.group(1)}", f"{m['form']} {m['company'].strip()}",
            link.get("href") if link is not None else None, stamp,
            form=m["form"], items=codes, cik=int(m["cik"]), text=plain, company=m["company"].strip(),
        ))
    return out


# ---- FinancialJuice -------------------------------------------------------------------------------------------

_FJ_PREFIX = re.compile(r"^\s*FinancialJuice:\s*", re.I)


def parse_fj_rss(text: str, source: str = "fj", family: str = "relay", **_) -> list[dict]:
    out = []
    for i in rss.parse_items(text, "FinancialJuice"):
        title = _FJ_PREFIX.sub("", i["title"]).strip()
        link = i["link"].split("?")[0] if i["link"] else None
        out.append(_item(source, family, f"fj:{link or rss.title_key(title)}", title, link, i["published"]))
    return out


_TG_MSG = re.compile(
    r'data-post="(?P<post>[^"]+)".*?<div class="tgme_widget_message_text[^"]*"[^>]*>(?P<body>.*?)</div>'
    r'.*?<time[^>]*datetime="(?P<when>[^"]+)"', re.S,
)


def parse_fj_telegram(text: str, source: str = "fj", family: str = "relay", **_) -> list[dict]:
    """Backup for the RSS feed: the public Telegram web page (last 20 messages)."""
    out = []
    for m in _TG_MSG.finditer(text):
        title = _FJ_PREFIX.sub("", strip_html(m["body"])).strip()
        if title:
            out.append(_item(source, family, f"tg:{m['post']}", title, f"https://t.me/{m['post']}", rss.parse_date(m["when"])))
    if not out and "tgme_widget" not in text:
        raise SourceError("Telegram page has a different shape")
    return out


# ---- halts ----------------------------------------------------------------------------------------------------

def _ny_time(day: str, clock: str, fmt: str) -> datetime | None:
    try:
        return datetime.strptime(f"{day.strip()} {clock.strip()}", fmt).replace(tzinfo=NY).astimezone(timezone.utc)
    except ValueError:
        return None


def parse_halts_nasdaq(text: str, source: str = "halts_nasdaq", family: str = "halt", **_) -> list[dict]:
    root = xml_root(text, "Nasdaq halts")
    out = []
    for node in root.iter("item"):
        f = {c.tag.rsplit("}", 1)[-1]: (c.text or "").strip() for c in node}
        sym = f.get("IssueSymbol")
        if not sym or not f.get("HaltDate"):
            continue
        when = _ny_time(f["HaltDate"], (f.get("HaltTime") or "00:00:00.000")[:8], "%m/%d/%Y %H:%M:%S")
        code = f.get("ReasonCode") or None
        resumed = bool(f.get("ResumptionTradeTime") or f.get("ResumptionQuoteTime"))
        out.append(_item(
            source, family, f"halt:{sym}:{f['HaltDate']}:{f.get('HaltTime', '')}",
            f"{sym} trading halt {code or ''} ({f.get('IssueName', '')})".replace("  ", " "),
            None, when, symbol=sym, halt={"code": code, "market": f.get("Market"), "resumed": resumed},
        ))
    return out


def parse_halts_nyse(text: str, source: str = "halts_nyse", family: str = "halt", **_) -> list[dict]:
    try:
        data = json.loads(text)
        rows = data["results"]["tradeHalts"]
    except (ValueError, KeyError, TypeError):
        raise SourceError("NYSE halts has a different shape") from None
    out = []
    for r in rows:
        sym = r.get("symbol")
        if not sym or not r.get("formatedHaltDate"):
            continue
        when = _ny_time(r["formatedHaltDate"], r.get("formatedHaltTime") or "00:00:00", "%Y-%m-%d %H:%M:%S")
        resumed = bool(r.get("formatedResumptionTime"))
        out.append(_item(
            source, family, f"halt:{sym}:{r['formatedHaltDate']}:{r.get('formatedHaltTime', '')}",
            f"{sym} trading halt {r.get('reason') or ''} ({r.get('issuerName', '')})".replace("  ", " "),
            None, when, symbol=sym, halt={"code": r.get("reason"), "market": r.get("sourceExchange"), "resumed": resumed},
        ))
    return out


# ---- generic RSS (White House, wires, newsrooms, Fed, Google News) --------------------------------------------

def parse_rss(text: str, source: str, family: str, symbol: str | None = None, **_) -> list[dict]:
    out = []
    for i in rss.parse_items(text, source):
        lk = rss.link_key(i["link"])
        key = f"{family}:{lk or rss.title_key(i['title'])}"
        out.append(_item(source, family, key, i["title"], i["link"], i["published"], text=i.get("content") or "", symbol=symbol,
                         publisher=i.get("publisher")))
    return out


def parse_rss_nodate(text: str, source: str, family: str, **kw) -> list[dict]:
    """The Fed press feed has no date tags: `published` stays None and the engine stamps the first-seen time."""
    return parse_rss(text, source, family, **kw)


# ---- Bluesky --------------------------------------------------------------------------------------------------

def parse_bsky(text: str, source: str, family: str = "outlet", **_) -> list[dict]:
    try:
        feed = json.loads(text)["feed"]
    except (ValueError, KeyError, TypeError):
        raise SourceError("Bluesky feed has a different shape") from None
    out = []
    for entry in feed:
        if entry.get("reason"):  # a repost
            continue
        post = entry.get("post") or {}
        rec = post.get("record") or {}
        body = (rec.get("text") or "").strip()
        if not body or not post.get("uri"):
            continue
        ext = (post.get("embed") or {}).get("external") or {}
        out.append(_item(source, family, f"bsky:{post['uri']}", body.split("\n")[0][:300], ext.get("uri"),
                         rss.parse_date(rec.get("createdAt")), text=body))
    return out


PARSERS = {
    "sec_atom": parse_sec_atom,
    "fj_rss": parse_fj_rss,
    "halts_nasdaq": parse_halts_nasdaq,
    "halts_nyse": parse_halts_nyse,
    "rss": parse_rss,
    "rss_nodate": parse_rss_nodate,
    "bsky": parse_bsky,
}


def parse(defn: SourceDef, text: str) -> list[dict]:
    return PARSERS[defn.parser](text, source=defn.id, family=defn.family, symbol=defn.symbol)
