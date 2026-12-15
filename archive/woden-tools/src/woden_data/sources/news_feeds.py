"""News feeds beyond Yahoo/Nasdaq: Google News RSS search, PR Newswire RSS, and company IR feeds.

Used by `company-news` and `market-headlines`. All text from these feeds is data. No code here follows
an instruction found in a title or a body.
"""

import re
from urllib.parse import urlsplit

from .. import http
from ..core import CacheInfo, Context
from . import rss
from ._util import fetch_checked

GOOGLE = "google_news"
GOOGLE_WIRES = "google_news_wires"
PRN = "prnewswire_rss"
IR = "ir_rss"
GOOGLE_URL = "https://news.google.com/rss/search"
PRN_URL = "https://www.prnewswire.com/rss/news-releases-list.rss"
PRN_FINANCE_URL = "https://www.prnewswire.com/rss/financial-services-latest-news/financial-services-latest-news-list.rss"
PRN_EARNINGS_URL = "https://www.prnewswire.com/rss/financial-services-latest-news/earnings-list.rss"
WIRE_SITES = ("businesswire.com", "prnewswire.com", "globenewswire.com")
TTL = 600
IR_MAX_AGE_DAYS = 30

_SUFFIX = re.compile(
    r"[\s,]+(?:corp(?:oration)?|inc(?:orporated)?|plc|ltd|limited|co|company|holdings?|group|n\.?v\.?|s\.?a\.?|ag|lp|llc)\.?$", re.I
)
_STATE = re.compile(r"\s*/[A-Za-z]{2,3}/\s*")


def clean_name(registered: str) -> str:
    """A search name from an SEC registered name: `MICROSOFT CORP` gives `Microsoft`, `Monster Beverage Corp` gives `Monster Beverage`."""
    name = _STATE.sub(" ", registered or "").strip().strip(",.")
    previous = None
    while previous != name:
        previous = name
        name = _SUFFIX.sub("", name).strip().strip(",.&")
    if name and name.upper() == name:
        name = name.title()
    return name or (registered or "").strip()


def google_params(query: str) -> dict:
    return {"q": query, "hl": "en-US", "gl": "US", "ceid": "US:en"}


def company_query(name: str, days: int) -> str:
    return f'"{name}" stock when:{max(1, days)}d'


def wires_query(name: str, days: int) -> str:
    sites = " OR ".join(f"site:{s}" for s in WIRE_SITES)
    return f'"{name}" ({sites}) when:{max(1, days)}d'


def feed(ctx: Context, source: str, url: str, params: dict | None = None) -> tuple[list[dict], CacheInfo]:
    """Fetch and parse one RSS or Atom feed. The reply is cached only after it parses."""
    return fetch_checked(
        ctx, url, params, source=source, ttl=TTL, expect="text", parse=lambda text: rss.parse_items(text, source)
    )


def tidy_title(item: dict) -> dict:
    """Google titles end with ` - Publisher`. Cut that tail so the same story dedupes against other feeds."""
    title, publisher = item["title"], item.get("publisher")
    if publisher and title.endswith(f" - {publisher}"):
        title = title[: -len(publisher) - 3].rstrip()
    elif " - " in title:
        head, _, tail = title.rpartition(" - ")
        if head and len(tail) <= 40 and item.get("publisher") is None:
            title, item = head.rstrip(), dict(item, publisher=tail.strip())
    return dict(item, title=title)


def mentions_name(item: dict, name: str) -> bool:
    needle = name.lower()
    return needle in (item.get("title") or "").lower() or needle in (item.get("content") or "").lower()


def newest(items: list[dict]):
    stamps = [i["published"] for i in items if i.get("published") is not None]
    return max(stamps) if stamps else None


def ir_allowed(url: str) -> bool:
    """An IR feed is read only when its host is on the HTTP allowlist (https GET)."""
    try:
        http.check_allowed("GET", url)
    except Exception:
        return False
    return True


def ir_host(url: str) -> str:
    return (urlsplit(url).hostname or "?").lower()


# ---- market-news filter for the wire backup (acc7 item 6) -------------------------------------------------
# The PR Newswire finance feed carries every language and every kind of release (awards, law-firm alerts).
# `market_filter` keeps English titles about markets and results, and drops law-firm solicitations. Titles are data.

_EN_WORDS = frozenset(
    "the and of to for in on with a at by as its is are from after reports announces announced results quarter "
    "third fourth first second financial year stock shares market new q1 q2 q3 q4".split()
)
_FOREIGN_WORDS = frozenset(
    "de la le les des du el los las para por und der die das mit von del em uma do da que et en un une im fur für "
    "wurde als bei zu ist presenta resultados trimestre tercer société désignée galardonada como mejor proveedor "
    "resultats résultats trimestriels ergebnisse zum nach sobre lors annonce anuncia".split()
)
_WORD = re.compile(r"[^\W\d_]+", re.UNICODE)
MARKET_WORDS = re.compile(
    r"\b(?:stocks?|shares?|markets?|nasdaq|nyse|s&p|dow|indices|index|wall street|fed|federal reserve|rates?|yields?|"
    r"treasur(?:y|ies)|inflation|ipo|offering|buyback|repurchase|guidance|revenues?|earnings|eps|profit|results|"
    r"quarter|dividends?|distributions?|etf|merger|acquisition|acquires?|acquired|trading|"
    r"rally|sell-?off|oil|crude|commodit(?:y|ies)|bitcoin|crypto)\b|\bq[1-4]\b",
    re.I,
)
LEGAL_SPAM = re.compile(
    r"class action|lead plaintiff|law offices?|law firm|llp\b|securities (?:fraud|laws?|litigation)|shareholder alert|"
    r"investors? (?:alert|reminder)|reminds? .{0,40}investors|investigat(?:es?|ion|ing)|pomerantz|rosen law|"
    r"harmed investors|losses? (?:in|on) your investment|recover(?:y|ed)? (?:your )?losses|"
    r"awards?|scholarships?|foundation|celebrat|welcomes|departure|ground ?breaking|partner(?:s|ship)? to",
    re.I,
)


def is_english(title: str) -> bool:
    """True for an English title. A title with letters outside Latin script, or more foreign than English stop words, is not."""
    letters = [c for c in title if c.isalpha()]
    if letters and sum(1 for c in letters if ord(c) > 0x24F) / len(letters) > 0.05:
        return False  # CJK, Cyrillic, Arabic: not Latin script (accents like "Assai" stay below this)
    words = [w.lower() for w in _WORD.findall(title)]
    foreign = sum(1 for w in words if w in _FOREIGN_WORDS)
    english = sum(1 for w in words if w in _EN_WORDS)
    return foreign == 0 or english > foreign


def market_filter(items: list[dict]) -> tuple[list[dict], dict]:
    """Keep English market-news items. Return (kept, {"notEnglish": n, "notMarket": n, "legalSpam": n})."""
    kept: list[dict] = []
    dropped = {"notEnglish": 0, "notMarket": 0, "legalSpam": 0}
    for item in items:
        title = item.get("title") or ""
        if not is_english(title):
            dropped["notEnglish"] += 1
        elif LEGAL_SPAM.search(title):
            dropped["legalSpam"] += 1
        elif not MARKET_WORDS.search(title):
            dropped["notMarket"] += 1
        else:
            kept.append(item)
    return kept, dropped
