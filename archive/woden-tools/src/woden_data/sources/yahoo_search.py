"""Yahoo v1 search news: `query2.finance.yahoo.com/v1/finance/search`. JSON, no crumb.

Used by `news-scan`. The reply holds a `news` list whose items name `relatedTickers`.
The search is fuzzy: an item can be about another company, so each item keeps its related tickers.
"""

from datetime import datetime, timezone

from ..errors import SourceError

SOURCE = "yahoo_search"
URL = "https://query2.finance.yahoo.com/v1/finance/search"
TTL = 300
MAX_NEWS = 50


def params(symbol: str, count: int) -> dict:
    return {"q": symbol, "newsCount": str(count), "quotesCount": "0", "enableFuzzyQuery": "false"}


def check(data) -> dict:
    if not isinstance(data, dict) or not isinstance(data.get("news"), list):
        raise SourceError("Yahoo search reply has no news list (the shape changed)")
    return data


def items(data: dict) -> list[dict]:
    """News items: title, link, publisher, published (aware UTC datetime or None), relatedTickers."""
    out = []
    for raw in data["news"]:
        if not isinstance(raw, dict) or not raw.get("title"):
            continue
        stamp = raw.get("providerPublishTime")
        moment = None
        if isinstance(stamp, (int, float)) and stamp > 0:
            moment = datetime.fromtimestamp(stamp, tz=timezone.utc)
        related = raw.get("relatedTickers")
        out.append(
            {
                "title": str(raw["title"]).strip(),
                "link": raw.get("link"),
                "publisher": raw.get("publisher"),
                "published": moment,
                "relatedTickers": [str(t).upper() for t in related] if isinstance(related, list) else [],
            }
        )
    return out
