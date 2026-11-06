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
