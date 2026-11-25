"""`market-now`: the whole market, live, in one command (design v2 section 1.1, lane v2-L2).

Blocks (each has `source` and `asOf`, or `status: MISSING` with a reason and one `MISSING:` line in `data.text`):
- indexes: SPY QQQ IWM DIA RSP SMH: last, % today vs prior close, volume pace.
- sectors: the 11 sector funds sorted by % today, 5-day and 20-day return vs SPY. Leaders and laggards.
- breadth: own basket (cached daily bars, source `bars_cache`) and Finviz all-issue counts (source `finviz_home`).
- risk: VIX9D, VIX, VIX3M and their ratios, 10-year yield, credit proxy HYG/LQD, dollar (UUP), put/call.
- drivers: oil, gold (E*TRADE funds and Yahoo futures), index futures (Yahoo).
- news: top 5 market headlines of the last 24 hours with time and source.
- calendar: economic events today and tomorrow (Central Time).

E*TRADE is the live source for prices (`drivers.live_quotes`). Yahoo is the named backup and the only source of futures.
A value that is missing prints as MISSING, never as 0. The command prints data only: it gives no verdict.
Exit 10 = a whole block is missing; the other blocks are still in the output.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta
from pathlib import Path

from .. import bardata, market, output
from ..core import Context, Result
from ..errors import ConfigError, DataError, DeadlineExceeded, UsageError
from ..sources import finviz_breadth, putcall, treasury
from ..sources._util import attempt
from .. import drivers as drv
from . import bottom_pack, econ_calendar, market_headlines

NAME = "market-now"
HELP = "Whole-market read, live: indexes, 11 sectors, breadth, risk (VIX, 10y, credit, dollar, put/call), oil/gold/futures, top news, calendar. E*TRADE live; every block has asOf + source or MISSING."
DEFAULT_TIMEOUT = 40.0

INDEXES = ["SPY", "QQQ", "IWM", "DIA", "RSP", "SMH"]
SECTORS = ["XLK", "XLF", "XLE", "XLV", "XLY", "XLP", "XLI", "XLB", "XLU", "XLRE", "XLC"]
SECTOR_NAMES = {
    "XLK": "technology", "XLF": "financials", "XLE": "energy", "XLV": "health care", "XLY": "consumer discretionary",
    "XLP": "consumer staples", "XLI": "industrials", "XLB": "materials", "XLU": "utilities", "XLRE": "real estate",
    "XLC": "communication",
}
VOL_INDEX = ["VIX9D", "VIX", "VIX3M"]
RISK_FUNDS = ["TNX", "UUP", "HYG", "LQD"]
DRIVER_FUNDS = ["USO", "GLD"]
FUTURES = {"ES=F": "S&P 500 futures", "NQ=F": "Nasdaq 100 futures", "CL=F": "crude oil futures", "GC=F": "gold futures"}
NEWS_ROWS = 5
BUDGET_TIME_SEC = 20  # the design target; blocks that start after the budget is gone are MISSING, not skipped silently


def add_arguments(parser) -> None:
    parser.add_argument("--workspace", metavar="DIR", default=None, help="the Woden workspace folder (default: the live one)")
    parser.add_argument("--refresh-breadth", type=int, default=0, metavar="N",
                        help="first fetch daily bars for up to N stale or missing basket symbols (about 2 per second; default 0 = cache only)")
    parser.add_argument("--no-bars", action="store_true", help="skip daily bars: no 5-day and 20-day sector returns")
    parser.add_argument("--json", action="store_true", help=argparse.SUPPRESS)


# ---- small helpers --------------------------------------------------------------------------------------------------


def _r(value, places=2):
    return round(value, places) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _pct(a, b):
    return (a / b - 1) * 100 if isinstance(a, (int, float)) and isinstance(b, (int, float)) and b else None


def _ok(name: str, source: str, as_of, **fields) -> dict:
    return {"name": name, "status": "ok", "source": source, "asOf": as_of, **fields}


def _gone(name: str, reason: str, source: str | None = None) -> dict:
    return {"name": name, "status": "MISSING", "source": source, "asOf": None, "reason": reason}


def _oldest(*stamps) -> str | None:
    values = [s for s in stamps if s]
    return min(values) if values else None


def _row_view(row: dict | None, extra: dict | None = None) -> dict | None:
    if not row or row.get("price") is None:
        return None
    keys = ("symbol", "price", "previousClose", "changePct", "asOf", "ageSec", "session", "stale", "source", "extended",
            "priceBasis", "regularClose")
    out = {k: row.get(k) for k in keys}
    out["noPremarketTrade"] = no_premarket_trade(row)
    out.update(extra or {})
    return out


def no_premarket_trade(row: dict) -> bool:
    """Pre-market E*TRADE row with no extended-hours trade yet: the price is the last regular close, and its % is not a move."""
    return row.get("session") == "pre" and row.get("source") == drv.ETRADE and row.get("priceBasis") != "extended"


def _fmt_time(stamp: str | None) -> str:
    if not stamp:
        return "no time"
    try:
        return datetime.fromisoformat(stamp).astimezone(output.CT).strftime("%m/%d %H:%M CT")
    except ValueError:
        return stamp


def _signed(value, places=2) -> str:
    return "MISSING" if value is None else f"{value:+.{places}f}%"


def _weekday_before(day):
    day -= timedelta(days=1)
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return day


# ---- blocks ---------------------------------------------------------------------------------------------------------


def volume_pace(row: dict, now: datetime) -> float | None:
    """Volume / (average volume x session fraction). The average is the E*TRADE `averageVolume` (a multi-month average)."""
    vol, avg, stamp = row.get("volume"), row.get("avgVolume"), row.get("asOf")
    if not vol or not avg or not stamp:
        return None
    if row.get("source") != drv.ETRADE:
        return None
    fraction, _ = bottom_pack.session_fraction(datetime.fromisoformat(stamp), now)
    return _r(vol / (avg * fraction), 2)


def indexes_block(quotes: dict, now: datetime) -> dict:
    rows = []
    for s in INDEXES:
        r = quotes.get(s)
        if r and r.get("price") is not None:
            rows.append(_row_view(r, {"volume": r.get("volume"), "avgVolume": r.get("avgVolume"), "volumePace": volume_pace(r, now)}))
    if not rows:
        return _gone("indexes", "no index quote came back")
    miss = [s for s in INDEXES if not any(x["symbol"] == s for x in rows)]
    return _ok("indexes", rows[0]["source"], _oldest(*(x["asOf"] for x in rows)), rows=rows,
               missingSymbols=miss or None, stale=any(x["stale"] for x in rows))


def _returns(ctx: Context, symbol: str, price: float | None, price_day: str | None, now: datetime) -> dict:
    """5-day and 20-day return ending at the live price, from completed daily closes."""
    got, error = attempt(bardata.load, ctx, symbol)
    if error is not None:
        return {"ret5": None, "ret20": None, "reason": error.reason}
    rows = bottom_pack.completed(got.rows, now)
    closes = [r["close"] for r in rows]
    if price is None or not rows:
        return {"ret5": None, "ret20": None, "reason": "no price or no completed bar"}
    today_done = rows[-1]["date"] == price_day  # the last completed bar is the price's own session
    out = {"barSource": got.source, "lastBar": rows[-1]["date"]}
    for n, key in ((5, "ret5"), (20, "ret20")):
        idx = -(n + 1) if today_done else -n
        out[key] = _r(_pct(price, closes[idx])) if len(closes) >= abs(idx) else None
    return out


def sectors_block(ctx: Context, quotes: dict, now: datetime, use_bars: bool, notes: list[str]) -> dict:
    spy = quotes.get("SPY")
    spy_ret = {"ret5": None, "ret20": None}
    if use_bars and spy and spy.get("price") is not None:
        spy_ret = _returns(ctx, "SPY", spy["price"], _ny_day(spy["asOf"]), now)
    rows = []
    for s in SECTORS:
        r = quotes.get(s)
        if not r or r.get("price") is None:
            continue
        extra = {"name": SECTOR_NAMES[s], "ret5": None, "ret20": None, "vsSpy5": None, "vsSpy20": None}
        if use_bars:
            if ctx.deadline.remaining() < 6:
                notes.append(f"sector bars for {s} skipped: command deadline")
            else:
                ret = _returns(ctx, s, r["price"], _ny_day(r["asOf"]), now)
                extra.update(ret5=ret["ret5"], ret20=ret["ret20"])
                extra["vsSpy5"] = _r(ret["ret5"] - spy_ret["ret5"]) if ret["ret5"] is not None and spy_ret["ret5"] is not None else None
                extra["vsSpy20"] = _r(ret["ret20"] - spy_ret["ret20"]) if ret["ret20"] is not None and spy_ret["ret20"] is not None else None
                if no_premarket_trade(r) and spy.get("priceBasis") == "extended":
                    extra["vsSpy5"] = extra["vsSpy20"] = None  # prior close vs SPY's pre-market price: two bases, no difference
                extra["barSource"] = ret.get("barSource")
        rows.append(_row_view(r, extra))
    if not rows:
        return _gone("sectors", "no sector quote came back")
    rows.sort(key=lambda x: (x["noPremarketTrade"], x["changePct"] is None, -(x["changePct"] or 0)))
    ranked = [x for x in rows if x["changePct"] is not None and not x["noPremarketTrade"]]  # a prior close is not a move
    idle = sorted(x["symbol"] for x in rows if x["noPremarketTrade"])
    return _ok("sectors", rows[0]["source"], _oldest(*(x["asOf"] for x in rows)), rows=rows,
               leaders=[x["symbol"] for x in ranked[:3]], laggards=[x["symbol"] for x in ranked[-3:][::-1]],
               spy5d=spy_ret["ret5"], spy20d=spy_ret["ret20"], noPremarketTrade=idle or None,
               rule="5d and 20d = live price vs the completed close N sessions back (daily bars, yahoo_chart); vsSpy = sector return minus SPY return, in points",
               missingSymbols=[s for s in SECTORS if not any(x["symbol"] == s for x in rows)] or None)


def _ny_day(stamp: str | None) -> str | None:
    if not stamp:
        return None
    return datetime.fromisoformat(stamp).astimezone(output.NY).date().isoformat()


def breadth_block(ctx: Context, workspace: Path, now: datetime, notes: list[str], refresh: int = 0) -> dict:
    parts = {}
    basket, problem = bottom_pack.basket_breadth(ctx, workspace / "regime" / "spdr-sector-map.json", now, refresh)
    if problem:
        parts["ownBasket"] = {"status": "MISSING", "name": "own basket (cached daily bars)", "reason": problem}
    else:
        parts["ownBasket"] = {
            "status": "ok", "name": f"own basket {basket['basket']} ({basket['used']} of {basket['size']} symbols)",
            "source": basket["source"], "asOf": basket["asOf"], "pctAbove50": basket["pctAbove50"], "pctAbove200": basket["pctAbove200"],
            "used": basket["used"], "size": basket["size"], "stale": basket["stale"],
            "lowCoverage": basket["used"] < basket["size"] * 0.8,
        }
        if parts["ownBasket"]["lowCoverage"]:
            notes.append(f"LOW COVERAGE: own basket has fresh bars for {basket['used']} of {basket['size']} symbols; do not read it as breadth "
                         "(refresh with: woden-data market-now --refresh-breadth 600, or the bottom-pack job)")
    got, error = attempt(finviz_breadth.read, ctx)
    if error is not None:
        parts["allIssues"] = {"status": "MISSING", "name": "Finviz all US issues", "reason": error.reason}
    else:
        counts, info = got
        total = counts["advancing"] + counts["declining"]
        parts["allIssues"] = {
            "status": "ok", "name": "Finviz all US issues (counts, not volume; the free page may be delayed)",
            "source": finviz_breadth.SOURCE, "asOf": output.iso_ct(info.fetched_at), **counts,
            "advRatio": _r(counts["advancing"] / total, 3) if total else None,
        }
    if all(p["status"] != "ok" for p in parts.values()):
        return _gone("breadth", "; ".join(p["reason"] for p in parts.values()))
    asof = _oldest(*(p.get("asOf") for p in parts.values() if p["status"] == "ok"))
    return _ok("breadth", ", ".join(p["source"] for p in parts.values() if p["status"] == "ok"), asof, **parts)


def risk_block(ctx: Context, quotes: dict, now: datetime, notes: list[str]) -> dict:
    vols = {}
    for s in VOL_INDEX:
        r = quotes.get(s)
        if r and r.get("price") is not None:
            vols[s] = _row_view(r)
    ratios = {}
    if "VIX" in vols and "VIX3M" in vols and vols["VIX3M"]["price"]:
        ratios["vixVix3m"] = _r(vols["VIX"]["price"] / vols["VIX3M"]["price"], 3)
        ratios["regime"] = "backwardation" if ratios["vixVix3m"] > 1 else "contango"
    if "VIX" in vols and "VIX9D" in vols and vols["VIX"]["price"]:
        ratios["vix9dVix"] = _r(vols["VIX9D"]["price"] / vols["VIX"]["price"], 3)
    missing_parts = [f"{s} (no quote)" for s in VOL_INDEX if s not in vols]

    y10 = drv.scaled(quotes.get("TNX"), drv.DRIVERS["y10"])
    ten = _row_view(y10) if y10 else None
    if ten:
        ten["unit"] = "percent"
        if ten.get("changePct") is None and ten.get("previousClose"):
            ten["changePct"] = _r(_pct(ten["price"], ten["previousClose"]))
        ten["changeBp"] = _r((ten["price"] - ten["previousClose"]) * 100, 1) if ten.get("previousClose") else None
    else:
        missing_parts.append("10-year yield (no quote)")

    treasury_row = None
    got, error = attempt(treasury.read, ctx, now.astimezone(output.NY).date(), notes)
    if error is None:
        treasury_row = {"source": treasury.SOURCE, "asOf": got["asOf"], "y2": got["y2"], "y10": got["y10"],
                        "spread10y2y": got.get("spread10y2y"), "unit": "percent", "basis": "daily par yield, prior close"}
    else:
        missing_parts.append(f"Treasury par yields ({error.reason})")

    dollar = _row_view(quotes.get("UUP"))
    if dollar is None:
        missing_parts.append("dollar UUP (no quote)")
    credit = None
    hyg, lqd = quotes.get("HYG"), quotes.get("LQD")
    if hyg and lqd and hyg.get("price") and lqd.get("price") and hyg.get("previousClose") and lqd.get("previousClose"):
        ratio, prev = hyg["price"] / lqd["price"], hyg["previousClose"] / lqd["previousClose"]
        credit = {
            "name": "credit proxy HYG/LQD (the free feed has no option-adjusted spread)", "source": hyg["source"],
            "asOf": _oldest(hyg["asOf"], lqd["asOf"]), "ratio": _r(ratio, 5), "previousRatio": _r(prev, 5),
            "changePct": _r(_pct(ratio, prev), 3), "hygChangePct": hyg.get("changePct"), "lqdChangePct": lqd.get("changePct"),
            "stale": bool(hyg.get("stale") or lqd.get("stale")),
            "read": "ratio down = credit spreads widening (risk off); up = tightening",
        }
    else:
        missing_parts.append("credit proxy HYG/LQD (no quote)")

    pc = putcall_block(ctx, now, notes)
    if not vols and not ten and not dollar and not credit:
        return _gone("risk", "; ".join(missing_parts) or "no risk quote came back")
    stamps = [v["asOf"] for v in vols.values()] + [x["asOf"] for x in (ten, dollar, credit) if x]
    sources = sorted({v["source"] for v in vols.values()} | {x["source"] for x in (ten, dollar, credit) if x})
    return _ok("risk", ", ".join(sources), _oldest(*stamps), vol=vols, volRatios=ratios, tenYear=ten,
               treasury=treasury_row, dollar=dollar, credit=credit, putCall=pc, missingParts=missing_parts or None)


def putcall_block(ctx: Context, now: datetime, notes: list[str]) -> dict:
    cboe = None
    reasons = []
    got, error = attempt(putcall.read_cboe, ctx)
    if error is None:
        cboe = got
    else:
        reasons.append(f"CBOE daily page: {error.reason}")
    chain_rows, gaps = [], []
    left = ctx.deadline.remaining() - 4
    if left >= 8:
        chain_rows, gaps = putcall.chains(putcall.CHAIN_SYMBOLS, now, min(left, 18.0))
    else:
        gaps = [{"source": putcall.CHAIN_SOURCE, "item": "SPY/QQQ put/call", "reason": "command deadline; chains not read"}]
    reasons += [f"{g['item']}: {g['reason']}" for g in gaps]
    if cboe is None and not chain_rows:
        return _gone("putCall", "; ".join(reasons) or "no put/call source answered")
    sources = [x for x, y in ((putcall.CBOE_SOURCE, cboe), (putcall.CHAIN_SOURCE, chain_rows)) if y]
    stamps = ([cboe["asOf"]] if cboe else []) + [c["asOf"] for c in chain_rows]
    return _ok("putCall", ", ".join(sources), _oldest(*stamps), cboe=cboe, chains=chain_rows or None,
               missingParts=reasons or None)


def drivers_block(quotes: dict) -> dict:
    items = {}
    for key, names in (("crude", ("USO", "CL=F")), ("gold", ("GLD", "GC=F")), ("futures", ("ES=F", "NQ=F"))):
        rows = []
        for n in names:
            r = quotes.get(n)
            if r and r.get("price") is not None:
                view = _row_view(r)
                view["label"] = FUTURES.get(n) or drv.DRIVERS[key].label
                rows.append(view)
        if rows:
            items[key] = rows
    if not items:
        return _gone("drivers", "no oil, gold or futures quote came back")
    stamps = [r["asOf"] for rows in items.values() for r in rows]
    sources = sorted({r["source"] for rows in items.values() for r in rows})
    missing_parts = [k for k in ("crude", "gold", "futures") if k not in items]
    return _ok("drivers", ", ".join(sources), _oldest(*stamps), **items, missingParts=missing_parts or None,
               note="futures come from Yahoo and can be delayed; see asOf per row")


def news_block(ctx: Context, notes: list[str]) -> dict:
    try:
        result = market_headlines.run(argparse.Namespace(limit=NEWS_ROWS, days=1, force_fallback=False), ctx)
    except (ConfigError, UsageError, DeadlineExceeded):
        raise
    except DataError as error:
        return _gone("news", error.reason)
    rows = [
        {"publishedAt": r["published_at"], "title": r["title"], "publisher": r.get("publisher"), "source": r["source"]}
        for r in result.data["rows"]
    ]
    if not rows:
        return _gone("news", "no market headline in the last 24 hours")
    fetched = max((s.get("fetchedAt") for s in result.data["sources"] if s.get("fetchedAt")), default=None)
    return _ok("news", "market-headlines (" + ", ".join(s["source"] for s in result.data["sources"] if s.get("ok")) + ")",
               fetched, rows=rows, notice=result.data.get("notice"), window="last 24 hours")


def calendar_block(ctx: Context, now: datetime, notes: list[str]) -> dict:
    today = now.astimezone(output.CT).date()
    try:
        got = econ_calendar.collect(ctx, today, today + timedelta(days=1), False)
    except ConfigError as error:
        return _gone("calendar", error.reason)
    except DataError as error:
        return _gone("calendar", error.reason)
    rows = [{"date": r["date"], "timeCt": r["time_ct"], "event": r["event"], "source": r["source"],
             "consensus": r.get("consensus")} for r in got["rows"] if today.isoformat() <= r["date"] <= (today + timedelta(days=1)).isoformat()]
    notes += [f"calendar: {m['source']}: {m['reason']}" for m in got["missing"]]
    return _ok("calendar", "econ-calendar (BLS, BEA, Fed; ForexFactory consensus)", output.iso_ct(now), rows=rows,
               window=f"{today.isoformat()} and {(today + timedelta(days=1)).isoformat()} (Central Time)",
               empty=None if rows else "no scheduled release today or tomorrow",
               sourceGaps=[f"{m['source']}: {m['reason']}" for m in got["missing"]] or None)


# ---- the today line and the text view -------------------------------------------------------------------------------


def today_line(spy: dict | None) -> str:
    """Code writes this line; Woden copies it: `SPY UP 4.7% vs Friday 11/20 close`."""
    if not spy or spy.get("price") is None or spy.get("changePct") is None:
        return "MISSING: SPY today line (no SPY quote)"
    day = _ny_day(spy["asOf"])
    if not day:
        return "MISSING: SPY today line (no quote time)"
    from datetime import date as _date
    regular = spy.get("regularClose")
    if spy.get("priceBasis") == "extended" and regular and _ny_day(regular.get("asOf")):
        prev = _date.fromisoformat(_ny_day(regular["asOf"]))  # pre-market: vs the last regular close itself
    else:
        prev = _weekday_before(_date.fromisoformat(day))
    word = "UP" if spy["changePct"] > 0 else "DOWN" if spy["changePct"] < 0 else "FLAT"
    base = f"SPY {word} {abs(spy['changePct']):.1f}% vs {prev.strftime('%A %m/%d')} close"
    if spy.get("stale"):
        base += " (STALE quote)"
    ext = spy.get("extended")
    if spy.get("priceBasis") == "extended":
        base += f" (pre-market {spy['price']:.2f} at {_fmt_time(spy['asOf'])}, {ext.get('status') if ext else 'extended'})"
    elif ext and ext.get("price") is not None:
        base += f"; extended hours {ext['price']:.2f} ({_signed(ext.get('changePct'))}, {ext.get('status')}) at {_fmt_time(ext['asOf'])}"
    return base


def _stale_tag(row: dict) -> str:
    if no_premarket_trade(row):
        return f" (no pre-market trade; last close {_fmt_time(row.get('asOf'))})"
    return " STALE" if row.get("stale") else ""


def render(blocks: dict, line: str, now: datetime, session: str, rejected: dict | None = None) -> list[str]:
    rejected = rejected or {}
    out = [f"MARKET NOW {output.iso_ct(now)} | session {session}", line]
    # a quote that failed the sanity check is MISSING with its reason, whatever block it belongs to
    out += [f"MISSING: {s}: {why}" for s, why in sorted(rejected.items())]

    def head(b, title):
        out.append("")
        if b["status"] != "ok":
            out.append(f"MISSING: {title}: {b['reason']}")
            return False
        out.append(f"{title} [{b['source']}, asOf {_fmt_time(b['asOf'])}]")
        return True

    b = blocks["indexes"]
    if head(b, "INDEXES"):
        for r in b["rows"]:
            pace = f", pace {r['volumePace']}x" if r.get("volumePace") is not None else ""
            out.append(f"  {r['symbol']} {r['price']:.2f} {_signed(r['changePct'])}{pace}{_stale_tag(r)}")
        for s in b.get("missingSymbols") or []:
            out.append(f"  MISSING: {s}" + (f": {rejected[s]}" if s in rejected else ""))
    b = blocks["sectors"]
    if head(b, "SECTORS (by % today; 5d / 20d vs SPY in points)"):
        for r in b["rows"]:
            out.append(f"  {r['symbol']} {r['name']}: {_signed(r['changePct'])}; 5d {_signed(r['vsSpy5'])} 20d {_signed(r['vsSpy20'])}{_stale_tag(r)}")
        out.append(f"  leaders {', '.join(b['leaders']) or 'none'}; laggards {', '.join(b['laggards']) or 'none'}")
        for s in b.get("missingSymbols") or []:
            if s in rejected:
                out.append(f"  MISSING: {s}: {rejected[s]}")
        if b.get("noPremarketTrade"):
            out.append(f"  no pre-market trade yet (prior close shown, not ranked): {', '.join(b['noPremarketTrade'])}")
    b = blocks["breadth"]
    if head(b, "BREADTH"):
        o, a = b["ownBasket"], b["allIssues"]
        low = " LOW COVERAGE, do not use" if o.get("lowCoverage") else ""
        out.append("  " + (f"{o['name']}{low}: {o['pctAbove50']}% above SMA50, {o['pctAbove200']}% above SMA200 [{o['source']}, {_fmt_time(o['asOf'])}]"
                           if o["status"] == "ok" else f"MISSING: own basket: {o['reason']}"))
        out.append("  " + (f"{a['name']}: advancing {a['advancing']} / declining {a['declining']}; new high {a['newHigh']} / new low {a['newLow']}; "
                           f"above SMA50 {a['aboveSma50Pct']}% [{a['source']}, {_fmt_time(a['asOf'])}]"
                           if a["status"] == "ok" else f"MISSING: Finviz all issues: {a['reason']}"))
    b = blocks["risk"]
    if head(b, "RISK"):
        v = b["vol"]
        parts = [f"{s} {v[s]['price']:.2f} (" + (f"last close {_fmt_time(v[s]['asOf'])}, {v[s]['source']}"
                                                 if v[s].get("priceBasis") == "prior session close" else _signed(v[s]["changePct"])) + ")"
                 for s in VOL_INDEX if s in v]
        out.append("  VOL " + (" | ".join(parts) if parts else "MISSING") + (
            f" | VIX/VIX3M {b['volRatios']['vixVix3m']} {b['volRatios']['regime']}" if "vixVix3m" in b["volRatios"] else ""))
        t = b["tenYear"]
        out.append("  10Y " + (f"{t['price']:.3f}% ({_signed(t['changePct'])}, {t['changeBp']:+.1f} bp) [{t['source']}, {_fmt_time(t['asOf'])}]"
                              if t and t.get("changeBp") is not None else "MISSING"))
        if b["treasury"]:
            tr = b["treasury"]
            out.append(f"  TREASURY par {tr['asOf']}: 2y {tr['y2']}% 10y {tr['y10']}% spread {tr['spread10y2y']} [{tr['source']}]")
        c = b["credit"]
        out.append("  CREDIT " + (f"HYG/LQD {c['ratio']} ({_signed(c['changePct'], 3)}) proxy [{c['source']}, {_fmt_time(c['asOf'])}]" if c else "MISSING"))
        d = b["dollar"]
        out.append("  DOLLAR " + (f"UUP {d['price']:.2f} ({_signed(d['changePct'])}) [{d['source']}, {_fmt_time(d['asOf'])}]" if d else "MISSING"))
        pc = b["putCall"]
        if pc["status"] != "ok":
            out.append(f"  MISSING: put/call: {pc['reason']}")
        else:
            if pc.get("cboe"):
                rr = pc["cboe"]["ratios"]
                out.append(f"  PUT/CALL CBOE {pc['cboe']['asOf']}: total {rr['total']} equity {rr['equity']} index {rr['index']} [{putcall.CBOE_SOURCE}]")
            for ch in pc.get("chains") or []:
                e = ch["expiries"][0] if ch["expiries"] else None
                if e:
                    out.append(f"  PUT/CALL {ch['symbol']} chain {e['expiry']}: volume {e['putCallVolume']} OI {e['putCallOpenInterest']} [{ch['source']}, {_fmt_time(ch['asOf'])}]")
            for why in pc.get("missingParts") or []:
                out.append(f"  MISSING: put/call part: {why}")
        for why in b.get("missingParts") or []:
            out.append(f"  MISSING: {why}")
    b = blocks["drivers"]
    if head(b, "DRIVERS"):
        for key in ("crude", "gold", "futures"):
            for r in b.get(key) or []:
                out.append(f"  {r['label']} {r['symbol']} {r['price']:.2f} ({_signed(r['changePct'])}) [{r['source']}, {_fmt_time(r['asOf'])}]{_stale_tag(r)}")
        for k in b.get("missingParts") or []:
            out.append(f"  MISSING: {k}")
    b = blocks["news"]
    if head(b, "NEWS (last 24 hours)"):
        for r in b["rows"]:
            out.append(f"  {_fmt_time(r['publishedAt'])} {r['title']} ({r.get('publisher') or r['source']})")
    b = blocks["calendar"]
    if head(b, "CALENDAR (today and tomorrow, CT)"):
        for r in b["rows"]:
            out.append(f"  {r['date']} {r['timeCt']} {r['event']}")
        if not b["rows"]:
            out.append("  none scheduled")
    return out


# ---- run ------------------------------------------------------------------------------------------------------------


def run(args, ctx: Context) -> Result:
    started = ctx.now()
    now = started
    workspace = Path(args.workspace or drv.DEFAULT_WORKSPACE)
    warnings: list[str] = []
    notes: list[str] = []
    etrade_names = INDEXES + SECTORS + VOL_INDEX + RISK_FUNDS + DRIVER_FUNDS
    quotes, qnotes, problems = drv.live_quotes(ctx, etrade_names, list(FUTURES), now)
    for p in problems:
        warnings.append(f"quote source problem: {p}")
    if qnotes.get("yahooBackupFor"):
        warnings.append("E*TRADE did not return " + ", ".join(qnotes["yahooBackupFor"]) + "; Yahoo (15 minutes late) gave these rows. Each row names its source.")

    blocks = {
        "indexes": indexes_block(quotes, now),
        "sectors": sectors_block(ctx, quotes, now, not args.no_bars, notes),
        "breadth": breadth_block(ctx, workspace, now, notes, args.refresh_breadth),
        "risk": risk_block(ctx, quotes, now, notes),
        "drivers": drivers_block(quotes),
        "news": news_block(ctx, notes),
        "calendar": calendar_block(ctx, now, notes),
    }
    spy = quotes.get("SPY")
    line = today_line(spy)
    session = drv.session_of(now)
    missing = [{"source": b.get("source"), "item": b["name"], "reason": b["reason"]} for b in blocks.values() if b["status"] != "ok"]
    stale = [s for s, r in quotes.items() if r.get("stale") and session == "regular"]
    if stale:
        warnings.append("STALE quotes in a regular session: " + ", ".join(sorted(stale)))
    warnings += notes
    if not any(b["status"] == "ok" for b in blocks.values()):
        raise DataError("market-now: no block could be built; " + "; ".join(m["reason"] for m in missing))
    data = {
        "asOf": output.iso_ct(now),
        "session": session,
        "todayLine": line,
        "quoteSources": qnotes,
        "blocks": [{"name": b["name"], "status": b["status"], "source": b["source"], "asOf": b["asOf"]} for b in blocks.values()],
        **blocks,
        "rejectedQuotes": qnotes.get("rejected") or {},
        "text": render(blocks, line, now, session, qnotes.get("rejected")),
    }
    elapsed = (ctx.now() - started).total_seconds()
    data["runtimeSec"] = round(elapsed, 1)
    if elapsed > BUDGET_TIME_SEC:
        warnings.append(f"runtime {elapsed:.1f}s is over the {BUDGET_TIME_SEC}s target")
    return Result(data, warnings, missing)
