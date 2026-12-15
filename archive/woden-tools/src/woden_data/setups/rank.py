"""Rank score (design 2.7). Code sorts the work; the score hides nothing. Higher goes first. His ask goes first of all.

Each input is a (label, points) pair kept in `scoreParts`, so the read shows why a name is where it is.
Inputs the code cannot read tonight are listed in `scoreMissing` (MISSING, not zero):
- intraday trigger confirmed today (watch sweep, lane L3b: not merged),
- unusual options flow and insider buys (no stored source).
"""

from .history import rank_bonus
from .market import DRIVER_OF, Market


def market_read(m: Market, date: str) -> dict:
    """Side of the market, from SPY against its SMA50 until the market read of lane L6 is merged."""
    st = m.spy_state(date)
    if st is None:
        return {"side": None, "source": "MISSING"}
    return {
        "side": "up" if st["aboveSma50"] else "down",
        "source": "derived: SPY close vs SMA50 (the L6 market read is not merged)",
        "spy": st,
    }


def score_flags(flags: list[dict], *, m: Market, series: dict, date: str, read: dict, sector_of: dict, ranks: list,
                history: dict, watch_held: set[str], asked: list[str], earn_sessions: dict[str, int]) -> list[dict]:
    """Add `score`, `scoreParts`, `scoreMissing`, `rank` to each flag. Return the flags best first."""
    top3 = {f for f, _ in ranks[:3]}
    bottom3 = {f for f, _ in ranks[-3:]} if len(ranks) >= 6 else set()
    by_name_dir: dict[tuple[str, str], int] = {}
    for f in flags:
        k = (f["symbol"], f["direction"])
        by_name_dir[k] = by_name_dir.get(k, 0) + 1
    asked_set = {a.upper() for a in asked}
    for f in flags:
        sym, up = f["symbol"], f["direction"] == "up"
        s = series[sym]
        i = s.index[date]
        parts = []
        if read.get("side") is not None and ((up and read["side"] == "up") or (not up and read["side"] == "down")):
            parts.append(("side fits the market read", 2))
        pct = m.rs_pct(date, m.rs_of(sym, i))
        f["rs63Pct"] = None if pct is None else round(pct, 3)
        rs = m.rs_of(sym, i)
        f["rs63"] = None if rs is None else round(rs, 4)
        if pct is not None and ((up and pct >= 0.8) or (not up and pct <= 0.2)):
            parts.append(("RS63 in the right 20%", 1))
        st = s.stretch[i]
        if st is not None:
            if -1.5 <= st <= 1.5:
                parts.append(("location: stretch within 1.5", 1))
            if (up and st >= 3) or (not up and st <= -3):
                parts.append(("location: chase (stretch past 3 in the trade direction)", -2))
        fund = sector_of.get(sym)
        f["sectorFund"] = fund
        if fund and ((up and fund in top3) or (not up and fund in bottom3)):
            parts.append(("sector in the top 3 (calls, buys) or bottom 3 (puts)", 1))
        drv = m.driver(fund, date) if fund in DRIVER_OF else None
        if drv is not None and (drv["aboveRisingSma50"] == up):
            parts.append(("driver trend agrees", 1))
        sess = earn_sessions.get(sym)
        if sess is not None and sess <= (f["horizon"] if isinstance(f["horizon"], int) else 10):
            parts.append(("catalyst with a date inside the horizon", 1))
        if rank_bonus(history.get(f["setup"])):
            parts.append(("2-year line: 55% or more made money on 60 cases or more", 1))
        if by_name_dir[(sym, f["direction"])] >= 2:
            parts.append(("2 or more setups on the name, same side", 1))
        if sym in watch_held:
            parts.append(("watchlist or held name", 1))
        f["score"] = sum(p for _, p in parts)
        f["scoreParts"] = [{"input": a, "points": b} for a, b in parts]
        f["scoreMissing"] = ["intraday trigger confirmed today", "unusual options flow", "insider buy"]
        f["asked"] = sym in asked_set
    flags.sort(key=lambda f: (not f["asked"], -f["score"], -abs(f.get("rs63") or 0), f["symbol"], f["setup"]))
    for n, f in enumerate(flags, 1):
        f["rank"] = n
    return flags
