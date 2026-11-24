"""Daily base values and levels of each name (design 2.3 "Levels file").

Sources:
1. `state/watch_levels.json` (lane L7 contract): support, resistance, gaps, cut, target. L7 also writes `atr` and `ref`
   {prior_high, prior_low, prior_close, high20, low20, high55, low55, high52w, low52w, sma20, sma50, sma200, avg_vol20}.
   Optional keys that T2 reads: `wait_for`, `entry` {lo, hi}, `side`.
2. The fallback: the same numbers the `technicals` command gives (`techcalc.compute` on the daily bars), kept in the table `base`
   once a day by `watch-sweep --task build-base`. A sweep never fetches bars: it must end in under 10 s.
"""

import json

from .. import techcalc
from . import rules


def _r(v, n=4):
    return None if v is None else round(v, n)


def from_loaded(loaded) -> dict:
    """Base values from `bardata.Loaded` bars. Raises what `techcalc.compute` raises (no finished bar)."""
    data, warnings = techcalc.compute(loaded)
    rows = loaded.rows[:-1] if loaded.partial else loaded.rows
    highs, lows = [r["high"] for r in rows], [r["low"] for r in rows]

    def hi(n):
        return _r(max(highs[-n:])) if len(highs) >= n else None

    def lo(n):
        return _r(min(lows[-n:])) if len(lows) >= n else None

    gaps = []
    start = max(1, len(rows) - 20)
    for i in range(start, len(rows)):
        up = rows[i]["low"] > rows[i - 1]["high"]
        down = rows[i]["high"] < rows[i - 1]["low"]
        if not (up or down):
            continue
        g_lo, g_hi = (rows[i - 1]["high"], rows[i]["low"]) if up else (rows[i]["high"], rows[i - 1]["low"])
        later = rows[i + 1 :]
        filled = any(r["low"] <= g_lo for r in later) if up else any(r["high"] >= g_hi for r in later)
        if not filled:
            gaps.append({"lo": _r(g_lo), "hi": _r(g_hi), "date": rows[i]["date"], "dir": "up" if up else "down"})
    last = rows[-1]
    return {
        "symbol": loaded.symbol, "asOfDate": data["asOf"], "source": f"technicals ({loaded.source} daily bars, last finished session)",
        "close": _r(last["close"]), "pdh": _r(last["high"]), "pdl": _r(last["low"]),
        "hi20": hi(20), "lo20": lo(20), "hi55": hi(55), "lo55": lo(55),
        "hi52": data["range52w"]["high"], "lo52": data["range52w"]["low"],
        "sma20": data["sma"]["20"], "sma50": data["sma"]["50"], "sma200": data["sma"]["200"],
        "atr": data["atr14"], "atrPct": data["atrPct"], "avgVol20": data["volume"]["avg20"], "gaps": gaps,
    }


def build(loader, symbols: list[str], remaining=lambda: 1e9) -> tuple[dict[str, dict], dict[str, str]]:
    """Base values of each symbol. `loader(symbol)` returns a `Loaded`. Returns ({symbol: base}, {symbol: failure reason})."""
    good: dict[str, dict] = {}
    failed: dict[str, str] = {}
    for sym in symbols:
        if remaining() < 3:
            failed[sym] = "time budget used"
            continue
        try:
            good[sym] = from_loaded(loader(sym))
        except Exception as error:  # a source failure of one name must not stop the others
            failed[sym] = f"{type(error).__name__}: {getattr(error, 'reason', None) or error}"[:120]
    return good, failed


def read_levels_file() -> tuple[dict, str | None]:
    """({symbol: entry}, asOf) of `state/watch_levels.json`; ({}, None) when missing or unreadable."""
    try:
        data = json.loads(rules.levels_path().read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}, None
    if not isinstance(data, dict) or not isinstance(data.get("symbols"), dict):
        return {}, None
    return data["symbols"], data.get("asOf")


def _num(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 else None


FILE_KEYS = {"prior_high": "pdh", "prior_low": "pdl", "prior_close": "close", "high20": "hi20", "low20": "lo20", "high55": "hi55",
             "low55": "lo55", "high52w": "hi52", "low52w": "lo52", "sma20": "sma20", "sma50": "sma50", "sma200": "sma200",
             "avg_vol20": "avgVol20", "avg_volume_20": "avgVol20", "atr": "atr"}


def effective(base: dict | None, entry: dict | None) -> dict:
    """Base values with the numbers of the levels file laid over them. The file keeps them at the top or in `ref`."""
    out = dict(base or {})
    out.setdefault("gaps", [])
    if not entry:
        out["levelsSource"] = "technicals" if base else "none"
        return out
    ref = entry.get("ref") if isinstance(entry.get("ref"), dict) else {}
    used = False
    for key, name in FILE_KEYS.items():
        v = _num(entry.get(key)) or _num(ref.get(key))
        if v:
            out[name], used = v, True
    if isinstance(entry.get("asOf"), str) and used:
        out["asOfDate"] = entry["asOf"][:10]
    out["levelsSource"] = ("watch_levels.json" + (" + technicals" if base else "")) if used or entry.get("support") or entry.get("resistance") else "technicals"
    return out


def level_list(eff: dict, entry: dict | None) -> list[dict]:
    """[{key, price, label}] for T1: base levels, then the support, resistance and gap edges of the levels file."""
    out: list[dict] = []
    for key, label in (("pdh", "prior-day high"), ("pdl", "prior-day low"), ("hi20", "20-day high"), ("lo20", "20-day low"),
                       ("hi55", "55-day high"), ("lo55", "55-day low"), ("hi52", "52-week high"), ("lo52", "52-week low"),
                       ("sma50", "SMA50"), ("sma200", "SMA200")):
        if _num(eff.get(key)):
            out.append({"key": key, "price": eff[key], "label": label})
    gaps = list(eff.get("gaps") or [])
    gaps += [g for g in (entry or {}).get("gaps") or [] if isinstance(g, dict)]
    for g in gaps:
        for edge in ("lo", "hi"):
            if _num(g.get(edge)):
                out.append({"key": f"gap:{g[edge]:g}", "price": g[edge], "label": "gap edge"})
    for side, name in (("support", "support"), ("resistance", "resistance")):
        for p in (entry or {}).get(side) or []:
            if _num(p):
                out.append({"key": f"L7:{name[0]}:{p:g}", "price": float(p), "label": f"{name} level"})
    seen, unique = set(), []
    for lv in out:
        if lv["key"] not in seen:
            seen.add(lv["key"])
            unique.append(lv)
    return unique
