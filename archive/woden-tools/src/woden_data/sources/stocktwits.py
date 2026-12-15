"""StockTwits: bullish and bearish tags of the last 30 messages. No message text leaves this module."""

from datetime import datetime, timezone

from .. import output
from ..core import Context
from ..errors import SourceError
from ._util import fetch_checked

SOURCE = "stocktwits"
URL = "https://api.stocktwits.com/api/2/streams/symbol/{symbol}.json"
TTL = 5 * 60
MESSAGES = 30


def _time(text) -> datetime:
    try:
        moment = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        raise SourceError("StockTwits message has an unreadable time (the shape changed)") from None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def _tag(message: dict) -> str | None:
    entities = message.get("entities")
    sentiment = entities.get("sentiment") if isinstance(entities, dict) else None
    basic = sentiment.get("basic") if isinstance(sentiment, dict) else None
    return basic.lower() if isinstance(basic, str) and basic.lower() in ("bullish", "bearish") else None


def _check(data) -> list[dict]:
    messages = data.get("messages") if isinstance(data, dict) else None
    if not isinstance(messages, list):
        raise SourceError("StockTwits reply has no messages list (the shape changed)")
    messages = messages[:MESSAGES]
    for message in messages:
        if not isinstance(message, dict) or "created_at" not in message:
            raise SourceError("StockTwits message has no time (the shape changed)")
        _time(message["created_at"])
    return messages


def read(ctx: Context, symbol: str, ttl: float = TTL) -> tuple[dict, list[str]]:
    messages, info = fetch_checked(ctx, URL.format(symbol=symbol), None, source=SOURCE, ttl=ttl, parse=_check)
    times = sorted(_time(m["created_at"]) for m in messages)
    tags = [_tag(m) for m in messages]
    warnings: list[str] = []
    per_hour = None
    if len(times) >= 2 and times[-1] > times[0]:
        hours = (times[-1] - times[0]).total_seconds() / 3600
        per_hour = round(len(times) / hours, 2)
    else:
        warnings.append("stocktwits: fewer than 2 messages or no time span; messagesPerHour is null")
    block = {
        "source": SOURCE,
        "asOf": output.iso_ny(times[-1]) if times else output.iso_ny(info.fetched_at),
        "messages": len(messages),
        "bullish": tags.count("bullish"),
        "bearish": tags.count("bearish"),
        "untagged": tags.count(None),
        "oldestMessageAt": output.iso_ny(times[0]) if times else None,
        "newestMessageAt": output.iso_ny(times[-1]) if times else None,
        "messagesPerHour": per_hour,
        "cache": info.to_dict(),
    }
    return block, warnings
