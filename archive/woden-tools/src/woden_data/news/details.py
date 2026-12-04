"""Alert details (owner 12-04, fleet/pending/woden-news-details-1204.md): read the linked release body and quote its key facts.

The GME 12/04 09:24 alert said "Announces Release Date for Third Quarter Fiscal 2026 Results" with no date; the release
body says "Tuesday, December 8, 2026". Rules:
- Only a primary document is read: the company newsroom page or a wire release (PR Newswire, Business Wire) on an
  allowed host. A relay or a Google News link is never read.
- Facts are QUOTED sentences from the body (dates, numbers, names, guidance). Nothing is made up. The only changes:
  "$1.2 billion" is written "1.2 billion dollars" (the message rule: a price only on the price line) and an Eastern
  time is written in Central Time (the message rule: CT only).
- Hard limits: DOC_LIMIT seconds per page, MAX_DOCS pages per run. A failed read gives no fact line, never a guess.
- The next dated event: a date in the release (company word), else the earnings calendar (said "not confirmed by the
  company").
"""

from __future__ import annotations

import html as htmlmod
import re
import threading
import time
from datetime import date, datetime, timezone
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

CT = ZoneInfo("America/Chicago")
DOC_LIMIT = 6.0  # seconds per page (wall clock)
MAX_DOCS = 3  # pages read per run
RUN_LIMIT = 30.0  # no page read after this many seconds from the start of the run (the command timeout is 52 s)
FACT_CHARS = 380  # the fact line: at most this many characters of quotes
READ_FAMILIES = {"newsroom", "wire"}
NEVER_HOSTS = {"news.google.com"}  # a Google News link is a redirect page, not the release

MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December")
_MON = r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|Sept?(?:ember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?"
DATE_RE = re.compile(r"\b(?:(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday),?\s+)?(" + _MON + r")\s+(\d{1,2}),\s+(\d{4})\b")
MONEY_RE = re.compile(r"\$\s?\d|\b\d[\d,.]*\s?(?:million|billion|trillion|percent)\b|\d\s?%", re.I)
GUIDE_RE = re.compile(r"\b(?:guidance|outlook|expects?|forecast|raises?|lowers?|reaffirm\w*|revenue|net sales|earnings per share|EPS)\b", re.I)
NAME_RE = re.compile(r"\b(?:appoint\w*|named|elect\w*|resign\w*|step(?:s|ping)? down|retire\w*|successor|chief \w+ officer|CEO|CFO|COO)\b", re.I)
DEAL_RE = re.compile(r"\b(?:acquir\w+|merger|agreement|per share in cash|transaction|offering|priced|notes due)\b", re.I)
BOILER = re.compile(r"forward-looking|safe harbor|about [A-Z]|investor relations|media contact|^contacts?\b|source:|"
                    r"cautionary|this press release|non-gaap|reconciliation|www\.|https?://|@|\(\d{3}\)\s?\d{3}-\d{4}|"
                    r"undue reliance|risk factors", re.I)
CONTAINERS = (
    re.compile(r"<div[^>]+class=\"[^\"]*(?:evergreen-news-body|module_body|module-news-details_body)[^\"]*\"[^>]*>", re.I),
    re.compile(r"<(?:section|div)[^>]+class=\"[^\"]*release-body[^\"]*\"[^>]*>", re.I),
    re.compile(r"<div[^>]+class=\"[^\"]*bw-release-story[^\"]*\"[^>]*>", re.I),
    re.compile(r"<article\b[^>]*>", re.I),
)
META_DESC = re.compile(r"<meta[^>]+(?:property=\"og:description\"|name=\"description\")[^>]*>", re.I)
CONTENT_ATTR = re.compile(r"content=\"([^\"]*)\"", re.I)
END_MARKERS = re.compile(r"<div[^>]+class=\"[^\"]*(?:bw-contact-info|module_attachments|module-news-details_footer|"
                         r"release-footer)[^\"]*\"|<footer\b|<h\d[^>]*>\s*About\s", re.I)
DATELINE = re.compile(r"^[^\n]{0,120}?--\s*\((?:BUSINESS WIRE|GLOBE NEWSWIRE|ACCESSWIRE|PRNewswire)[^)]*\)\s*--\s*|"
                      r"^[^\n]{0,120}?/PRNewswire(?:-\w+)?/\s*--\s*", re.I)
_ABBR = re.compile(r"\b(Inc|Corp|Co|Ltd|Mr|Ms|Mrs|Dr|Jr|Sr|St|No|vs|U\.S|a\.m|p\.m|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)\.")
_SPLIT = re.compile(r"(?<=[.!?])[\"”’]?\s+(?=[A-Z“\"(])")
ET_TIME = re.compile(r"\b(\d{1,2})(?::(\d\d))?\s?(a\.m\.|p\.m\.|am|pm|AM|PM)\s*\(?(?:ET|EST|EDT|Eastern(?: Standard| Daylight)?(?: Time)?)\)?")
_MONEY = re.compile(r"\$\s?(\d[\d,]*(?:\.\d+)?)(\s?(?:trillion|billion|million|thousand|bn|mm|[BMK])\b)?", re.I)


# ---- page -> plain body text ------------------------------------------------------------------------------------
def _strip(fragment: str) -> str:
    t = re.sub(r"(?is)<(script|style|noscript)\b.*?</\1>", " ", fragment)
    t = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>|</h\d>|</tr>", "\n", t)
    t = re.sub(r"<[^>]+>", " ", t)
    t = htmlmod.unescape(t).replace("\xa0", " ")
    t = re.sub(r"[ \t\r\f\v]+", " ", t)
    return "\n".join(ln.strip() for ln in t.split("\n") if ln.strip())


def release_body(page: str) -> str:
    """The release text of a newsroom or wire page; the page's own description when no body container is found."""
    for rx in CONTAINERS:
        m = rx.search(page)
        if not m:
            continue
        chunk = page[m.end(): m.end() + 60000]
        end = END_MARKERS.search(chunk)
        text = _strip(chunk[: end.start()] if end else chunk)
        if len(text) >= 40:
            return DATELINE.sub("", text, count=1).strip()
    for tag in META_DESC.findall(page):
        c = CONTENT_ATTR.search(tag)
        if c and len(c.group(1)) >= 40:
            return DATELINE.sub("", htmlmod.unescape(c.group(1)), count=1).strip()
    return ""


def sentences(body: str) -> list[str]:
    out = []
    for para in body.split("\n"):
        para = DATELINE.sub("", para, count=1).strip()
        protected = _ABBR.sub(lambda m: m.group(0).replace(".", "\u2024"), para)
        for s in _SPLIT.split(protected):
            s = s.replace("\u2024", ".").strip()
            if s:
                out.append(s)
    return out


# ---- the message rules on a quote -------------------------------------------------------------------------------
def _et_to_ct(m: re.Match) -> str:
    h, mm, ap = int(m.group(1)), m.group(2) or "00", m.group(3).lower().replace(".", "")
    h24 = (h % 12) + (12 if ap == "pm" else 0)
    h24 = (h24 - 1) % 24
    return f"{h24:02d}:{mm} CT"


def message_safe(text: str) -> str:
    """The two allowed changes to a quote: Eastern time -> CT, "$X" -> "X dollars". Nothing else."""
    t = ET_TIME.sub(_et_to_ct, text)
    t = _MONEY.sub(lambda m: f"{m.group(1)}{m.group(2) or ''} dollars", t)
    return re.sub(r"\s+", " ", t).strip()


def _shorten(s: str, n: int) -> str:
    """A long sentence: keep the clause with the fact. Never cut mid-word; a cut is shown with '…'."""
    if len(s) <= n:
        return s
    hit = DATE_RE.search(s) or MONEY_RE.search(s)
    if hit and hit.end() > n:
        start = s.rfind(" ", 0, max(0, hit.start() - n // 2))
        s = "…" + s[start + 1:]
    if len(s) <= n:
        return s
    cut = s.rfind(" ", 0, n)
    return s[: cut if cut > 0 else n].rstrip(" ,;:") + "…"


# ---- facts -------------------------------------------------------------------------------------------------------
def _score(s: str, event: str) -> int:
    if len(s) < 30 or BOILER.search(s):
        return -1
    score = 0
    if DATE_RE.search(s):
        score += 3 if event in ("results", "guidance") else 2
    if MONEY_RE.search(s):
        score += 2
    if GUIDE_RE.search(s):
        score += 1 if event in ("results", "guidance") else 0
    if NAME_RE.search(s) and event == "officer_change":
        score += 2
    if DEAL_RE.search(s) and event in ("mna", "offering"):
        score += 2
    return score


def key_facts(body: str, event: str, limit: int = FACT_CHARS) -> list[str]:
    """1-2 quoted sentences of the body with the key fact (date, number, name, guidance), lead first.
    No sentence with a fact = the lead sentence (the release's own summary)."""
    sents = sentences(body)[:40]
    scored = [(_score(s, event), i, s) for i, s in enumerate(sents)]
    picks = sorted((x for x in scored if x[0] > 0), key=lambda x: (-x[0], x[1]))[:2]
    if not picks:
        lead = next((x for x in scored if x[0] == 0), None)
        picks = [lead] if lead else []
    if len(picks) == 2 and _same(picks[0][2], picks[1][2]):
        picks = picks[:1]
    picks.sort(key=lambda x: x[1])
    out, used = [], 0
    for _sc, _i, s in picks:
        q = _shorten(message_safe(s), max(80, limit - used))
        if used + len(q) > limit and out:
            break
        out.append(q)
        used += len(q)
    return out


def _same(a: str, b: str) -> bool:
    wa, wb = set(re.findall(r"[a-z0-9]+", a.lower())), set(re.findall(r"[a-z0-9]+", b.lower()))
    return bool(wa and wb) and len(wa & wb) / min(len(wa), len(wb)) >= 0.5


def fact_line(facts: list[str], who: str) -> str:
    return f"{who} says: " + " ".join(f"“{q.rstrip()}”" for q in facts)


def first_date(texts: list[str], after: date) -> tuple[date, str] | None:
    """The first date in the texts AFTER `after` (the release day itself is not a next event): (date, words as written)."""
    for t in texts:
        for m in DATE_RE.finditer(t):
            mon = m.group(1).rstrip(".")[:3].title()
            idx = next((i for i, name in enumerate(MONTHS) if name.startswith(mon)), None)
            if idx is None:
                continue
            try:
                d = date(int(m.group(3)), idx + 1, int(m.group(2)))
            except ValueError:
                continue
            if d > after:
                return d, m.group(0)
    return None


# ---- reading a page, inside hard limits --------------------------------------------------------------------------
def readable(item: dict, allowed_hosts) -> bool:
    url = item.get("url") or ""
    host = (urlsplit(url).hostname or "").lower()
    return (item.get("family") in READ_FAMILIES and url.startswith("https://") and host in allowed_hosts
            and host not in NEVER_HOSTS)


class DocReader:
    """One run's page reader. read(url) -> (body text, None) or ("", reason). Never raises."""

    def __init__(self, get_text, monotonic=time.monotonic, max_docs: int = MAX_DOCS, run_limit: float = RUN_LIMIT):
        self._get, self._mono = get_text, monotonic
        self.max_docs = max_docs
        self._end = monotonic() + run_limit
        self.calls = 0
        self.cache: dict[str, tuple[str, str | None]] = {}

    def read(self, url: str) -> tuple[str, str | None]:
        if url in self.cache:
            return self.cache[url]
        left = self._end - self._mono()
        if self.calls >= self.max_docs or left < 1.0:
            return "", "page read limit of this run reached"
        self.calls += 1
        box: dict = {}

        def work():
            try:
                box["text"] = self._get(url)
            except Exception as e:  # noqa: BLE001 - reported as a reason, never raised
                box["error"] = e

        th = threading.Thread(target=work, daemon=True)
        th.start()
        th.join(min(DOC_LIMIT, left))
        if th.is_alive():
            got = ("", "no reply in time")
        elif "error" in box:
            got = ("", f"read failed ({type(box['error']).__name__})")
        else:
            body = release_body(box.get("text") or "")
            got = (body, None) if body else ("", "no release text on the page")
        self.cache[url] = got
        return got


def ct_day(ts: float) -> date:
    return datetime.fromtimestamp(ts, timezone.utc).astimezone(CT).date()
