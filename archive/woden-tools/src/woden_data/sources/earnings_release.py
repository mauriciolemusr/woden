"""Revenue and gross margin from an 8-K exhibit 99.1 (the earnings press release).

Pure parsing, no network. `parse(html)` returns a dict, or None fields where the release does not say.
Sources, best first:
1. The income-statement table row ("Net sales  $ 2,563,053  $ 2,197,139 ...", units from the table header).
2. The prose ("Net sales ... increased 16.7 percent to $2.56 billion").
Gross margin: the release's own "Gross profit as a percentage of net sales ... 54.7 %" first; else gross profit / sales
from the table (marked `computed`). A company that reports no gross profit (banks, oil majors) gets `grossMargin: None`.
"""

import html as _html
import re

SOURCE = "sec_8k_ex99_1"

_NUM = r"([\d]{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
_FOOT = r"(?:\s+\(\d\)|\s+\d(?=\s+(?:\$|\d{1,3},\d{3})))?"  # a footnote mark: "(1)", or a lone digit before "$" / "1,234"
_REV_LABEL = r"(?:total\s+)?(?:net\s+sales|net\s+revenues?|total\s+revenues?|revenues?|sales)"
# a table row: label, optional footnote digit, then the current and the prior period amounts
REV_ROW = re.compile(rf"(?<![\w-]){_REV_LABEL}{_FOOT}\s+\$?\s*{_NUM}\s+\$?\s*{_NUM}", re.I)
GP_ROW = re.compile(rf"(?<![\w-])gross\s+(?:profit|margin){_FOOT}\s+\$?\s*{_NUM}\s+\$?\s*{_NUM}(?!\s*%)", re.I)
GM_PCT_ROW = re.compile(
    r"gross\s+(?:profit|margin)\s+(?:as\s+a\s+percent(?:age)?\s+of\s+(?:total\s+)?(?:net\s+)?(?:sales|revenues?))"
    r"\s+(\d+(?:\.\d+)?)\s*%\s+(\d+(?:\.\d+)?)\s*%", re.I)
GM_PCT_PROSE = re.compile(
    r"gross\s+(?:profit|margin)(?:\s+as\s+a\s+percent(?:age)?\s+of\s+(?:total\s+)?(?:net\s+)?(?:sales|revenues?))?"
    r"[^.%]{0,80}?\b(?:was|of|were|to)\s+(\d+(?:\.\d+)?)\s*(?:percent|%)", re.I)
REV_PROSE = re.compile(
    rf"(?<![\w-]){_REV_LABEL}[^$]{{0,120}}?\bto\s+\$\s?(\d+(?:\.\d+)?)\s+(billion|million)", re.I)
UNITS = re.compile(r"\(?\s*(?:\$\s*)?in\s+(thousands|millions|billions)\b", re.I)
SCALE = {"thousands": 1e3, "millions": 1e6, "billions": 1e9, "thousand": 1e3, "million": 1e6, "billion": 1e9}


def to_text(raw: str) -> str:
    text = re.sub(r"(?is)<(script|style).*?</\1>", " ", raw)
    text = re.sub(r"<[^>]+>", " ", text)
    text = _html.unescape(text).replace("\xa0", " ")
    return re.sub(r"\s+", " ", text).strip()


def _num(s: str) -> float:
    return float(s.replace(",", ""))


def _pct_change(now: float, before: float) -> float | None:
    return round(100.0 * (now / before - 1.0), 1) if before else None


def parse(raw: str) -> dict:
    """Return {"revenue": {...}|None, "grossMargin": {...}|None, "notes": [...]}."""
    text = to_text(raw)
    notes: list[str] = []
    out = {"revenue": None, "grossMargin": None, "notes": notes}

    units = UNITS.search(text)
    scale = SCALE[units.group(1).lower()] if units else None
    if units is None:
        notes.append("table units not found; table amounts not used")

    revenue = None
    if scale:
        for m in REV_ROW.finditer(text):
            now, before = _num(m.group(1)), _num(m.group(2))
            if now >= 1000 or scale >= 1e6:  # skip "Sales 1 2" style footnote hits
                revenue = {"amount": now * scale, "prior": before * scale, "label": m.group(0)[:40].strip(),
                           "from": "income statement table"}
                break
    if revenue is None:
        m = REV_PROSE.search(text)
        if m:
            amount = float(m.group(1)) * SCALE[m.group(2).lower()]
            revenue = {"amount": amount, "prior": None, "label": "press release text", "from": "text (rounded)"}
            notes.append("revenue read from the text, rounded; the income statement table was not parsed")
    if revenue:
        revenue["yoyPct"] = _pct_change(revenue["amount"], revenue["prior"]) if revenue["prior"] else None
        out["revenue"] = revenue
    else:
        notes.append("no revenue figure found in the release")

    gm = None
    pct_row = GM_PCT_ROW.search(text)
    if pct_row:
        gm = {"pct": float(pct_row.group(1)), "priorPct": float(pct_row.group(2)), "from": "release table (stated)"}
    else:
        prose = GM_PCT_PROSE.search(text)
        if prose:
            gm = {"pct": float(prose.group(1)), "priorPct": None, "from": "release text (stated)"}
    gp = GP_ROW.search(text) if scale else None
    gross_profit = (
        {"amount": _num(gp.group(1)) * scale, "prior": _num(gp.group(2)) * scale} if gp else None
    )
    if gm is None and gross_profit and revenue and revenue["amount"]:
        gm = {"pct": round(100.0 * gross_profit["amount"] / revenue["amount"], 1),
              "priorPct": round(100.0 * gross_profit["prior"] / revenue["prior"], 1) if revenue.get("prior") else None,
              "from": "computed: gross profit / net sales", "computed": True}
    if gm:
        gm["grossProfit"] = gross_profit["amount"] if gross_profit else None
        out["grossMargin"] = gm
    else:
        notes.append("the release states no gross profit or gross margin")
    return out
