"""The evening-scan universe (design 2.6): about 550 names, core rebuilt each Sunday, the rest added each day.

1. Core: up to CORE_SIZE liquid stocks (price >= $10, 20-day dollar volume >= $20M, on the optionable list),
   ranked by dollar volume. ETFs and funds are left out (stocks, not ETFs). The listed-option check of the design
   (open interest 500 or more at the nearest monthly expiry) is NOT made per name: the Nasdaq Trader optionable
   list stands in for it (see docs/v2/L8.md).
2. The watchlist and each held name.
3. Names that report in the next 10 sessions with 20-day dollar volume >= $20M.
4. Movers: a 5% day move on 3x volume in the last 10 sessions (a material news tag needs news-watch: not merged).
Also builds a sector map (name -> sector fund) from the cache of Finviz sectors, else from the correlation of
daily moves (after SPY is removed) with the 11 sector funds.
"""

import json
import math
from datetime import date, timedelta
from pathlib import Path

from .market import SECTOR_FUNDS

MIN_PRICE = 10.0
MIN_DOLLAR_VOLUME = 20_000_000
CORE_SIZE = 500
MOVER_MOVE = 0.05
MOVER_VOLUME = 3.0
MOVER_SESSIONS = 10
MAX_STALE_DAYS = 10  # a name whose last stored bar is older than this is dead for the scan
SECTOR_MIN_CORR = 0.35


def read_symbols_file(path: Path) -> list[str]:
    try:
        text = Path(path).read_text(encoding="utf-8-sig")
    except OSError:
        return []
    out = []
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            out.append(line.split()[0].upper())
    return list(dict.fromkeys(out))


