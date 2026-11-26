"""What an SEC filing says, from its TEXT. Pure rules: no network, no store, no model.

8-K: split the document into Items, then read the sentences of each Item. The item CODE only says which events a
section may hold; a sentence must name the event. Result: `event` (alert), `routine` (store only) or `held` (no rule
can decide: store for review, send nothing).

Form 4: read the ownership XML. Only open-market buys (code P) and sales (code S) are events.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from datetime import date

from .tags import PRIORITY

FACT_MAX = 320
FORM4_MAX = 700  # the trade and the other insiders of that day

EVENT, ROUTINE, HELD = "event", "routine", "held"


@dataclass(frozen=True)
class Reading:
    outcome: str  # EVENT, ROUTINE or HELD
    reason: str
    event: str | None = None
    sub: str | None = None
    fact: str | None = None  # one plain line from the filing text; set for EVENT only


# ---- HTML -> Item sections ------------------------------------------------------------------------------------

_HIDDEN = re.compile(r"(?is)<(ix:header|script|style|head)\b.*?</\1>|<!--.*?-->")
_BLOCK_END = re.compile(r"(?i)</(div|p|tr|li|table|h[1-6])\s*>|<br\s*/?>")
_CELL_END = re.compile(r"(?i)</t[dh]\s*>")
_ITEM_HEAD = re.compile(
    r"^[ \t]*item[ \t]*(\d\.\d{2})(?!\d)(?![ \t]*(?:of|above|below|and|or|is|in|to|,)\b)[ \t]*[.:\-–—]?[ \t]*(.*)$", re.I | re.M)
_END = re.compile(r"^\s*SIGNATURES?\s*$", re.I | re.M)


def to_text(doc: str) -> str:
    t = _HIDDEN.sub(" ", doc)
    t = re.sub(r"\s+", " ", t)  # source line breaks mean nothing in HTML
    t = _BLOCK_END.sub("\n", t)
    t = _CELL_END.sub(" ", t)
    t = re.sub(r"<[^>]+>", "", t)
    t = html.unescape(t).replace("\xa0", " ")
    t = re.sub(r"[ \t]+", " ", t)
    return re.sub(r" ?\n[ \n]*", "\n", t).strip()


def split_items(text: str) -> dict[str, str]:
    """{item code: body}. The heading title is cut from the body, so a title word never counts as an event."""
    end = _END.search(text)
    if end:
        text = text[: end.start()]
    heads = list(_ITEM_HEAD.finditer(text))
    out: dict[str, str] = {}
    for i, m in enumerate(heads):
        stop = heads[i + 1].start() if i + 1 < len(heads) else len(text)
        rest = m.group(2).strip()
        body = text[m.end():stop].strip()
        # a long text on the heading line is the title AND the first paragraph: keep it
        if len(rest) > 220:
            body = f"{rest}\n{body}"
        out[m.group(1)] = f"{out[m.group(1)]}\n{body}".strip() if m.group(1) in out else body
    return out


_ABBR = re.compile(r"\b(Inc|Corp|Co|Ltd|Mr|Ms|Mrs|Dr|No|Nos|Jr|Sr|St|L\.P|U\.S|N\.A|S\.A|vs|approx|[A-Z])\.", re.I)
_DOT = "․"  # stands in for a dot that ends no sentence


def sentences(body: str) -> list[str]:
    out = []
    for line in body.split("\n"):
        safe = _ABBR.sub(lambda m: m.group(0).replace(".", _DOT), line)
        for s in re.split(r"(?<=[.!?])[\"”)]?\s+(?=[A-Z“\"(•])", safe):
            s = s.replace(_DOT, ".").strip(" •·")
            if len(s) > 25:
                out.append(s)
    return out


# ---- event rules ------------------------------------------------------------------------------------------------

_X = re.IGNORECASE
# a sentence that points elsewhere or lists contract terms is not a fact
_BOILER = re.compile(
    r"incorporated (herein |into this item [\d.]+ )?by reference|information (set forth|contained|included|disclosed) (in|under)|"
    r"forward-looking|qualified in its entirety|\bcovenants?\b|\brestrict\w*|events? of default|among other things|"
    r"\bin the event of\b|change (of|in) control|customary", _X)
_DEAL_SKIP = r"(?![^.]{0,25}?\b(shares?|stock|warrants?|notes|units|securities|additional|up to)\b)"
MNA = [re.compile(p, _X) for p in (
    r"\b(entered into|signed|executed|terminated|amended)\b[^.]{0,200}\b(agreement and plan of (merger|reorganization)|"
    r"merger agreement|business combination agreement|asset purchase agreement)",
    r"\b(entered into|signed|executed)\b[^.]{0,120}\b(stock|share|equity|membership interests?|unit) purchase agreement\b"
    r"[^.]{0,250}\b(acquir\w+|sell all|purchase all|100%)",
    r"(?<!option )(?<!right )(?<!warrant )\b(agreed|agreement|definitive agreement|will|intends?|plans?) to "
    r"(acquire|be acquired|merge with|merge into|combine with)\b" + _DEAL_SKIP,
    r"\b(agreed|agreement|will|intends?|plans?) to (sell|divest)\b[^.]{0,100}\b(business|assets|subsidiary|division|segment|unit|equity interests?)\b",
    r"\b(completed|completion of|consummated|consummation of|closed|announced)\b (the |its |a |their )?(previously announced )?(proposed )?"
    r"(acquisition|merger|divestiture|business combination|sale)\b(?![^.]{0,90}?\b(shares|common stock|notes|securities|warrants|bonds|debentures)\b)",
)]
_OFFER_ACT = r"\b(priced|pricing of|entered into|commenced|launched|announced|completed|closed|closing of|agreed to (sell|issue))\b"
_OFFER_THING = (r"(public offering|registered direct offering|private placement|at-the-market|underwritten offering|"
                r"offering of [^.]{0,120}\b(shares|common stock|convertible)|convertible (senior )?notes|equity distribution agreement|"
                r"(underwriting|sales|distribution) agreement[^.]{0,250}\b(shares|common stock|convertible))")
OFFERING = [re.compile(_OFFER_ACT + r"[^.]{0,250}?\b" + _OFFER_THING, _X)]
_DEBT_ONLY = re.compile(r"\b(senior notes|notes due)\b", _X)
_EQUITY = re.compile(r"\b(convertible|common stock|ordinary shares|shares of)\b", _X)
OFFICER = [
    re.compile(r"\b(resigned|resigns|will resign|stepped down|steps down|will step down|retired|retires|will retire|will depart|"
               r"departed|was terminated|ceased to (serve|be)|was removed|reinstated|reinstates|informed [^.]{0,80}of (his|her|their) "
               r"(decision|intention) to (resign|retire|step down))\b"),
    re.compile(r"\b(appointed|appoints|elected|elects|named|names|promoted)\b[^.]{0,200}\b(chief [a-z]+( [a-z]+)? officer|CEO|CFO|COO|"
               r"president|director|chair\w*|officer|board)\b", _X),
]
EVENT_RULES: dict[str, list[re.Pattern]] = {
    "bankruptcy": [re.compile(r"(filed|commenced)[^.]{0,200}(chapter (11|7)|bankruptcy)|voluntary petitions?\b|\breceiver (was |has been )?appointed", _X)],
    "restatement": [re.compile(r"should no longer be relied upon|\bwill restate\b|\bto restate\b|restatement of [^.]{0,100}financial statements", _X)],
    "delisting": [re.compile(
        r"(received|notified|notice)[^.]{0,250}(not in compliance|noncompliance|deficien|delist|listing rule|listing standard)|"
        r"will be delisted|suspend trading", _X)],
    "officer_change": OFFICER,
    "mna": MNA,
    "results": [re.compile(
        r"\b(announc\w+|report(ed|s|ing)|releas\w+|issued)\b[^.]{0,200}\b(financial results|results of operations|results for|earnings)\b", _X)],
    "offering": OFFERING,
    "restructuring": [re.compile(
        r"\b(approved|committed to|announced|determined|initiated|recorded|will record|expects to record|concluded)\b[^.]{0,220}"
        r"\b(restructuring|reduction in (force|workforce)|workforce reduction|layoffs?|impairment)", _X)],
}
# which events a section of this item code may hold
ITEM_EVENTS: dict[str, tuple[str, ...]] = {
    "1.01": ("mna", "offering"), "1.02": ("mna",), "1.03": ("bankruptcy",), "2.01": ("mna",), "2.02": ("results",),
    "2.05": ("restructuring",), "2.06": ("restructuring",), "3.01": ("delisting",), "4.02": ("restatement",),
    "5.02": ("officer_change",), "7.01": ("mna", "offering"), "8.01": ("mna", "offering", "bankruptcy"),
}
# these item codes are paperwork on their own
PAPERWORK_ITEMS = {"3.03": "rights of holders (charter paperwork)", "5.03": "charter or bylaw restatement", "5.07": "shareholder vote count",
                   "9.01": "exhibits only"}
_REG_FD = re.compile(r"\b(intends?|will|may) (to )?(use|announce|disclose|distribute|post)\b[^.]{0,300}\b(website|channels?|investor relations|social media)", _X)
_REGISTRATION = re.compile(
    r"opinion of|legal opinion|consent of|registration statement|prospectus supplement|as exhibit \d", _X)
_PAY_ONLY = re.compile(r"compensat\w+|bonus|salary|equity award|incentive plan|severance plan|indemnification agreement", _X)
_IPO_CLOSE = re.compile(
    r"(completed|closed|consummated)\b[^.]{0,80}\b(IPO\b|initial public offering)|closing of (the |its )?(IPO\b|initial public offering)", _X)
# the closing itself, with its size: enough without a charter change
_IPO_SIZED = re.compile(r"(completed|closed|consummated) (its|the) (IPO|initial public offering) of [\d,]+ ", _X)
_SUB = [
    ("reinstate", re.compile(r"reinstat|rehire|returns? as", _X)),
    ("resign", re.compile(r"resign|steps? down|stepped down|retire|ousted|fired|depart|terminat|removed|ceased", _X)),
    ("appoint", re.compile(r"appoint|\bnamed?s?\b|elect|promot", _X)),
]


def _flat(sentence: str) -> str:
    """For the rules only: inside ONE sentence a dot ("Inc.", "$4.2 billion") must not stop a `[^.]` span."""
    return sentence.replace(".", "\u2024")


def _says(rx: re.Pattern, body: str) -> bool:
    return any(rx.search(_flat(s)) for s in sentences(body))


def _ipo_closing(items: dict[str, str]) -> bool:
    """This filing reports the close of the IPO. A later filing that only mentions an old IPO is not one."""
    whole = "\n".join(items.values())
    return _says(_IPO_SIZED, whole) or (("5.03" in items or "3.03" in items) and _says(_IPO_CLOSE, whole))


def _match(event: str, body: str) -> str | None:
    """The first sentence of `body` that states `event`."""
    for rx in EVENT_RULES[event]:  # the first rule that fits wins: a departure beats an appointment
        for s in sentences(body):
            if _BOILER.search(s) or not rx.search(_flat(s)):
                continue
            if event == "offering" and _DEBT_ONLY.search(s) and not _EQUITY.search(s):
                continue
            return s
    return None


# ---- the fact line ------------------------------------------------------------------------------------------------

_MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December"
_DATE = re.compile(rf"\b({_MONTHS})\s+\d{{1,2}},\s+\d{{4}}")
_REPORT_DATE = re.compile(rf"earliest event reported\s*\)?\s*:?\s*((?:{_MONTHS})\s+\d{{1,2}},\s+\d{{4}})", re.I)
_MONEY = re.compile(r"(?:US)?\$\s?(\d[\d,]*(?:\.\d+)?)(\s?(?:trillion|billion|million|thousand)\b)?")


def plain_line(sentence: str, company: str) -> str:
    """One plain line from a filing sentence: no definitions in brackets, no legal filler, no `$` (a `$` line needs a %)."""
    t = sentence
    for _ in range(4):
        t = re.sub(r"\s*\([^()]*\)", "", t)
    t = re.sub(r",?\s*(\$[\d.]+ )?par value (of )?\$[\d.]+ per share,?", "", t)
    t = re.sub(r",?\s*severally and not jointly(\s*,)?", "", t)
    t = re.sub(r",?\s*at \d{1,2}:\d\d\s?[ap]\.?m\.?,? (Eastern|ET|EST|EDT)( Standard| Daylight)?( Time)?", "", t)
    t = re.sub(r"\b[Tt]he (Company|Registrant)\b", lambda _m: company, t)
    t = re.sub(r"[“”\"*]", "", t)
    t = _MONEY.sub(lambda m: f"{m.group(1)}{m.group(2) or ''} dollars", t)
    t = re.sub(r"\bthe Board\b(?! of)", "the board of directors", t)
    t = t.replace("->", " to ").replace("[", "(").replace("]", ")")
    t = re.sub(r"\s+([,.;:])", r"\1", re.sub(r"\s+", " ", t)).strip()
    return t.rstrip(" .;:")


def clip(text: str, n: int = FACT_MAX) -> str:
    if len(text) <= n:
        return text
    return text[:n].rsplit(" ", 1)[0].rstrip(" ,;:") + "…"


def read_8k(doc: str, company: str) -> Reading:
    """Decide what one 8-K says."""
    text = to_text(doc)
    items = split_items(text)
    if not items:
        return Reading(HELD, "no Item heading found in the document")
    ipo_closing = _ipo_closing(items)
    found: list[tuple[int, str, str]] = []  # (priority, event, sentence)
    why: dict[str, str] = {}  # item code -> why it is routine
    undecided: list[str] = []
    for code, body in items.items():
        hits = []
        for event in ITEM_EVENTS.get(code, ()):
            if ipo_closing and event == "offering":
                continue
            s = _match(event, body)
            if s and ipo_closing and event == "officer_change" and not _SUB[1][1].search(s):
                s = None  # directors who join at the IPO closing are part of the closing
            if s:
                hits.append((PRIORITY.index(event), event, s))
        if hits:
            found += hits
            continue
        if code in PAPERWORK_ITEMS:
            why[code] = PAPERWORK_ITEMS[code]
        elif ipo_closing and code in ("1.01", "3.02", "5.02", "7.01", "8.01"):
            why[code] = "IPO closing paperwork"
        elif code == "7.01" and _says(_REG_FD, body):
            why[code] = "Reg FD channel notice"
        elif code == "8.01" and _REGISTRATION.search(body):
            why[code] = "registration paperwork"
        elif code == "5.02" and _PAY_ONLY.search(body):
            why[code] = "pay plan, no change of people"
        else:
            undecided.append(code)
    if found:
        _p, event, sentence = min(found, key=lambda h: h[0])
        line = plain_line(sentence, company)
        when = _REPORT_DATE.search(text)
        tail = f" (event date {when.group(1)})" if when and not _DATE.search(clip(line)) else ""
        sub = next((n for n, rx in _SUB if rx.search(sentence)), None) if event == "officer_change" else None
        return Reading(EVENT, f"the text of the filing states: {event}", event, sub, clip(line, FACT_MAX - len(tail)) + tail)
    if ipo_closing and not undecided:
        return Reading(ROUTINE, "IPO closing paperwork (Items " + ", ".join(items) + ")")
    if undecided:
        return Reading(HELD, "no rule can decide Item " + ", ".join(undecided) + ": the text names no event")
    reasons = [why[c] for c in why if c != "9.01"] or list(why.values())
    return Reading(ROUTINE, "; ".join(dict.fromkeys(reasons)))


# ---- Form 4 -------------------------------------------------------------------------------------------------------


def person(name: str) -> str:
    """SEC writes a person as "LAST FIRST MIDDLE". An entity name stays as filed."""
    words = name.split()
    entity = re.search(r"\b(LLC|L\.?P\.?|INC|CORP|FUND|TRUST|CAPITAL|PARTNERS|HOLDINGS|LTD|MANAGEMENT|GROUP)\b", name, re.I)
    if name.isupper():
        words = [w if re.fullmatch(r"II|III|IV", w) else w.title() for w in words]
    suffix = [words.pop()] if len(words) > 2 and words[-1].rstrip(".").upper() in ("JR", "SR", "II", "III", "IV") else []
    if entity or len(words) < 2 or len(words) > 4:
        return " ".join([*words, *suffix])
    return " ".join([*words[1:], words[0], *suffix])


_SHORT_ROLE = re.compile(r"\bChief (Executive|Financial|Operating|Technology|Accounting|Revenue|Legal|Marketing) Officer\b", re.I)


def role(row: dict, remarks: str) -> str:
    """Officer title (short C-level form) and "director", as filed."""
    title = row.get("title") or ""
    if "remarks" in title.lower():
        m = re.search(r"officer title:\s*([^.;]+)", remarks, re.I)
        title = m.group(1).strip() if m else "officer"
    title = _SHORT_ROLE.sub(lambda m: "C" + m.group(1)[0].upper() + "O", title)
    parts = [title] if title else []
    parts += [r.lower() if r != "10% owner" else "10 percent owner" for r in row.get("roles") or [] if r in ("Director", "10% owner")]
    return " and ".join(parts) or "insider"


def trades(rows: list[dict], dates: set[str] | None = None) -> dict[str, dict]:
    """Open-market trades of one filing: {"P" or "S": {shares, value, avg, dates}}. Optionally only some trade dates."""
    out: dict[str, dict] = {}
    for r in rows:
        if r.get("table") != "nonDerivative" or r.get("code") not in ("P", "S") or not r.get("shares"):
            continue
        if dates is not None and r.get("txnDate") not in dates:
            continue
        t = out.setdefault(r["code"], {"shares": 0.0, "value": 0.0, "priced": 0.0, "dates": set()})
        t["shares"] += r["shares"]
        if r.get("price"):
            t["value"] += r["shares"] * r["price"]
            t["priced"] += r["shares"]
        t["dates"].add(r.get("txnDate"))
    for t in out.values():
        t["avg"] = t["value"] / t["priced"] if t["priced"] else None
    return out


def _md(iso: str) -> str:
    d = date.fromisoformat(iso[:10])
    return f"{d.month}/{d.day}"


def span(dates: set[str]) -> str:
    d = sorted(x for x in dates if x)
    if not d:
        return "an unknown date"
    return _md(d[0]) if len(d) == 1 else f"{_md(d[0])} to {_md(d[-1])}"


def _money(v: float) -> str:
    return f"{v / 1e9:,.1f} billion" if v >= 1e9 else f"{v / 1e6:,.1f} million" if v >= 1e6 else f"{v:,.0f}"


def form4_facts(rows: list[dict], remarks: str, planned: bool) -> tuple[str, str, set[str]]:
    """(event, fact line without the other insiders, trade dates) of a Form 4 that has open-market trades."""
    mine = trades(rows)
    main = max(mine, key=lambda c: mine[c]["value"])
    first = rows[0]
    who = "; ".join(person(n) for n in (first.get("insider") or "unnamed insider").split("; "))
    parts = []
    for code in sorted(mine, key=lambda c: c != main):
        t = mine[code]
        price = (f" at {t['avg']:,.2f} dollars a share on average, {_money(t['value'])} dollars in total" if t["avg"]
                 else " with no price in the filing")
        parts.append(f"{'bought' if code == 'P' else 'sold'} {t['shares']:,.0f} shares{price}")
    dates = set().union(*(t["dates"] for t in mine.values()))
    filed = (first.get("filedAt") or "")[:10]
    when = f" on {span(dates)}"
    if filed and all(dates):
        lag = (date.fromisoformat(filed) - date.fromisoformat(max(dates))).days
        when += f", filed {_md(filed)} ({lag} day{'' if lag == 1 else 's'} after the {'last ' if len(dates) > 1 else ''}trade)"
    plan = ", under a pre-set 10b5-1 trading plan" if planned else ""
    return ("insider_buy" if main == "P" else "insider_sell"), f"{who} ({role(first, remarks)}) {' and '.join(parts)}{when}{plan}", dates


def others_line(others: list[tuple[list[dict], str]], dates: set[str], skipped: int = 0) -> str:
    """Open-market trades of other insiders on the same trade date(s), from the filings read."""
    by: dict[tuple[str, str], list[float]] = {}
    for rows, remarks in others:
        for code, t in trades(rows, dates).items():
            who = f"{person((rows[0].get('insider') or 'unnamed').split('; ')[0])} ({role(rows[0], remarks)})"
            by.setdefault((who, code), [0.0])[0] += t["shares"]
    tail = f" ({skipped} more filings not read)" if skipped else ""
    if not by:
        return "No other insider open-market trade filed for that day" + tail
    ranked = sorted(by.items(), key=lambda p: (p[0][1] != "P", -p[1][0]))
    shown = [f"{who} {'bought' if code == 'P' else 'sold'} {v[0]:,.0f}" for (who, code), v in ranked[:6]]
    more = f"; {len(ranked) - 6} more" if len(ranked) > 6 else ""
    return "Same day, other insiders: " + "; ".join(shown) + more + tail


def form4_line(fact: str, others: str) -> str:
    """The one line of a Form 4 alert. No marks that the message layout reads as bold or a tag."""
    return clip(re.sub(r"[*\[\]$]", "", f"{fact}. {others}").replace("->", " to "), FORM4_MAX)
