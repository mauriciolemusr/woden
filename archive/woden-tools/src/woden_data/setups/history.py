"""History as information (design 2.8): test each price-only setup on the last 2 years of stored daily bars.

For each name and each session the rule runs on the bars up to that session only. A flag counts as a case when
the bars hold the entry (the close of the next session) and the exit (the close `horizon` sessions after the entry).
The result is money made, side-adjusted (a put gains when the stock falls). The line informs; it never blocks a flag.

Method notes (kept in docs/v2/L8.md):
- Cases on the same name and setup closer than COOLDOWN sessions count once (the first one).
- The names are the universe of today, so the line has survivorship bias. It is information, not proof.
- "Falling market" = SPY closed below its SMA50 on the flag date.
- Rules that run partly blind (A7: no VIX9D; S1: no fundamentals; S3: one driver map) are marked `partial`.
"""

from statistics import mean, median

from .market import Market
from ..pctfmt import pct_text
from .rules import RULES, Extras, evaluate

COOLDOWN = 5
MIN_CASES_FOR_RANK = 60
MIN_WIN_FOR_RANK = 55.0
FIRST_INDEX = 210  # the rules need SMA200 and 40 more bars
PARTIAL = {
    "A7": "no VIX9D history; breadth and SPY RSI only",
    "S1": "no fundamentals; price part only",
    "S3": "crude (XLE) driver only; bank driver (10-year yield) has no stored bars",
}
NO_HISTORY = {
    "A5": "needs report dates and past report moves (no stored history)",
    "A6": "needs option IV and report dates (no stored history)",
    "A8": "needs news tags (no stored history)",
    "S2": "needs dividend history (no stored source)",
}


def _stats(rets: list[float]) -> dict:
    if not rets:
        return {"cases": 0, "winPct": None, "avgPct": None, "medianPct": None}
    return {
        "cases": len(rets),
        "winPct": round(100.0 * sum(1 for r in rets if r > 0) / len(rets), 1),
        "avgPct": round(100.0 * mean(rets), 2),
        "medianPct": round(100.0 * median(rets), 2),
    }


def run(series_by_sym: dict, market: Market, sector_of: dict[str, str | None], ids: list[str] | None = None) -> dict:
    """Return {setup id: line dict}. `series_by_sym` must hold ADJUSTED prices."""
    wanted = [r for r in RULES if r["history"] and (ids is None or r["id"] in ids)]
    want_ids = {r["id"] for r in wanted}
    cases: dict[str, list[tuple[float, bool | None, str]]] = {r["id"]: [] for r in wanted}
    first_date = last_date = None
    scanned = 0
    for sym, s in series_by_sym.items():
        x = Extras(sector_fund=sector_of.get(sym))
        last_case: dict[str, int] = {}
        for i in range(FIRST_INDEX, s.n - 2):
            if not s.ready(i):
                continue
            scanned += 1
            for flag in evaluate(s, i, market, x, ids=want_ids):
                sid = flag["setup"]
                if i - last_case.get(sid, -999) < COOLDOWN:
                    continue
                h = flag["horizon"]
                entry_i, exit_i = i + 1, i + 1 + h
                if exit_i >= s.n:
                    continue  # the bars do not reach the exit yet
                last_case[sid] = i
                ret = s.c[exit_i] / s.c[entry_i] - 1
                if flag["direction"] == "down":
                    ret = -ret
                cases[sid].append((ret, market.spy_above_sma50(s.dates[i]), s.dates[i]))
                first_date = s.dates[i] if first_date is None or s.dates[i] < first_date else first_date
                last_date = s.dates[i] if last_date is None or s.dates[i] > last_date else last_date
    lines = {}
    for r in wanted:
        rows = cases[r["id"]]
        allr = [x for x, _, _ in rows]
        falling = [x for x, up, _ in rows if up is False]
        rising = [x for x, up, _ in rows if up is True]
        stats = _stats(allr)
        lines[r["id"]] = {
            "setup": r["id"], "name": r["name"], "horizonSessions": r["horizon"], **stats, "distinctDays": len({d for _, _, d in rows}),
            "falling": _stats(falling), "rising": _stats(rising),
            "partial": PARTIAL.get(r["id"]), "firstCase": first_date, "lastCase": last_date,
        }
        lines[r["id"]]["text"] = line_text(lines[r["id"]])
    for sid, why in NO_HISTORY.items():
        if ids is None or sid in ids:
            lines[sid] = {"setup": sid, "name": next(x["name"] for x in RULES if x["id"] == sid), "cases": 0, "noHistory": why,
                          "text": f"this setup has no price-only history: {why}"}
    lines["_scan"] = {"namesScanned": len(series_by_sym), "barsEvaluated": scanned}
    return lines


def line_text(line: dict) -> str:
    if not line.get("cases"):
        return "this setup, last 2 years: 0 cases"
    text = (
        f"this setup, last 2 years: {line['cases']} cases, {line['winPct']:.0f}% made money, "
        f"average {pct_text(line['avgPct'])} in {line['horizonSessions']} sessions (on {line.get('distinctDays', '?')} different days)"
    )
    f = line.get("falling") or {}
    if f.get("cases"):
        text += f"; in a falling market {f['winPct']:.0f}% ({f['cases']} cases)"
    if line.get("partial"):
        text += f" [partial rule: {line['partial']}]"
    return text


def rank_bonus(line: dict | None) -> bool:
    """Design 2.7: 55% or more made money, on 60 cases or more."""
    return bool(line and line.get("cases", 0) >= MIN_CASES_FOR_RANK and (line.get("winPct") or 0) >= MIN_WIN_FOR_RANK)