def held_names(state_file: Path) -> list[str]:
    """Symbols of held stock and option positions (underlying) from portfolio_state.json. Missing file = none."""
    try:
        data = json.loads(Path(state_file).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    out = []
    for block in ("stock", "options"):
        for p in (data.get(block) or {}).get("positions") or []:
            sym = p.get("underlying") or p.get("symbol")
            if isinstance(sym, str) and sym:
                out.append(sym.upper())
    return list(dict.fromkeys(out))


def liquidity(conn, since_date: str) -> dict[str, dict]:
    """symbol -> {last date, close, dollar volume (mean of close*volume, last 20 stored sessions), sessions}.
    Reads only bars on or after `since_date` (about 40 calendar days)."""
    rows: dict[str, list[tuple]] = {}
    for sym, d, c, v in sorted(conn.execute("SELECT symbol, date, close, volume FROM bars WHERE date >= ?", (since_date,))):
        if c is not None and v is not None:
            rows.setdefault(sym, []).append((d, c, v))
    out = {}
    for sym, r in rows.items():
        last = r[-20:]
        out[sym] = {
            "lastDate": last[-1][0], "close": last[-1][1], "sessions": len(last),
            "dollarVolume": sum(c * v for _, c, v in last) / len(last),
        }
    return out


def instrument_types(conn) -> dict[str, str]:
    out = {}
    for sym, meta in conn.execute("SELECT symbol, meta FROM bars_meta"):
        try:
            out[sym] = json.loads(meta).get("instrumentType") or "?"
        except ValueError:
            out[sym] = "?"
    return out


def build_core(liq: dict[str, dict], types: dict[str, str], optionable: set[str], today: str) -> dict:
    """The core list: price, dollar volume, optionable, stock (EQUITY), not dead. Top CORE_SIZE by dollar volume."""
    cutoff = (date.fromisoformat(today) - timedelta(days=MAX_STALE_DAYS)).isoformat()
    passing = [
        (s, v["dollarVolume"]) for s, v in liq.items()
        if v["close"] >= MIN_PRICE and v["dollarVolume"] >= MIN_DOLLAR_VOLUME and v["sessions"] >= 15
        and v["lastDate"] >= cutoff and s in optionable and types.get(s) == "EQUITY"
    ]
    passing.sort(key=lambda t: -t[1])
    return {
        "passing": len(passing),
        "members": [s for s, _ in passing[:CORE_SIZE]],
        "minDollarVolume": passing[min(CORE_SIZE, len(passing)) - 1][1] if passing else None,
    }


def find_movers(conn, symbols: list[str], today: str) -> list[dict]:
    """5% day move on 3x volume (volume against the mean of the 20 sessions before it) in the last 10 sessions."""
    since = (date.fromisoformat(today) - timedelta(days=70)).isoformat()
    out = []
    by: dict[str, list[tuple]] = {}
    q_all = set(symbols)
    for sym, d, c, v in sorted(conn.execute("SELECT symbol, date, close, volume FROM bars WHERE date >= ?", (since,))):
        if sym in q_all and c is not None and v is not None:
            by.setdefault(sym, []).append((d, c, v))
    for sym, r in by.items():
        for k in range(max(21, len(r) - MOVER_SESSIONS), len(r)):
            prev = r[k - 1][1]
            avg = sum(x[2] for x in r[k - 20 : k]) / 20
            if prev > 0 and avg > 0 and abs(r[k][1] / prev - 1) >= MOVER_MOVE and r[k][2] / avg >= MOVER_VOLUME:
                out.append({"symbol": sym, "date": r[k][0], "move": round(r[k][1] / prev - 1, 4), "volRatio": round(r[k][2] / avg, 2)})
    return out


def compose(core: list[str], watchlist: list[str], held: list[str], earnings: list[str], movers: list[str]) -> dict:
    """Union with the reason of each member. Sequence: held, watchlist, earnings, movers, core."""
    reasons: dict[str, list[str]] = {}
    for label, names in (("held", held), ("watchlist", watchlist), ("earnings", earnings), ("mover", movers), ("core", core)):
        for s in names:
            reasons.setdefault(s, [])
            if label not in reasons[s]:
                reasons[s].append(label)
    return reasons


def _residual(series, spy_ret: dict[str, float], n: int) -> dict[str, float]:
    """date -> stock return minus SPY return, for the last `n` sessions."""
    out = {}
    for i in range(max(1, series.n - n), series.n):
        d = series.dates[i]
        if d in spy_ret and series.c[i - 1] > 0:
            out[d] = series.c[i] / series.c[i - 1] - 1 - spy_ret[d]
    return out


def _corr(a: dict[str, float], b: dict[str, float]) -> float | None:
    keys = [k for k in a if k in b]
    if len(keys) < 60:
        return None
    xs, ys = [a[k] for k in keys], [b[k] for k in keys]
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    sxx = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    if sxx <= 0 or syy <= 0:
        return None
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / math.sqrt(sxx * syy)


def sector_map(series_by_sym, funds, spy, cached: dict[str, str], window: int = 126) -> dict[str, dict]:
    """name -> {"fund", "source"}. The Finviz cache wins; else the sector fund whose SPY-free daily moves track the
    name best (correlation at least SECTOR_MIN_CORR); else no sector (MISSING)."""
    out: dict[str, dict] = {}
    spy_ret = {spy.dates[i]: spy.c[i] / spy.c[i - 1] - 1 for i in range(1, spy.n)} if spy else {}
    fund_res = {f: _residual(s, spy_ret, window) for f, s in funds.items() if f in SECTOR_FUNDS}
    for sym, s in series_by_sym.items():
        fund = cached.get(sym)
        if fund in SECTOR_FUNDS:
            out[sym] = {"fund": fund, "source": "sector_cache"}
            continue
        best, best_r = None, SECTOR_MIN_CORR
        res = _residual(s, spy_ret, window) if spy_ret else {}
        for f, fr in fund_res.items():
            r = _corr(res, fr)
            if r is not None and r >= best_r:
                best, best_r = f, r
        out[sym] = {"fund": best, "source": "bars-corr" if best else "MISSING"}
    return out


def read_sector_cache(path: Path) -> dict[str, str]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return {s: v.get("bucket") for s, v in (data.get("symbols") or {}).items() if isinstance(v, dict)}
    except (OSError, ValueError):
        return {}
