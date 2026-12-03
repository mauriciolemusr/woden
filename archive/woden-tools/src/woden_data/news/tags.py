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
    # officer_change is NOT here: a headline gets it only from `officer_event` (a change verb with an officer subject)
    ("mna", re.compile(r"\bacquir|\bmerger|takeover|to buy\b|bid for|buyout|\bto be acquired", _X)),
    ("probe", re.compile(r"\bprobe\b|subpoena|investigation|\bDOJ\b|SEC charges|antitrust|\bFTC\b", _X)),
    ("guidance", re.compile(r"(raises?|cuts?|lowers?|withdraws?|updates?|reaffirms?)\W+(\w+\W+){0,3}(guidance|outlook|forecast)|"
                            r"(guidance|outlook|forecast)\W+(\w+\W+){0,3}(raised|cut|lowered|withdrawn)", _X)),
    ("results", re.compile(r"(reports?|announces?)\W+(\w+\W+){0,4}(quarter|annual|fiscal)\W+(\w+\W+){0,3}results|"
                           r"\bearnings (beat|miss)|beats? (estimates|expectations)|misses? (estimates|expectations)", _X)),
    ("offering", re.compile(r"\boffering\b|convertible|\bATM program|dilut|at-the-market", _X)),
    # no "halt" here: a trading halt comes ONLY from an exchange halt list (item["halt"]). A headline with "halted"
    # ("dozens of Nvidia export control probes halted last year") is not a halt of the stock (alert 34, 12-03).
]

# ---- officer change: the event must be IN the headline, not a word in it (12-03 alerts 33, 36-38) ----------------
# An officer change needs a change verb in a finite form ("resigns", "steps down", "reinstates", "names ... CEO")
# whose subject is an officer role or the board. A noun ("his resignation", "the reinstatement", "his ouster"), a
# look-back ("since being reinstated", "for getting me reinstated"), or another person ("she had resigned from
# Megaspeed") is not an event.
ROLE = (r"(?:ceo|cfo|coo|cto|chief\s+\w+\s+officer|chief\s+executive|chief\s+financial|chair(?:man|woman)?|president|"
        r"co-?founder|founder|director|board)")
_VERB_SUB = [
    ("reinstate", r"reinstates|reinstated|rehires|rehired|returns\s+as|to\s+return\s+as|is\s+back\s+as"),
    ("resign", r"resigns|resigned|has\s+resigned|will\s+resign|to\s+resign|is\s+resigning|steps\s+down|stepped\s+down|"
               r"to\s+step\s+down|will\s+step\s+down|is\s+stepping\s+down|ousts|ousted|fires|fired|is\s+fired|"
               r"departs|departed|to\s+depart|will\s+depart|is\s+departing|retires|to\s+retire|will\s+retire|"
               r"terminates|terminated|exits|to\s+exit|will\s+exit|out\s+as"),
    ("appoint", r"appoints|appointed|names|named|elects|elected|hires|hired|promotes|promoted|taps|picks|"
                r"to\s+succeed|succeeds"),
]
_VERB = re.compile(r"\b(?:" + "|".join(f"(?P<{n}>{rx})" for n, rx in _VERB_SUB) + r")\b", _X)
_PRONOUN = re.compile(r"\b(?:i|me|he|she|we|they|you|him|her|them|it|who|whom)\b\W*(?:\w+\W+){0,1}$", _X)
# words just before the verb that make it a look-back or a side clause, not today's event
_LOOKBACK = re.compile(r"\b(?:since|after|following|amid|about|over|before|until|for\s+getting|getting|got|"
                       r"being|been|when|once|saga|why|how|whether|if)\b\W*(?:\w+\W+){0,2}$", _X)
_ROLE_RX = re.compile(r"\b" + ROLE + r"s?\b", _X)
_QUOTE = re.compile(r"^[^:]{2,60}:\s")  # "Nvidia CEO Huang: ..." = a person speaking; the rest is a quote


