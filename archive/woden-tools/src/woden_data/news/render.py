"""Alert text for news-watch, in Woden message standard v1 (fleet/pending/woden-message-standard.md).

Layout of every alert:

    **🚨 Company (TICKER) · what happened · HH:MM CT**

    One plain line: what happened and why it matters.
    $186.22 · **+2.5%**

No raw labels (Source:, Price:, Position:), no codes (halt codes, LULD, 8-K item numbers), no method notes.
The text must pass `profiles/woden/scripts/format_check.py`.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

CT = ZoneInfo("America/Chicago")

EVENT_TITLE = {
    "officer_change": "leadership change", "restatement": "restated results", "bankruptcy": "bankruptcy", "delisting": "delisting notice",
    "halt": "trading halt", "luld": "price pause", "mna": "deal news", "probe": "investigation", "guidance": "guidance change",
    "results": "results", "offering": "share offering", "restructuring": "restructuring", "fed": "Fed action",
    "tariff": "trade rules", "war": "war or attack", "president_remark": "top official remark", "futures_shock": "futures shock",
    "crude_shock": "oil shock", "yield_shock": "yield shock",
}
# what a filing is about, after "filed an SEC report on"
FILING_ABOUT = {
    "officer_change": "a leadership change", "restatement": "a restatement of past results", "bankruptcy": "a bankruptcy",
    "delisting": "a delisting notice", "mna": "a deal", "results": "quarterly results", "restructuring": "a restructuring",
    "offering": "a share offering", "probe": "an investigation", "guidance": "new guidance",
}
WHY = {
    "officer_change": "New leaders can change the plan, so the stock can move.",
    "restatement": "Past results may be wrong, which can hit the stock.",
    "bankruptcy": "Shareholders can lose most of their value.",
    "delisting": "The stock may lose its exchange listing.",
    "halt": "You cannot trade it until it resumes.",
    "luld": "It resumes by itself.",
    "mna": "A deal can reset the price.",
    "probe": "A probe can bring fines or a lower price.",
    "guidance": "New guidance resets what the market expects.",
    "results": "Results can move the price fast.",
    "offering": "New shares can dilute current holders.",
    "restructuring": "Cuts or write-downs can change earnings.",
    "fed": "Rate news moves the whole market.",
    "tariff": "Trade rules can move many stocks.",
    "war": "War news can sell off stocks and lift oil.",
    "president_remark": "A remark from a top official can move the market.",
}
SOURCE_PLAIN = {
    "sec_8k": "An SEC filing", "sec_6k": "An SEC filing", "fj": "FinancialJuice", "halts_nasdaq": "The Nasdaq halt list",
    "halts_nyse": "The NYSE halt list", "fed": "The Federal Reserve", "prn": "PR Newswire", "gnews_wire": "Google News",
}
SUB_PLAIN = {"resign": "stepping down", "reinstate": "reinstated", "appoint": "appointed"}


def ct_hm(ts: float | None) -> str:
    """`09:07 CT` (the title time). `MISSING` when there is no time."""
    return datetime.fromtimestamp(ts, timezone.utc).astimezone(CT).strftime("%H:%M") + " CT" if ts else "MISSING"


def source_plain(source: str, name_of=None) -> str:
    if source in SOURCE_PLAIN:
        return SOURCE_PLAIN[source]
    if source.startswith("wh"):
        return "The White House"
    if source.startswith("bsky:"):
        return source[5:]
    if source.startswith("newsroom:"):
        sym = source[9:]
        return f"{name_of(sym) if name_of else sym} newsroom"
    return source


def pct_text(pct: float) -> str:
    """`+2.5%`, `-1.2%`, `0.0%` (a move that rounds to zero never prints a minus sign)."""
    r = round(pct, 1)
    return "0.0%" if r == 0 else f"{r:+.1f}%"


def price_line(price: dict | None) -> str | None:
    """`$186.22 · **+2.5%**`, or None when the quote has no price or no percent (no label, no guess)."""
    if not price or price.get("price") is None or price.get("pct") is None:
        return None
    return f"${price['price']:,.2f} · **{pct_text(price['pct'])}**"


def clean_headline(title: str, limit: int = 150) -> str:
    """A news headline as one plain sentence ending in `.` (or `…` when cut).

    No bold marks, no links, no `$` amounts (a `$` price line needs a percent), the first sentence only."""
    t = re.sub(r"\*+", "", title or "")
    t = re.sub(r"https?://\S+|\b[\w-]+\.[a-z]{2,3}/\S+", "", t)  # links and short links (reut.rs/3ULP2nq)
    t = re.sub(r"^\s*(breaking|just in|update \d*|alert)\s*[:\-–!]+\s*", "", t, flags=re.I)
    t = re.sub(r"\$\s?(\d[\d,]*(?:\.\d+)?)(\s?(?:trillion|billion|million|thousand|bn|mm|[BMK])\b)?",
               lambda m: f"{m.group(1)}{m.group(2) or ''} dollars", t)
    t = re.sub(r"\s+", " ", t).strip(" .")
    m = re.search(r"(?<=[a-z0-9\)\"”’])[.!?]\s+(?=[A-Z])", t)  # the first sentence, when it is long enough to stand alone
    if m and m.start() >= 30:
        t = t[:m.start()]
    if len(t) > limit:
        return t[:limit].rsplit(" ", 1)[0].rstrip(" ,;:-") + "…"
    return t + "."


def halt_code(title: str) -> str:
    """The reason text of a halt item title: `GME trading halt T1 (GameStop Corp.)` -> `T1`."""
    m = re.search(r"trading halt\s*(.*?)\s*(?:\(|$)", title or "", re.I)
    return (m.group(1) if m else "").strip()


def halt_sentence(code: str) -> str:
    """One plain sentence for a halt. The code itself never reaches the text."""
    c = code.strip().lower()
    if re.search(r"luld|ludp|luds|volatility|^m$", c):
        return "Trading is paused for 5 minutes after a sharp price swing."
    if c in ("t1", "news pending"):
        return "Trading is halted while company news is pending."
    if c in ("t2", "news released"):
        return "Trading is halted after the company released news."
    if c in ("t12", "additional information requested") or "additional information" in c:
        return "Trading is halted while the exchange waits for more information from the company."
    if c.startswith("h") or "regulat" in c or c in ("t5", "t6", "t8"):
        return "Trading is halted by regulators."
    return "Trading is halted."


def title_line(emoji: str, label: str, what: str, ts: float | None, *tags: str) -> str:
    parts = [f"{emoji} {label}", what, *tags, ct_hm(ts)]
    return "**" + " · ".join(p for p in parts if p) + "**"


def assemble(title: str, plain: str, price: dict | None = None) -> str:
    lines = [title, "", plain]
    pl = price_line(price)
    if pl:
        lines.append(pl)
    return "\n".join(lines)


def held_note(held: dict, name: str) -> str:
    return f"You hold {held[name]}." if name in held else ""


def summary_of(text: str) -> str:
    """Wake-file summary: the title without bold marks, then the plain line."""
    lines = [ln for ln in text.splitlines() if ln.strip()]
    title = lines[0].strip("*") if lines else ""
    plain = lines[1] if len(lines) > 1 else ""
    return f"{title}. {plain}".strip()[:240]
