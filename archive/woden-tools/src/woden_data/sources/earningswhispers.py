"""Earnings Whispers week page (`/calweek/YYYYMMDD`): the "most anticipated" ranking and who reports when.

A plain GET with a browser user agent returns the page with the names in the HTML (2026-12-01).
The data API (`/api/caldata`) and the stock pages answer 403 or a cookie wall without a browser:
this module does not use them. Revenue consensus and the whisper number are therefore not read.
"""

import html
import re
from datetime import date, timedelta

from ..core import CacheInfo, Context
from ..errors import SourceError
from ._util import fetch_checked

SOURCE = "earningswhispers_calweek"
URL = "https://www.earningswhispers.com/calweek/{week}"
TTL = 6 * 3600
SESSIONS = {"1": "BMO", "2": "DURING", "3": "AMC"}  # the last digit of the cell link

_INTRO = re.compile(r'<p class="calweek-intro">(.*?)</p>', re.S)
_ITEM = re.compile(r'class="ew-tchip-sym">([A-Za-z0-9.\-]{1,10})</span>.*?class="calweek-name">(.*?)</span>', re.S)
_CELL = re.compile(r'<a class="cw-cell cw-has"\s+href="/calendar/(\d{8})/(\d)"\s+data-symbols="([^"]*)"')
_BEGIN = re.compile(r"week beginning ([A-Z][a-z]+ \d{1,2}, \d{4})")


def monday_of(day: date) -> date:
    return day - timedelta(days=day.weekday())


def parse(text: str) -> dict:
    """Return {weekBegin, ranked: [{rank, symbol, company}], cells: [{symbol, date, time, sessionRank}]}.

    Raise SourceError when the page has neither a ranking nor a cell (the shape changed or a cookie wall came).
    """
    intro = _INTRO.search(text)
    ranked = []
    if intro:
        for sym, name in _ITEM.findall(intro.group(1)):
            ranked.append({"rank": len(ranked) + 1, "symbol": sym.upper(), "company": html.unescape(re.sub(r"<[^>]+>|\s+", " ", name)).strip()})
    cells = []
    for day, session, symbols in _CELL.findall(text):
        iso = f"{day[:4]}-{day[4:6]}-{day[6:]}"
        for pos, sym in enumerate(s.strip().upper() for s in symbols.split(",") if s.strip()):
            cells.append({"symbol": sym, "date": iso, "time": SESSIONS.get(session, "unknown"), "sessionRank": pos + 1})
    if not ranked and not cells:
        raise SourceError("Earnings Whispers page has no ranking and no calendar cell (the shape changed)")
    begin = _BEGIN.search(text)
    return {"weekBegin": begin.group(1) if begin else None, "ranked": ranked, "cells": cells}


def load(ctx: Context, monday: date) -> tuple[dict, CacheInfo]:
    return fetch_checked(ctx, URL.format(week=monday.strftime("%Y%m%d")), None, source=SOURCE, ttl=TTL, expect="text", parse=parse)