def officer_event(title: str) -> tuple[str, int, int] | None:
    """(sub, verb start, verb end) when the headline itself reports an officer or director change, else None.

    The subject of the change verb must be an officer role or the board ("Nvidia CEO Jensen Huang resigns",
    "NVIDIA Board reinstates Jensen Huang as CEO", "Huang reinstated as Nvidia CEO", "Acme names new CFO").
    """
    t = title or ""
    m0 = _QUOTE.match(t)
    body_start = m0.end() if m0 else 0  # a quote is what someone SAID; an officer change in a quote is not reported
    for m in _VERB.finditer(t, body_start):
        sub = next(n for n, _ in _VERB_SUB if m.group(n))
        before, after = t[max(body_start, m.start() - 70):m.start()], t[m.end():m.end() + 60]
        if _PRONOUN.search(before) or _LOOKBACK.search(before):
            continue
        near_before = " ".join(before.split()[-6:])
        if sub == "appoint":
            # "<Company|Board> names <person> (as) CEO": the role comes after the verb, within a few words
            if re.match(r"\W*(?:[\w.'-]+\W+){0,5}?(?:as\s+)?(?:its\s+|the\s+|new\s+|interim\s+|next\s+)*" + ROLE + r"\b",
                        after, _X):
                return sub, m.start(), m.end()
            if _ROLE_RX.search(near_before):  # "Acme CEO named chairman" / "CFO appointed"
                return sub, m.start(), m.end()
            continue
        if _ROLE_RX.search(near_before):  # "Nvidia CEO Jensen Huang resigns", "NVIDIA Board reinstates ..."
            return sub, m.start(), m.end()
        if re.match(r"\W*(?:as\s+)?(?:\w+\W+){0,2}?" + ROLE + r"\b", after, _X):  # "Huang reinstated as Nvidia CEO"
            return sub, m.start(), m.end()
    return None
# Market shock tags. A loose word is not an event: "missile" is in every defense contract, "tariff" in every earnings call,
# "rate" in "corporate". Each tag needs an action phrase. A business headline (contract, award, test, earnings) is vetoed.
# Real news about a war, a tariff or a sanction still fires.
BUSINESS = re.compile(
    r"\bcontracts?\b|\bcontractor|\bawarded\b|\bawards?\b.{0,30}\b(contract|deal)|\bselected\b|\bprocure|\bbacklog|"
    r"\bearnings\b|\bquarter(ly)?\b|\brevenue|\bguidance\b|\bprice target|\bupgrad|\bdowngrad|\bunveil|\bprototype|"
    r"\bmanufactur|\bproduction (of|line|contract)|\bdevelopment (of|program|contract)|\badvance development|"
    r"\bpartnership\b|\bteams? up\b|\bcommittee\b|\bboard of directors\b", _X)
# A test is product news ("Raytheon completes missile test") unless a hostile state does it.
TEST_WORDS = re.compile(r"\btest(s|ed|ing)?\b|\btest-?fir", _X)
HOSTILE = re.compile(r"north korea|pyongyang|\biran\w*|\brussia\w*|\bchin(a|ese)\b|\bhouthis?\b|hezbollah|\bhamas\b", _X)
# A war event needs a conflict context: a party, a place or a force.
CONFLICT = re.compile(
    r"\biran\w*|\bisrael\w*|\brussia\w*|\bukrain\w*|\bchin(a|ese)\b|\btaiwan\w*|\bkorea\w*|\bpalestin\w*|\bhamas\b|"
    r"hezbollah|\bhouthis?\b|\bgaza\b|lebanon|\bsyria\w*|\byemen\w*|\bsaudi\b|\bnato\b|pentagon|kremlin|tehran|moscow|"
    r"beijing|kyiv|kiev|jerusalem|\bidf\b|hormuz|\bred sea\b|black sea|\bbaltic\b|persian gulf|strait of|\bmilitary\b|"
    r"\btroops?\b|\barmy\b|\bnavy\b|air force|warships?|\bdrones?\b|\bnuclear\b|\bu\.?s\.? (forces|military)", _X)
