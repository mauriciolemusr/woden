"""Finviz home page market-stats bars: advancing / declining, new high / new low, above / below SMA50 and SMA200.

Counts of all US listed issues (NYSE, Nasdaq, AMEX). Counts of issues, not volume. Free page, quotes may be delayed.
One request, cached for 2 minutes. The numbers come from the four `market-stats` blocks of `https://finviz.com/`.
"""

import html
import re

from ..core import CacheInfo, Context
from ..errors import SourceError
from ._util import fetch_checked

SOURCE = "finviz_home"
URL = "https://finviz.com/"
TTL = 120

_BLOCK = re.compile(r'<div class="market-stats"[^>]*data-boxover-html="([^"]*)">(.*?)</div></div></div>', re.S)
_PAIR = re.compile(r'<div class="market-stats_labels_left"><p>[^<]*</p><p[^>]*>([^<]*)</p></div>.*?'
                   r'<div class="market-stats_labels_right"><p>[^<]*</p><p[^>]*>([^<]*)</p></div>', re.S)
_CENTER = re.compile(r'market-stats_bar_center-bar" style="width:([\d.]+)%')
_COUNT = re.compile(r"\(([\d,]+)\)")
_PCT = re.compile(r"([\d.]+)\s*%")

# title words -> (key of the left side, key of the right side)
KEYS = {
    "Advancing / Declining": ("advancing", "declining"),
    "New High / New Low": ("newHigh", "newLow"),
    "Above SMA50 / Below SMA50": ("aboveSma50", "belowSma50"),
    "Above SMA200 / Below SMA200": ("aboveSma200", "belowSma200"),
}


def _side(text: str, what: str) -> tuple[int, float]:
    count, pct = _COUNT.search(text), _PCT.search(text)
    if not count or not pct:
        raise SourceError(f"Finviz market-stats {what} has no count or percent (the shape changed)")
    return int(count.group(1).replace(",", "")), float(pct.group(1))


def parse(page: str) -> dict:
    """Return {key: count, keyPct: percent, ...}. Raise SourceError when a block is missing or odd."""
    out: dict = {}
    for title_html, body in _BLOCK.findall(page):
        title = re.sub(r"<[^>]+>", "", html.unescape(title_html)).replace("Total", "").split(" issues on")[0].strip()
        if title not in KEYS:
            continue
        pair = _PAIR.search(body)
        if not pair:
            raise SourceError(f"Finviz market-stats block {title} has no left and right label (the shape changed)")
        left, right = KEYS[title]
        out[left], out[left + "Pct"] = _side(pair.group(1), title)
        out[right], out[right + "Pct"] = _side(pair.group(2), title)
        center = _CENTER.search(body)
        if title.startswith("Advancing") and center:
            out["unchangedPct"] = float(center.group(1))
    missing = [k for pair in KEYS.values() for k in pair if k not in out]
    if missing:
        raise SourceError("Finviz home page lacks market-stats: " + ", ".join(missing) + " (the shape changed)")
    return out


def read(ctx: Context) -> tuple[dict, CacheInfo]:
    return fetch_checked(ctx, URL, None, source=SOURCE, ttl=TTL, expect="text", parse=parse)
