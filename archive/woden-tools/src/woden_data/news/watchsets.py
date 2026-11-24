"""Held and watchlist names, company names, SEC CIK map, and ticker matching for one item.

Files (Woden workspace; override the folder with env WODEN_WORKSPACE):
- state/portfolio_state.json: held stock and option positions.
- watchlist-etrade.txt (his E*TRADE list) and watchlist.txt: the watchlist.
- state/ticker_names.json: symbol -> short company name.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_WORKSPACE = Path(r"C:\Users\you\AppData\Local\hermes\profiles\woden\workspace")
SKIP = {"VIX"}
_SYMBOL = re.compile(r"^[A-Z][A-Z0-9.\-]{0,5}$")
_SUFFIX = re.compile(
    r"[,.]?\s+(inc|incorporated|corp|corporation|co|company|ltd|limited|plc|holdings?|group|llc|sa|nv|ag|class [a-c]|com|cmn|ordinary shares)\.?$", re.I)


# A fund or ETF name holds a company name ("PurePlay Nvidia Ecosystem ... ETF", "Direxion Daily NVDA Bull 2X Shares").
# That name is the fund, never the company. A span is a run of name-like words that ends in a fund word and holds a fund hint.
_FUND_END = {"etf", "etn", "etp", "etfs", "fund", "funds", "trust", "shares", "portfolio"}
_FUND_HINT = {
    "index", "daily", "bull", "bear", "2x", "3x", "-1x", "-2x", "leveraged", "inverse", "income", "strategy", "option", "ecosystem",
    "picks", "direxion", "proshares", "ishares", "graniteshares", "yieldmax", "roundhill", "defiance", "vaneck", "spdr", "invesco",
    "vanguard", "themes", "tidal", "amplify", "simplify", "wisdomtree", "global", "rex", "kurv", "tradr", "pureplay", "etf", "etn",
}
_WORD = re.compile(r"[A-Za-z0-9][\w&.\-+/']*|&")


def fund_spans(text: str, max_words: int = 10) -> list[tuple[int, int]]:
    """Character spans of fund or ETF names in `text` (a company name or ticker inside one is not the company)."""
    words = list(_WORD.finditer(text))
    spans: list[tuple[int, int]] = []
    for i, w in enumerate(words):
        if w.group(0).lower().rstrip(".") not in _FUND_END:
            continue
        j = i
        while j > 0 and i - j < max_words:
            prev = words[j - 1].group(0)
            gap = text[words[j - 1].end():words[j].start()]
            if gap.strip() or not (prev[0].isupper() or prev[0].isdigit() or prev == "&" or any(c.isupper() for c in prev)):
                break
            j -= 1
        hint = any(x.group(0).lower() in _FUND_HINT for x in words[j:i])
        if j < i and hint:
            spans.append((words[j].start(), w.end()))
    return spans


def workspace() -> Path:
    return Path(os.environ.get("WODEN_WORKSPACE") or DEFAULT_WORKSPACE)


def short_name(name: str) -> str:
    n = name.strip()
    for _ in range(3):
        n = _SUFFIX.sub("", n)
    return n.strip(" ,.")


@dataclass
class WatchSet:
    held: dict[str, str] = field(default_factory=dict)  # symbol -> "20 shares" / "4 option contracts"
    watch: set[str] = field(default_factory=set)
    names: dict[str, str] = field(default_factory=dict)  # symbol -> short company name
    cik: dict[int, str] = field(default_factory=dict)  # SEC CIK -> symbol
    _rx: list[tuple[str, re.Pattern]] = field(default_factory=list, repr=False)

    @property
    def symbols(self) -> set[str]:
        return set(self.held) | self.watch

    def is_watched(self, sym: str) -> bool:
        return sym in self.held or sym in self.watch

    def name_of(self, sym: str) -> str:
        return self.names.get(sym) or sym

    def label(self, sym: str) -> str:
        """Message standard: Company (TICKER)."""
        n = self.names.get(sym)
        return f"{n} ({sym})" if n and n.upper() != sym else sym

    def build(self) -> "WatchSet":
        self._rx = []
        for sym in sorted(self.symbols):
            name = self.names.get(sym)
            if name and len(name) >= 4:
                self._rx.append((sym, re.compile(r"(?<![A-Za-z0-9])" + re.escape(name) + r"(?![A-Za-z0-9])", re.I)))
        return self

    def tickers_in(self, item: dict) -> list[str]:
        """Watched symbols an item is about: halts and newsroom hints, SEC CIK, cashtags, (TICKER), exchange prefix, caps, names."""
        found: list[str] = []
        if item.get("halt") is not None:  # a halt is about the halted symbol only; the issuer name in its title is never a company
            sym = item.get("symbol")
            return [sym] if sym and sym in self.symbols else []

        def add(sym):
            if sym and sym in self.symbols and sym not in found:
                found.append(sym)

        add(item.get("symbol"))
        if item.get("cik"):
            add(self.cik.get(int(item["cik"])))
        text = f"{item.get('title') or ''} {item.get('text') or ''}"[:1500]
        for m in re.finditer(r"\$([A-Z]{1,5})\b|\(([A-Z]{1,5})\)|(?:NASDAQ|NYSE|AMEX|Nasdaq|NYSE American)[:\s]+([A-Z]{1,5})\b", text):
            add(m.group(1) or m.group(2) or m.group(3))
        title = item.get("title") or ""
        funds = fund_spans(title)  # a ticker or name inside a fund name is the fund, not the company

        def in_fund(m) -> bool:
            return any(a <= m.start() and m.end() <= b for a, b in funds)

        for m in re.finditer(r"\b([A-Z]{3,5})\b", title):  # a plain caps word of 3 to 5 letters
            if not in_fund(m):
                add(m.group(1))
        for sym, rx in self._rx:
            if any(not in_fund(m) for m in rx.finditer(title)):
                add(sym)
        return found


def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def load(ws: Path | None = None) -> WatchSet:
    ws = ws or workspace()
    out = WatchSet()
    state = _read_json(ws / "state" / "portfolio_state.json") or {}
    for p in (state.get("stock") or {}).get("positions") or []:
        if p.get("symbol"):
            out.held[p["symbol"]] = f"{p.get('quantity', '?'):g} shares" if isinstance(p.get("quantity"), (int, float)) else "shares"
    for p in (state.get("options") or {}).get("positions") or []:
        u = p.get("underlying") or p.get("symbol")
        if u:
            q = p.get("quantity")
            txt = f"{q:g} option contracts" if isinstance(q, (int, float)) else "option contracts"
            out.held[u] = f"{out.held[u]} and {txt}" if u in out.held else txt
    for fname in ("watchlist-etrade.txt", "watchlist.txt"):
        try:
            lines = (ws / fname).read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for line in lines:
            if line.lstrip().startswith("#"):
                continue
            for tok in re.split(r"[\s,]+", line.strip()):
                if _SYMBOL.match(tok) and tok not in SKIP:
                    out.watch.add(tok)
    names = _read_json(ws / "state" / "ticker_names.json") or {}
    for sym in out.symbols:
        if isinstance(names.get(sym), str):
            out.names[sym] = short_name(names[sym])
    return out.build()


def load_cik_map(ws: WatchSet, tickers_json) -> None:
    """Fill `ws.cik` (and missing names) from the SEC company_tickers.json structure. Only watched symbols are kept."""
    if not isinstance(tickers_json, dict):
        return
    for row in tickers_json.values():
        sym = (row.get("ticker") or "").upper().replace("-", "-")
        if sym in ws.symbols:
            ws.cik[int(row["cik_str"])] = sym
            ws.names.setdefault(sym, short_name(row.get("title") or sym).title())
    ws.build()