WAR_EVENT = re.compile(
    r"\bairstrikes?\b|\binvasion\b(?! of privacy)|\binvad(e|es|ed|ing)\b|\bmilitary strikes?\b|\bdeclares? war\b|"
    r"\bwar (on|with|against)\b(?! (drugs|cancer|inflation|poverty|crime|terror))|"
    r"\bmissile (strikes?|attacks?|barrage|salvo|launch(es)?)\b|\b(fires?|fired|launch(es|ed)?)\s+(\w+\s+){0,3}missiles?\b|"
    r"\bmissiles?\s+(hit|hits|struck|strike|slam\w*|land\w*|rain\w*)\b|"
    r"\b(attacks?|attacked|strikes?|struck)\s+(on|against)\b|\b(drone|air|naval|terror) attacks?\b|"
    r"\btankers?\b.{0,30}\b(hit|struck|attacked|seized|hijacked)\b(?! by a truck)|\bhit (a |by )?mines?\b|"
    r"\bmines? in (the )?(hormuz|strait|gulf|red sea|black sea|baltic)", _X)
NOT_WAR = re.compile(r"\b(price|trade|bidding|streaming|talent|culture|turf|proxy|legal|patent|chip) war\b", _X)
FED_EVENT = re.compile(
    r"\b(FOMC|Fed|Federal Reserve)\b.{0,50}\b(emergency|cuts?|hikes?|raises?|slash\w*)\b|emergency (rate|meeting)", _X)
TARIFF_EVENT = re.compile(
    r"\btariffs?\b|\bexport (bans?|controls?|rules?|restrictions?|licen[cs]es?)\b|\bentity list\b|\btrade blacklist\b|"
    r"\bsanctions? (on|against|relief|waivers?)\b|\bsanctioning\b|"
    r"\b(impos\w+|new|more|fresh|widen\w*|expand\w*|tighten\w*|lift\w*|eas(e|es|ed|ing)|adds?|slaps?|hits?)\s+(\w+\s+){0,3}sanctions?\b",
    _X)
SPECULATION = re.compile(r"\b(bets?|odds|expects?|expected|forecasts?|pricing|priced|could|may|might|would)\b", _X)
SPEAKER = re.compile(r"^\s*(Trump|Bessent|Powell|Lutnick|White House|Fed Chair|Treasury Secretary)\b[^:]{0,20}:", _X)
# whole words only: "rate" must not match "corporate" or "separate"; bare "tech" and "chip" are product news
SPEAKER_MARKET_WORDS = re.compile(
    r"\b(tariffs?|rates?|markets?|stocks?|dollar|oil|economy|sanctions?|fed|trade|bans?|tax(es)?|inflation|yields?|crash|china)\b|"
    r"\bchips?\b.{0,30}\b(export|ban|tariffs?|curbs?|restrictions?)\b|\b(export|ban|tariffs?|curbs?|restrictions?)\b.{0,30}\bchips?\b",
    _X)


def market_tags(title: str) -> list[str]:
    """Market-wide shock tags of a headline: fed, tariff, war. A business headline gets none."""
    out: list[str] = []
    if BUSINESS.search(title):
        return out
    if FED_EVENT.search(title) and not SPECULATION.search(title):
        out.append("fed")
    if TARIFF_EVENT.search(title):
        out.append("tariff")
    if WAR_EVENT.search(title) and CONFLICT.search(title) and not NOT_WAR.search(title):
        if not TEST_WORDS.search(title) or HOSTILE.search(title):
            out.append("war")
    return out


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
    officer = None
    if item.get("halt") is None and item.get("family") != "filing":
        officer = officer_event(title)
    if item.get("family") == "filing" and item.get("form") == "6-K":
        for tag, rx in HEADLINE_TAGS:  # a 6-K has no item codes: the exhibit title is all there is
            if rx.search(text):
                tags.add(tag)
        officer = officer_event(text)
    if officer is not None:
        tags.add("officer_change")
    ranked = [t for t in PRIORITY if t in tags]
    sub = None
    if "officer_change" in tags:
        sub = officer[0] if officer else next((name for name, rx in _SUB if rx.search(title)), None)
    market: list[str] = []
    if item.get("family") != "filing" and item.get("halt") is None:
        market += market_tags(title)
        if SPEAKER.search(title) and SPEAKER_MARKET_WORDS.search(title):
            market.append("president_remark")
    return ranked, sub, market


def event_of(tags: list[str]) -> str | None:
    return tags[0] if tags else None
