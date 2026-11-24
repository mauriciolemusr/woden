"""Materiality tags. Regex first; no model. Design 6.2 and deep-b section 5.

`tag_item(item)` returns (tags, subevent, market_tags). A tag names the event type. `TIER1` tags are top tier:
a relay-only item on a HELD name with a tier-1 tag may alert before a second source agrees (marked unconfirmed).
"""

from __future__ import annotations

import re

# 8-K item code -> tag
SEC_ITEM_TAGS = {
    "5.02": "officer_change", "4.02": "restatement", "1.03": "bankruptcy", "3.01": "delisting",
    "1.01": "mna", "2.01": "mna", "2.02": "results", "2.05": "restructuring", "2.06": "restructuring",
}
TIER1 = {"officer_change", "restatement", "bankruptcy", "delisting", "halt"}
PRIORITY = [
    "bankruptcy", "restatement", "delisting", "officer_change", "halt", "mna", "probe", "guidance", "results",
    "offering", "restructuring", "pause",
]
# A limit up-limit down (LULD) pause is a 5-minute volatility pause, not a news halt. Tag "pause": it alerts only for
# held names. Nasdaq codes LUDP / LUDS / M, NYSE reason "LULD Pause" (any text with LULD).
PAUSE_CODES = {"LUDP", "LUDS", "M"}


def is_pause(code: str | None) -> bool:
    c = (code or "").strip().upper()
    return c in PAUSE_CODES or "LULD" in c or "VOLATILITY" in c


# halt code -> plain words (no internal codes in a message)
HALT_WORDS = {
    "T1": "news pending", "T2": "news released", "T3": "news and resume times out", "T5": "single stock pause",
    "T6": "unusual market activity", "T8": "ETF issue", "T12": "exchange asked for more information",
    "H4": "listing problem", "H9": "filings not current", "H10": "SEC trading suspension", "H11": "regulatory concern",
    "O1": "operations issue", "IPO1": "IPO not yet trading", "MWC1": "market-wide circuit breaker",
    "MWC2": "market-wide circuit breaker", "MWC3": "market-wide circuit breaker",
    "LUDP": "5-minute volatility pause", "LUDS": "5-minute volatility pause", "M": "5-minute volatility pause",
}


def halt_words(code: str | None) -> str:
    c = (code or "").strip().upper()
    if not c:
        return "reason not given"
    if c in HALT_WORDS:
        return HALT_WORDS[c]
    if is_pause(c):
        return "5-minute volatility pause"
    return "news pending" if "NEWS" in c and "PEND" in c else "exchange halt"
MARKET_TAGS = ["fed", "tariff", "war", "president_remark"]

