"""Entry zone, targets and cut level for a call. Code proposes from the chart; Woden may override each value.

Chart before any level (design 3.2): the levels come from the `technicals` pull of this run, or from the L7
levels file when it holds a cut or target for the name. A level that has no chart level behind it is labelled
"ATR fallback". The cut level is a STOCK price, also for options (owner decision 3).
"""

import json
from pathlib import Path

from .util import num

MIN_CUT_ATR = 0.5  # a cut closer than this to the entry is inside the daily noise: take the next chart level
MIN_TARGET_ATR = 1.0  # a target closer than this is not worth the trade: take the next chart level
FALLBACK_CUT_ATR = 2.0
FALLBACK_TARGET_ATR = 2.0
ENTRY_BAND_ATR = 0.5
UP = ("buy", "call")


def is_up(direction: str) -> bool:
    return direction in UP


def read_levels_file(path, symbol: str):
    """The `symbols[SYM]` block of watch_levels.json, or None. A missing or odd file gives None (the chart is used)."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        block = data["symbols"][symbol]
        return {"asOf": data.get("asOf"), "source": data.get("source"), **block} if isinstance(block, dict) else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _prices(tech: dict, side: str) -> list[float]:
    rows = ((tech or {}).get("levels") or {}).get(side) or []
    return [p for p in (num(r.get("price")) for r in rows if isinstance(r, dict)) if p is not None]


def propose(direction: str, price: float, tech: dict | None, file_block: dict | None = None) -> dict:
    """-> {entry:{lo,hi,source}, targets:[{price,source}], cut:{price,source}, atr, notes:[...]}.

    Long: cut = first support at least MIN_CUT_ATR below the entry; targets = resistances above.
    Short (put): the mirror. The file block (L7) wins for `cut` and `target` when it has them.
    """
    atr = num((tech or {}).get("atr14"))
    up = is_up(direction)
    notes: list[str] = []
    above = sorted(p for p in _prices(tech, "resistance") + _prices(tech, "support") if p > price)
    below = sorted((p for p in _prices(tech, "resistance") + _prices(tech, "support") if p < price), reverse=True)
    # Entry: a short band on the near side of the live price.
    if atr:
        lo, hi = (price - ENTRY_BAND_ATR * atr, price) if up else (price, price + ENTRY_BAND_ATR * atr)
        entry = {"lo": round(lo, 2), "hi": round(hi, 2), "source": f"live price, {ENTRY_BAND_ATR} ATR band"}
    else:
        entry = {"lo": round(price, 2), "hi": round(price, 2), "source": "live price (no ATR)"}
        notes.append("ATR missing: the entry is the live price")
    ref = price
    if up:
        cuts = [p for p in below if not atr or ref - p >= MIN_CUT_ATR * atr]
        targets = [p for p in above if not atr or p - ref >= MIN_TARGET_ATR * atr][:2]
    else:
        cuts = sorted(p for p in above if not atr or p - ref >= MIN_CUT_ATR * atr)
        targets = [p for p in below if not atr or ref - p >= MIN_TARGET_ATR * atr][:2]
    cut = {"price": round(cuts[0], 2), "source": "chart level (technicals)"} if cuts else None
    tgt = [{"price": round(p, 2), "source": "chart level (technicals)"} for p in targets]
    if cut is None and atr:
        cut = {"price": round(ref - FALLBACK_CUT_ATR * atr if up else ref + FALLBACK_CUT_ATR * atr, 2), "source": f"ATR fallback ({FALLBACK_CUT_ATR} ATR; no chart level)"}
    if not tgt and atr:
        tgt = [{"price": round(ref + FALLBACK_TARGET_ATR * atr if up else ref - FALLBACK_TARGET_ATR * atr, 2), "source": f"ATR fallback ({FALLBACK_TARGET_ATR} ATR; no chart level)"}]
    if file_block:
        src = f"levels file {file_block.get('source') or ''} asOf {file_block.get('asOf')}".strip()
        if num(file_block.get("cut")) is not None:
            cut = {"price": round(num(file_block["cut"]), 2), "source": src}
        if num(file_block.get("target")) is not None:
            tgt = [{"price": round(num(file_block["target"]), 2), "source": src}] + tgt[:1]
    return {"entry": entry, "targets": tgt, "cut": cut, "atr": atr, "notes": notes}


def wrong_side(direction: str, price: float, cut, targets) -> list[str]:
    """Plain-language problems when a level sits on the wrong side of the entry (info, not a block)."""
    out = []
    up = is_up(direction)
    if cut is not None and ((cut >= price) if up else (cut <= price)):
        out.append(f"cut level {cut:g} is not {'below' if up else 'above'} the live price {price:g}")
    for t in targets:
        if (t <= price) if up else (t >= price):
            out.append(f"target {t:g} is not {'above' if up else 'below'} the live price {price:g}")
    return out
