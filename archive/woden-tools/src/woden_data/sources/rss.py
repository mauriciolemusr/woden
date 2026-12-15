"""RSS 2.0 and Atom feeds: safe parsing, dates, and the news merge (dedupe).

Used by `news` (Yahoo and Nasdaq feeds) and by the Reddit sentiment block.
"""

import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

from ..errors import SourceError
from ._util import strip_html, xml_root

YAHOO = "yahoo_rss"
NASDAQ = "nasdaq_rss"
YAHOO_URL = "https://feeds.finance.yahoo.com/rss/2.0/headline"
NASDAQ_URL = "https://www.nasdaq.com/feed/rssoutbound"
TTL = 600

_FEED_ROOTS = {"rss", "feed", "RDF"}
_NON_WORD = re.compile(r"[\W_]+", re.UNICODE)


def _local(tag) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def parse_date(text: str | None) -> datetime | None:
    """RFC 822 (RSS) or ISO 8601 (Atom) to an aware UTC datetime. None when unreadable."""
    text = (text or "").strip()
    if not text:
        return None
    moment = None
    try:
        moment = parsedate_to_datetime(text)
    except (TypeError, ValueError, IndexError):
        try:
            moment = datetime.fromisoformat(text)
        except ValueError:
            return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def _children(element) -> dict:
    out: dict = {}
    for child in element:
        out.setdefault(_local(child.tag), child)
    return out


def _link(element, kids: dict) -> str | None:
    node = kids.get("link")
    if node is None:
        return None
    if node.get("href"):  # Atom
        for child in element:
            if _local(child.tag) == "link" and child.get("rel", "alternate") == "alternate" and child.get("href"):
                return child.get("href").strip()
        return node.get("href").strip()
    return (node.text or "").strip() or None


def parse_items(text: str, what: str) -> list[dict]:
    """Return the items of a feed: title, link, published (UTC datetime or None), publisher, content.

    Raise SourceError when the text is not XML, has a DOCTYPE, or is not a feed.
    """
    root = xml_root(text, what)
    if _local(root.tag) not in _FEED_ROOTS:
        raise SourceError(f"{what} is not an RSS or Atom feed (the shape changed)")
    nodes = [e for e in root.iter() if _local(e.tag) in ("item", "entry")]
    items = []
    for node in nodes:
        kids = _children(node)
        title = strip_html(kids["title"].text) if "title" in kids else ""
        stamp = next((kids[k].text for k in ("pubDate", "published", "updated", "date") if k in kids), None)
        publisher = None
        for key in ("source", "creator"):  # RSS only; an Atom author is a user name and is never read
            if key in kids and (kids[key].text or "").strip():
                publisher = strip_html(kids[key].text)
                break
        body = next((kids[k].text for k in ("description", "content", "summary") if k in kids), None)
        items.append(
            {
                "title": title,
                "link": _link(node, kids),
                "published": parse_date(stamp),
                "publisher": publisher,
                "content": strip_html(body),
            }
        )
    if items and not any(i["title"] for i in items):
        raise SourceError(f"{what} items have no title (the shape changed)")
    return [i for i in items if i["title"]]


def link_key(link: str | None) -> str | None:
    """Host (lower case) and path. No scheme, query or fragment, no trailing slash."""
    if not link:
        return None
    parts = urlsplit(link.strip())
    host = (parts.hostname or "").lower()
    if not host:
        return None
    return host + (parts.path.rstrip("/") or "/")


def title_key(title: str | None) -> str | None:
    key = _NON_WORD.sub(" ", (title or "").lower()).strip()
    return key or None


def merge(items: list[dict]) -> tuple[list[dict], int]:
    """Dedupe by normalized link and by normalized title. Keep the oldest copy.

    Each item has `source`. The result items get `sources`: every feed that had the story.
    Return (merged items oldest first, number of duplicates removed).
    """
    kept: list[dict] = []
    by_link: dict[str, dict] = {}
    by_title: dict[str, dict] = {}
    removed = 0
    for item in sorted(items, key=lambda i: i["published"]):
        lk, tk = link_key(item.get("link")), title_key(item.get("title"))
        keeper = by_link.get(lk) if lk else None
        if keeper is None and tk:
            keeper = by_title.get(tk)
        if keeper is not None:
            removed += 1
            if item["source"] not in keeper["sources"]:
                keeper["sources"].append(item["source"])
            if not keeper.get("publisher") and item.get("publisher"):
                keeper["publisher"] = item["publisher"]
        else:
            keeper = dict(item, sources=[item["source"]])
            kept.append(keeper)
        if lk:
            by_link.setdefault(lk, keeper)
        if tk:
            by_title.setdefault(tk, keeper)
    return kept, removed