_X = re.IGNORECASE
HEADLINE_TAGS: list[tuple[str, re.Pattern]] = [
    ("bankruptcy", re.compile(r"chapter\s*11|bankrupt", _X)),
    ("restatement", re.compile(r"restat|non-?reliance", _X)),
    ("delisting", re.compile(r"delist|listing (deficiency|standards)", _X)),
    ("officer_change", re.compile(
        r"resign|steps? down|ousted|reinstat|fired|terminates? (ceo|cfo)|"
        r"(appoint|name|elect)\w*\b.{0,40}\b(ceo|cfo|chief executive|chief financial|chairman)|"
        r"\b(ceo|cfo|chief executive|chief financial)\b.{0,30}\b(depart|exit|retire|succe)", _X)),
    ("mna", re.compile(r"\bacquir|\bmerger|takeover|to buy\b|bid for|buyout|\bto be acquired", _X)),
    ("probe", re.compile(r"\bprobe\b|subpoena|investigation|\bDOJ\b|SEC charges|antitrust|\bFTC\b", _X)),
    ("guidance", re.compile(r"(raises?|cuts?|lowers?|withdraws?|updates?|reaffirms?)\W+(\w+\W+){0,3}(guidance|outlook|forecast)|"
                            r"(guidance|outlook|forecast)\W+(\w+\W+){0,3}(raised|cut|lowered|withdrawn)", _X)),
    ("results", re.compile(r"(reports?|announces?)\W+(\w+\W+){0,4}(quarter|annual|fiscal)\W+(\w+\W+){0,3}results|"
                           r"\bearnings (beat|miss)|beats? (estimates|expectations)|misses? (estimates|expectations)", _X)),
    ("offering", re.compile(r"\boffering\b|convertible|\bATM program|dilut|at-the-market", _X)),
    ("halt", re.compile(r"\bhalted\b|trading halt|\bhalt\b", _X)),
]
MARKET_HEADLINE: list[tuple[str, re.Pattern]] = [
    ("fed", re.compile(r"\b(FOMC|Fed|Federal Reserve)\b.{0,50}\b(emergency|cuts?|hikes?|raises?|slash\w*)\b|emergency (rate|meeting)", _X)),
    ("tariff", re.compile(r"tariff|export (ban|control|rule)|entity list|trade blacklist|sanction", _X)),
    ("war", re.compile(
        r"missile|airstrike|invasion|military strike|declares? war|\bwar (on|with|against)\b|"
        r"\b(attacks?|attacked|strikes?|struck)\s+(on|against)\b|tankers? hit|\bmines? in\b", _X)),
]
SPECULATION = re.compile(r"\b(bets?|odds|expects?|expected|forecasts?|pricing|priced|could|may|might|would)\b", _X)
SPEAKER = re.compile(r"^\s*(Trump|Bessent|Powell|Lutnick|White House|Fed Chair|Treasury Secretary)\b[^:]{0,20}:", _X)
SPEAKER_MARKET_WORDS = re.compile(
    r"tariff|rate|market|stock|dollar|oil|economy|sanction|\bfed\b|trade|ban\b|tax|inflation|yield|crash|china|tech|chip",
    _X)

# direction words for a subevent, so "resign" then "reinstate" in one cluster is a "reversed" update
_SUB = [
    ("reinstate", re.compile(r"reinstat|rehire|returns? as", _X)),
    ("resign", re.compile(r"resign|steps? down|ousted|fired|depart|terminat", _X)),
    ("appoint", re.compile(r"appoint|\bnames?\b|elect", _X)),
]
OFFERING_8K = re.compile(r"offering|convertible|at-the-market|prospectus", _X)


def tag_item(item: dict) -> tuple[list[str], str | None, list[str]]:
    """Return (company tags by priority, subevent or None, market-wide tags)."""
    title = item.get("title") or ""
    text = f"{title} {item.get('text') or ''}"
    tags: set[str] = set()
    for code in item.get("items") or []:
        if code in SEC_ITEM_TAGS:
            tags.add(SEC_ITEM_TAGS[code])
        if code == "8.01" and OFFERING_8K.search(text):
            tags.add("offering")
    if item.get("halt") is not None:
        tags.add("pause" if is_pause(item["halt"].get("code")) else "halt")
    elif item.get("family") != "filing":  # an 8-K title is only "8-K Company": the item codes carry the tag
        for tag, rx in HEADLINE_TAGS:
            if rx.search(title):
                tags.add(tag)
    if item.get("family") == "filing" and item.get("form") == "6-K":
        for tag, rx in HEADLINE_TAGS:  # a 6-K has no item codes: the exhibit title is all there is
            if rx.search(text):
                tags.add(tag)
    ranked = [t for t in PRIORITY if t in tags]
    sub = None
    if "officer_change" in tags:
        sub = next((name for name, rx in _SUB if rx.search(title)), None)
    market: list[str] = []
    if item.get("family") != "filing" and item.get("halt") is None:
        for tag, rx in MARKET_HEADLINE:
            if rx.search(title) and not (tag == "fed" and SPECULATION.search(title)):
                market.append(tag)
        if SPEAKER.search(title) and SPEAKER_MARKET_WORDS.search(title):
            market.append("president_remark")
    return ranked, sub, market


def event_of(tags: list[str]) -> str | None:
    return tags[0] if tags else None
