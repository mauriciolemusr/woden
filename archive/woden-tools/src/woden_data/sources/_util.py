"""Small helpers shared by the sources of earnings, fundamentals, news, sentiment and macro."""

import html
import json
import re
import xml.etree.ElementTree as ET
from datetime import date
from urllib.parse import urlencode

from ..core import CacheInfo, Context
from ..errors import ConfigError, DataError, SourceError, UsageError

_TAG = re.compile(r"<[a-zA-Z/!][^>]*>")
_SPACE = re.compile(r"\s+")
_DECLARATION = re.compile(r"<!\s*(DOCTYPE|ENTITY)", re.I)
_EMPTY_NUMBER = {"", "N/A", "NA", "--", "-", "NULL", "NONE"}

STALE_DAYS_DEFAULT = 5


def strip_html(text: str | None) -> str:
    """Remove tags, decode entities once, collapse white space."""
    return _SPACE.sub(" ", html.unescape(_TAG.sub(" ", text or ""))).strip()


def xml_root(text: str, what: str) -> ET.Element:
    """Parse untrusted XML. A DOCTYPE or an ENTITY declaration is refused before parsing."""
    if _DECLARATION.search(text):
        raise SourceError(f"{what} has a DOCTYPE or entity declaration; refused")
    try:
        return ET.fromstring(text)
    except ET.ParseError:
        raise SourceError(f"{what} is not valid XML") from None


def parse_number(text) -> float | int | None:
    """Parse `$1,234.50`, `(0.45)` (negative), `-$3`. `N/A`, `--` and empty give None.

    Raise ValueError for text that is not a number.
    """
    if text is None or isinstance(text, bool):
        return None
    if isinstance(text, (int, float)):
        return text
    s = str(text).strip()
    if s.upper() in _EMPTY_NUMBER:
        return None
    negative = False
    if s.startswith("(") and s.endswith(")"):
        negative, s = True, s[1:-1].strip()
    if s.startswith("-"):
        negative, s = True, s[1:].strip()
    s = s.replace("$", "").replace(",", "").replace(" ", "")
    value = float(s)  # ValueError for text that is not a number
    if value.is_integer() and "." not in s and "e" not in s.lower():
        value = int(value)
    return -value if negative else value


def attempt(call, *args, **kwargs):
    """Run one sub-source. Return (result, None) or (None, error).

    Config and usage errors go up: they are not a failure of one sub-source.
    """
    try:
        return call(*args, **kwargs), None
    except (ConfigError, UsageError):
        raise
    except DataError as error:
        return None, error


def raise_if_all_failed(successes: int, errors: list[DataError]) -> None:
    """When nothing worked and something failed, the whole command fails with the first error."""
    if successes == 0 and errors:
        raise errors[0]


def age_days(day: str, today: date) -> int:
    return (today - date.fromisoformat(day[:10])).days


def stale_warning(label: str, day: str | None, today: date, limit: int = STALE_DAYS_DEFAULT) -> str | None:
    if not day:
        return None
    age = age_days(day, today)
    if age > limit:
        return f"stale data: {label} is dated {day[:10]} ({age} days old)"
    return None


def fetch_checked(ctx: Context, url: str, params: dict | None, *, source: str, ttl: float, parse, expect: str = "json"):
    """GET with the response cache, like `ctx.fetch`, but a reply is cached only after `parse` accepts it.

    `parse(body)` returns the parsed value or raises SourceError. A cached body that no longer
    parses is ignored. Return (parsed value, CacheInfo).
    """
    query = "?" + urlencode(sorted((params or {}).items())) if params else ""
    key = f"{source}:{expect}:{url}{query}"
    if not ctx.no_cache:
        hit = ctx.cache.get_response(key, ttl, ctx.now())
        if hit is not None:
            try:
                return parse(json.loads(hit[0]) if expect == "json" else hit[0]), CacheInfo(True, hit[1])
            except SourceError:
                pass
    body = ctx.http.get(url, params, expect=expect)
    parsed = parse(body)  # a reply that does not parse is never stored
    fetched = ctx.now()
    ctx.cache.put_response(key, source, json.dumps(body) if expect == "json" else body, fetched)
    return parsed, CacheInfo(False, fetched)
