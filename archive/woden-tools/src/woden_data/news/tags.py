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
    "bankruptcy", "restatement", "delisting", "officer_change", "halt", "luld", "mna", "probe", "guidance", "results",
    "offering", "restructuring",
]
# LULD (limit up-limit down) pauses last 5 minutes and are routine. Nasdaq codes LUDP, LUDS and M; NYSE text "LULD Pause".
LULD_RX = re.compile(r"\b(?:LULD|LUDP|LUDS)\b|volatility (?:trading )?pause|^M$", re.IGNORECASE)


def is_luld(halt: dict | None) -> bool:
    """True when a halt record is a 5-minute LULD or volatility pause (other codes keep the normal halt rule)."""
    code = ((halt or {}).get("code") or "").strip()
    return bool(code and LULD_RX.search(code))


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
        tags.add("luld" if is_luld(item["halt"]) else "halt")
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
