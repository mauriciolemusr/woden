"""Newsletter builder (design 6.2): the numbers and the story picks for the morning message. Code picks, Woden writes.

Blocks: 1 overnight moves, 2 top market stories (5 to 8), 3 today (calendar), 4 earnings (today and tomorrow),
5 news on his names (24 hours, pre-market gaps of 2% or more). Block 6 (Woden's read) is Woden's. At most 30 lines.
Every number carries asOf and source; a value that could not be read prints MISSING, never 0.
"""

from __future__ import annotations

import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from . import market_data
from .engine import EVENT_WORDS, ct_hm, source_label
from .tags import TIER1
from ..pctfmt import pct_text

CT = ZoneInfo("America/Chicago")
OVERNIGHT = [
    ("ES=F", "S&P 500 futures"), ("NQ=F", "Nasdaq futures"), ("CL=F", "Crude oil"), ("GC=F", "Gold"),
    ("^TNX", "10-year yield"), ("DX-Y.NYB", "Dollar index"), ("^N225", "Nikkei"), ("^HSI", "Hang Seng"),
    ("^FTSE", "FTSE 100"), ("^GDAXI", "DAX"),
]
GAP_PCT = 2.0
MAX_LINES = 30


# ---- block 1 --------------------------------------------------------------------------------------------------
def overnight(fetcher) -> list[dict]:
    def one(pair):
        sym, label = pair
        ch = market_data.yahoo_chart(fetcher, sym, "5m", "1d")
        if not ch or not ch["points"]:
            return {"symbol": sym, "label": label, "last": "MISSING", "pct": "MISSING", "asOf": "MISSING", "source": "Yahoo"}
        t, c = ch["points"][-1]
        prev = (ch["meta"] or {}).get("chartPreviousClose")
        scale = 10.0 if sym == "^TNX" and c > 20 else 1.0
        row = {"symbol": sym, "label": label, "last": round(c / scale, 4),
               "asOf": datetime.fromtimestamp(t, timezone.utc).astimezone(CT).isoformat(timespec="seconds"),
               "source": "Yahoo (delayed ~10 min)"}
        if prev:
            if sym == "^TNX":
                row["bp"] = round((c - prev) / scale * 100, 1)
                row["pct"] = round((c - prev) / prev * 100, 2)
            else:
                row["pct"] = round((c - prev) / prev * 100, 2)
        else:
            row["pct"] = "MISSING"
        return row

    with ThreadPoolExecutor(max_workers=5) as pool:
        return list(pool.map(one, OVERNIGHT))


def _headline(c, why: str) -> str:
    t = c["title"] or ""
    return f"{t.split(' ')[0]} filed: {why}" if t[:4] in ("8-K ", "6-K ") else t


# ---- block 2 --------------------------------------------------------------------------------------------------
def pick_stories(store, watch, since: float, limit: int = 12) -> list[dict]:
    """Rank clusters in the store: market-wide tags first, then count of sources, then (later) size of the price move."""
    rows = store.db.execute(
        "SELECT c.*, (SELECT COUNT(*) FROM cluster_sources s WHERE s.cluster_id=c.id) AS n_src,"
        " (SELECT COUNT(*) FROM cluster_sources s WHERE s.cluster_id=c.id AND s.family IN ('filing','newsroom','gov','wire','halt')) AS n_primary"
        " FROM clusters c WHERE c.first_seen>=? AND c.state IN ('alerted','open','pending','expired')", (since,)).fetchall()
    scored = []
    for c in rows:
        market = c["name"] == "MARKET"
        score = (3 if market else 0) + (1 if c["event"] in TIER1 else 0) + min(c["n_src"], 5) * 0.5 + (1 if c["n_primary"] else 0)
        score += 2 if c["alerted_at"] else 0
        if not market and not watch.is_watched(c["name"]):
            score -= 1.5
        scored.append((score, c))
    scored.sort(key=lambda p: (-p[0], p[1]["first_seen"]))
    out = []
    for score, c in scored[:limit]:
        srcs = store.cluster_sources(c["id"])
        out.append({
            "headline": _headline(c, EVENT_WORDS.get(c["event"], c["event"])), "name": c["name"], "event": c["event"], "why": EVENT_WORDS.get(c["event"], c["event"]),
            "sources": [source_label(s["source"], watch) for s in srcs], "n_sources": c["n_src"],
            "time_ct": ct_hm(c["first_public"] or c["first_seen"]), "score": round(score, 1), "alerted": bool(c["alerted_at"]),
        })
    return out


