"""Which symbols the sweep pulls (design 2.3): watchlist + held + hot list + gauges + sector funds."""

import json
import re
from dataclasses import dataclass, field

from . import rules

_SYMBOL = re.compile(r"[A-Z0-9][A-Z0-9.\-]{0,11}")


@dataclass
class Universe:
    watchlist: list[str]
    held: list[str]
    hot: list[str]
    symbols: list[str]  # all, no duplicate, in pull sequence
    sector: dict[str, str | None] = field(default_factory=dict)  # stock -> sector fund
    warnings: list[str] = field(default_factory=list)

    def is_fund(self, symbol: str) -> bool:
        return symbol in rules.FUNDS

    @property
    def stocks(self) -> list[str]:
        return [s for s in self.symbols if s not in rules.FUNDS]

    def sector_names(self) -> dict[str, list[str]]:
        out: dict[str, list[str]] = {}
        for stock in self.stocks:
            fund = self.sector.get(stock)
            if fund:
                out.setdefault(fund, []).append(stock)
        return out


def _json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None


def read_watchlist(path=None) -> list[str]:
    path = path or rules.watchlist_path()
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError:
        return []
    out = []
    for line in text.splitlines():
        word = line.split("#", 1)[0].strip().upper()
        if word and _SYMBOL.fullmatch(word.split()[0]):
            out.append(word.split()[0])
    return list(dict.fromkeys(out))


def read_held() -> list[str]:
    """Held stock and option underlyings from `state/portfolio_state.json`."""
    data = _json(rules.state_dir() / "portfolio_state.json")
    if not isinstance(data, dict):
        return []
    out: list[str] = []
    for block in ("stock", "options"):
        for pos in (data.get(block) or {}).get("positions") or []:
            sym = pos.get("underlying") or pos.get("symbol")
            if isinstance(sym, str):
                out.append(sym.upper())
    return list(dict.fromkeys(out))


def read_hot() -> list[str]:
    """`state/watch_hot.json` (written by lane L8). Accepts a list or {"symbols": [...]} or {"names": [{"symbol": ..}]}."""
    data = _json(rules.hot_path())
    items = data if isinstance(data, list) else (data or {}).get("symbols") or (data or {}).get("names") or []
    out = []
    for item in items:
        sym = item.get("symbol") if isinstance(item, dict) else item
        if isinstance(sym, str) and _SYMBOL.fullmatch(sym.upper()):
            out.append(sym.upper())
    return list(dict.fromkeys(out))[:20]


def sector_map(stocks: list[str]) -> dict[str, str | None]:
    cache = (_json(rules.state_dir() / "sector_cache.json") or {}).get("symbols") or {}
    out: dict[str, str | None] = {}
    for s in stocks:
        fund = (cache.get(s) or {}).get("bucket")
        out[s] = fund if fund in rules.SECTOR_FUNDS else rules.SECTOR_FALLBACK.get(s)
    return out


def build(watchlist: list[str] | None = None, held: list[str] | None = None, hot: list[str] | None = None) -> Universe:
    warnings: list[str] = []
    wl = read_watchlist() if watchlist is None else watchlist
    if not wl:
        warnings.append("watchlist file is empty or missing")
    held = read_held() if held is None else held
    hot = read_hot() if hot is None else hot
    symbols = list(dict.fromkeys(wl + held + hot + [rules.MARKET] + list(rules.GAUGES) + list(rules.SECTOR_FUNDS)))
    stocks = [s for s in symbols if s not in rules.FUNDS]
    return Universe(wl, held, hot, symbols, sector_map(stocks), warnings)
