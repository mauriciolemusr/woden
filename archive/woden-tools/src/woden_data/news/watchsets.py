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


_FUND_WORD = r"(?:ETFs?|ETNs?|ETPs?|Fund)"
# a bracketed name that holds a fund word: "(PurePlay Nvidia Ecosystem Picks & Shovels Index ETF)"
_FUND_PAREN = re.compile(r"\([^()]*\b" + _FUND_WORD + r"\b[^()]*\)")
# a run of name words right before a fund word: "GraniteShares 2x Long NVDA Daily ETF", "Nvidia-focused ETF"
_FUND_RUN = re.compile(r"(?:[A-Z0-9$][\w$&.'\-]*\s+|&\s+|[0-9.]+[xX]\s+){1,8}" + _FUND_WORD + r"\b")


# words that mark a run of capitalised words as a fund name, not a headline ("Nvidia Shares Jump As ETF Flows Surge")
_FUND_HINT = {
    "index", "daily", "bull", "bear", "2x", "3x", "leveraged", "inverse", "income", "strategy", "option", "target", "long", "short",
    "ecosystem", "picks", "weeklypay", "direxion", "proshares", "ishares", "graniteshares", "yieldmax", "roundhill", "defiance",
    "vaneck", "spdr", "invesco", "vanguard", "themes", "tidal", "amplify", "simplify", "wisdomtree", "global", "rex", "kurv", "tradr",
    "pureplay", "t-rex", "leverage",
}
# leveraged-fund names end in "Shares": "Direxion Daily NVDA Bull 2X Shares"
_FUND_SHARES = re.compile(r"(?:[A-Z0-9$][\w$&.'\-]*\s+|&\s+|[0-9.]+[xX]\s+){1,8}Shares\b")


def _is_fund_run(m: re.Match, shares: bool = False) -> str:
    run = m.group(0)
    words = run.split()
    hinted = any(w.lower().strip(".,") in _FUND_HINT or w.lower().startswith(("2x", "3x", "-1x")) for w in words[:-1])
    # a short run ("Nvidia-focused ETF") is a fund name; a long run with no fund word is a headline
    return " " if hinted or (not shares and len(words) <= 2) else run


def strip_fund_names(text: str) -> str:
    """Cut ETF / ETN / ETP / fund names out of a text, so a fund named after a company never maps to its ticker."""
    text = _FUND_PAREN.sub(" ", text)
    text = _FUND_RUN.sub(_is_fund_run, text)
    return _FUND_SHARES.sub(lambda m: _is_fund_run(m, shares=True), text)


# company names that are plain English words: the name alone in a headline is not the company (12-03 alert 35:
# "Fullcast ... Unveils AI-Native Revenue Platform Strategy" mapped to MSTR). The ticker still maps.
GENERIC_NAMES = {"strategy", "target", "block", "match", "shell", "snap", "gap", "unity", "progressive",
                 "general", "public", "global", "energy", "united", "american", "first"}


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
                if name.lower() in GENERIC_NAMES:
                    # a plain word ("Strategy"): only "Strategy Inc" / "Strategy's" / "Strategy (MSTR)" is the company
                    rx = r"(?<![A-Za-z0-9])" + re.escape(name) + r"(?:\s+(?:Inc|Corp|Incorporated)\b|['’]s\b)"
                else:
                    rx = r"(?<![A-Za-z0-9])" + re.escape(name) + r"(?![A-Za-z0-9])"
                self._rx.append((sym, re.compile(rx, re.I)))
        return self

    def tickers_in(self, item: dict) -> list[str]:
        """Watched symbols an item is about: halts and newsroom hints, SEC CIK, cashtags, (TICKER), exchange prefix, caps, names.

        A halt maps ONLY to the halted symbol (the issuer name in a halt row is never matched). A filing with a CIK maps
        ONLY by that CIK (when the CIK map is loaded).
        Fund names (ETF, ETN,
        ETP, fund) are cut out of the text first: a fund named after a company is not news about that company."""
        found: list[str] = []

        def add(sym):
            if sym and sym in self.symbols and sym not in found:
                found.append(sym)

        if item.get("halt") is not None or item.get("family") == "halt":
            add(item.get("symbol"))
            return found
        add(item.get("symbol"))
        if item.get("cik"):
            add(self.cik.get(int(item["cik"])))
        if item.get("family") == "filing" and item.get("cik") and self.cik:
            return found  # a filing belongs to its filer: "Apple Hospitality" is not Apple
        text = strip_fund_names(f"{item.get('title') or ''} {item.get('text') or ''}"[:1500])
        for m in re.finditer(r"\$([A-Z]{1,5})\b|\(([A-Z]{1,5})\)|(?:NASDAQ|NYSE|AMEX|Nasdaq|NYSE American)[:\s]+([A-Z]{1,5})\b", text):
            add(m.group(1) or m.group(2) or m.group(3))
        title = strip_fund_names(item.get("title") or "")
        for m in re.finditer(r"\b([A-Z]{3,5})\b", title):  # a plain caps word of 3 to 5 letters
            add(m.group(1))
        for sym, rx in self._rx:
            if rx.search(title):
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