# ---- block 3 and 4 --------------------------------------------------------------------------------------------
def _cli(args: list[str], timeout: float = 40.0) -> dict | None:
    try:
        done = subprocess.run([sys.executable, "-m", "woden_data.cli", *args], capture_output=True, text=True, timeout=timeout)
        return json.loads(done.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def calendar_rows(day: str) -> tuple[list[dict], str | None]:
    body = _cli(["econ-calendar", "--from", day, "--to", day])
    if not body or "data" not in body:
        return [], "MISSING: econ-calendar"
    return [{"time_ct": r.get("time_ct"), "event": r.get("event"), "source": r.get("source"),
             "consensus": r.get("consensus")} for r in body["data"].get("rows", [])], None


def earnings_rows(day: str, day2: str, watch) -> tuple[list[dict], str | None]:
    body = _cli(["earnings", "--from", day, "--to", day2], timeout=60.0)
    if not body or "data" not in body:
        return [], "MISSING: earnings"
    rows = body["data"].get("rows", [])
    mine = [r for r in rows if r["symbol"] in watch.symbols]
    rest = sorted((r for r in rows if r["symbol"] not in watch.symbols), key=lambda r: -(r.get("marketCap") or 0))[:3]
    return [{"symbol": r["symbol"], "name": r.get("name"), "date": r["date"], "time": r.get("time"),
             "mine": r["symbol"] in watch.symbols, "epsEstimate": r.get("epsEstimate", "MISSING"),
             "impliedMove": "MISSING", "source": r.get("source", "nasdaq_earnings")} for r in mine + rest], None


# ---- block 5 --------------------------------------------------------------------------------------------------
def your_names(store, watch, since: float, quotes: dict[str, dict]) -> dict:
    rows = store.db.execute(
        "SELECT * FROM items WHERE first_seen_at>=? AND tickers!='[]' AND (tags!='[]' OR family IN ('newsroom','wire'))"
        " AND dup_of IS NULL", (since,)).fetchall()
    rows = sorted(rows, key=lambda r: -r["first_seen_at"])
    by: dict[str, list[dict]] = {}
    for r in rows:
        for t in json.loads(r["tickers"]):
            if watch.is_watched(t) and len(by.setdefault(t, [])) < 2:
                by[t].append({"title": r["title"], "source": source_label(r["source"], watch),
                              "time_ct": ct_hm(r["published_at"] or r["first_seen_at"])})
    gaps = [{"symbol": s, "pct": q["pct"], "price": q["price"], "asOf": q.get("asOf"), "source": q.get("source")}
            for s, q in quotes.items() if q.get("pct") is not None and abs(q["pct"]) >= GAP_PCT]
    gaps.sort(key=lambda g: -abs(g["pct"]))
    return {"news": by, "gaps": gaps}


def build(store, watch, fetcher, now: float, include_calendar: bool = True, quote_fn=None) -> dict:
    ct = datetime.fromtimestamp(now, timezone.utc).astimezone(CT)
    gap_h = 72 if ct.weekday() == 0 else 24  # Monday covers the weekend
    since = now - gap_h * 3600
    today = ct.date().isoformat()
    tomorrow = (ct.date() + timedelta(days=1)).isoformat()
    if ct.weekday() == 4:
        tomorrow = (ct.date() + timedelta(days=3)).isoformat()
    ov = overnight(fetcher)
    stories = pick_stories(store, watch, since)
    top = stories[:8]
    cal, cal_err = calendar_rows(today) if include_calendar else ([], None)
    earn, earn_err = earnings_rows(today, tomorrow, watch) if include_calendar else ([], None)
    quotes: dict[str, dict] = {}
    if quote_fn is not None:
        quotes = quote_fn(sorted(watch.symbols)) or {}
    names = your_names(store, watch, since, quotes)
    failures = [e for e in (cal_err, earn_err) if e]
    failures += [f"MISSING: {o['symbol']}" for o in ov if o["last"] == "MISSING"]
    data = {
        "asOf": ct.isoformat(timespec="seconds"), "coversHours": gap_h, "overnight": ov, "stories": top,
        "candidates": stories, "calendar": cal, "earnings": earn, "names": names, "failures": failures,
        "wodensRead": "Woden writes this block",
    }
    data["text"] = render(data)
    return data


def _pct(v) -> str:
    return "MISSING" if v in (None, "MISSING") else pct_text(v, 2)


def render(d: dict) -> str:
    L = [f"Market newsletter, {d['asOf'][:16].replace('T', ' ')} CT (covers the last {d['coversHours']} hours)"]
    ov = {o["symbol"]: o for o in d["overnight"]}
    parts = []
    for sym, short in (("ES=F", "S&P fut"), ("NQ=F", "Nasdaq fut"), ("CL=F", "Crude"), ("GC=F", "Gold"), ("DX-Y.NYB", "Dollar")):
        o = ov.get(sym)
        if o:
            parts.append(f"{short} {_pct(o['pct'])}")
    tnx = ov.get("^TNX")
    if tnx:
        parts.append("10-yr " + (f"{tnx['last']:.2f}% ({tnx['bp']:+.0f} bp)" if isinstance(tnx["last"], float) and "bp" in tnx else "MISSING"))
    L.append("1. Overnight: " + "; ".join(parts) + ".")
    world = [f"{ov[s]['label']} {_pct(ov[s]['pct'])}" for s in ("^N225", "^HSI", "^FTSE", "^GDAXI") if s in ov]
    L.append("   World: " + "; ".join(world) + ". (Yahoo, delayed)")
    L.append("2. Top market stories:")
    if d["stories"]:
        for s in d["stories"]:
            who = "Market" if s["name"] == "MARKET" else s["name"]
            L.append(f"   - {who}: {s['headline'][:110]} [{s['sources'][0]}, {s['time_ct'][:5]} CT, {s['n_sources']} source(s)]")
    else:
        L.append("   - No stories stored in this window (MISSING: check the watcher).")
    L.append("3. Today: " + ("; ".join(f"{r['time_ct']} CT {r['event']}" for r in d["calendar"]) if d["calendar"] else "no releases listed (or MISSING)") + ".")
    if d["earnings"]:
        e = [f"{r['name'] or r['symbol']} ({r['symbol']}) {r['date'][5:]} {r['time']}" + ("*" if r["mine"] else "") for r in d["earnings"]]
        L.append("4. Earnings (* = his names; implied move MISSING): " + "; ".join(e) + ".")
    else:
        L.append("4. Earnings: none listed (or MISSING).")
    n = d["names"]
    L.append("5. Your names:")
    if n["news"]:
        for sym, rows in list(n["news"].items())[:6]:
            L.append(f"   - {sym}: {rows[0]['title'][:100]} [{rows[0]['source']}, {rows[0]['time_ct'][:5]} CT]")
    else:
        L.append("   - No stored news on his names in the window.")
    if n["gaps"]:
        L.append("   Pre-market gaps of 2% or more: " + "; ".join(f"{g['symbol']} {pct_text(g['pct'])}" for g in n["gaps"][:6]) + " (E*TRADE).")
    L.append("6. Woden's read: [Woden writes]")
    if d["failures"]:
        L.append("Gaps: " + "; ".join(d["failures"][:5]))
    return "\n".join(L[:MAX_LINES])
