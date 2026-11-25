"""`ticker-now SYM [--options]`: one symbol, live (design v2 sections 3.2 and 6.1, lane v2-L2).

Blocks (each has `source` and `asOf`, or `status: MISSING` with a reason and one `MISSING:` line in `data.text`):
- quote: live E*TRADE quote (Yahoo backup, 15 minutes late), % today, extended-hours price, 52-week range.
- volume: pace = volume / (avg20 daily volume x session fraction), the `bottom-pack` definition.
- levels: support and resistance from the daily chart (`technicals` levels), SMA20/50/200, each with the distance from
  the live price. Watch levels (cut, target) from `state/watch_levels.json` when that file exists.
- driver: ONE line that always prints. Energy with crude, semis with SMH, banks with the 10-year (`drivers.py`).
- news: the newest company items (`company-news`: SEC filings, Yahoo, Google News, wires).
- position: shares and options held, from `state/portfolio_state.json` (with its own age), marked at the live price.
- reportDate: next earnings date from the E*TRADE quote, days away.
- options (only with `--options`): E*TRADE chains for the nearest expiries: ATM IV, put/call, contracts near the money
  with bid, ask, spread, IV, delta, volume, open interest.

A missing value is MISSING, never 0. The command gives data only: no verdict.
Exit 10 = a whole block is missing; the other blocks are still in the output.
"""

from __future__ import annotations

import argparse
import json
from datetime import date, datetime
from pathlib import Path

from .. import bardata, cardparts, drivers as drv, etrade_bridge, output, techcalc
from ..core import Context, Result
from ..errors import ConfigError, DataError, DeadlineExceeded, UsageError
from ..sources._util import attempt
from . import bottom_pack, company_news, unusual_options

NAME = "ticker-now"
HELP = "One symbol, live: E*TRADE quote, chart levels with distance, volume pace, driver line (oil/SMH/10y), news, position, report date; --options adds contracts."
DEFAULT_TIMEOUT = 45.0
NEWS_ROWS = 5
NEWS_DAYS = 3
NEAR_STRIKES = 2  # contracts shown on each side of the money


def add_arguments(parser) -> None:
    parser.add_argument("symbol", metavar="SYM")
    parser.add_argument("--options", action="store_true", help="add E*TRADE option contract data near the money")
    parser.add_argument("--expiries", type=int, default=2, metavar="N", help="with --options: read the first N expiries (1-6, default 2)")
    parser.add_argument("--max-dte", type=int, default=None, metavar="N", help="with --options: skip expiries more than N days away")
    parser.add_argument("--workspace", metavar="DIR", default=None, help="the Woden workspace folder (default: the live one)")
    parser.add_argument("--json", action="store_true", help=argparse.SUPPRESS)


# ---- helpers --------------------------------------------------------------------------------------------------------


def _r(value, places=2):
    return round(value, places) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _pct(a, b):
    return (a / b - 1) * 100 if isinstance(a, (int, float)) and isinstance(b, (int, float)) and b else None


def _ok(name: str, source: str, as_of, **fields) -> dict:
    return {"name": name, "status": "ok", "source": source, "asOf": as_of, **fields}


def _gone(name: str, reason: str, source: str | None = None) -> dict:
    return {"name": name, "status": "MISSING", "source": source, "asOf": None, "reason": reason}


def _time(stamp: str | None) -> str:
    if not stamp:
        return "no time"
    try:
        return datetime.fromisoformat(stamp).astimezone(output.CT).strftime("%m/%d %H:%M CT")
    except ValueError:
        return stamp


def _sg(value, places=2) -> str:
    return "MISSING" if value is None else f"{value:+.{places}f}%"


def _to_ct(stamp: str | None) -> str | None:
    return output.iso_ct(datetime.fromisoformat(stamp)) if stamp else None


def _ny_day(stamp: str | None) -> str | None:
    return datetime.fromisoformat(stamp).astimezone(output.NY).date().isoformat() if stamp else None


# ---- blocks ---------------------------------------------------------------------------------------------------------


def quote_block(row: dict | None, symbol: str) -> dict:
    if not row or row.get("price") is None:
        return _gone("quote", f"no live quote for {symbol} (E*TRADE and the Yahoo backup both gave none)")
    out = {k: row.get(k) for k in ("symbol", "price", "previousClose", "changePct", "volume", "avgVolume", "high52", "low52",
                                   "session", "quoteStatus", "stale", "ageSec", "extended")}
    out["companyName"] = row.get("name")
    out["pctFrom52wHigh"] = _r(_pct(row["price"], row.get("high52")))
    out["pctFrom52wLow"] = _r(_pct(row["price"], row.get("low52")))
    return _ok("quote", row["source"], row["asOf"], **out)


def volume_block(row: dict | None, stats: dict | None, now: datetime) -> dict:
    if not row or row.get("volume") is None or not row.get("asOf"):
        return _gone("volume", "no live volume in the quote")
    avg = stats["avg20Volume"] if stats else None
    basis = "avg20 daily volume (completed sessions, yahoo_chart)"
    if not avg:
        avg, basis = row.get("avgVolume"), "E*TRADE averageVolume (the avg20 bars did not load)"
    if not avg:
        return _gone("volume", "no average volume to compare with")
    fraction, mode = bottom_pack.session_fraction(datetime.fromisoformat(row["asOf"]), now)
    return _ok("volume", row["source"], row["asOf"], cumVolume=row["volume"], avgVolume=_r(avg, 0), avgBasis=basis,
               sessionFraction=_r(fraction, 4), basis=mode, pace=_r(row["volume"] / (avg * fraction), 2),
               formula="cumulative volume / (average daily volume x session fraction); after the close the fraction is 1")


def levels_block(symbol: str, price: float | None, loaded, workspace: Path, now: datetime) -> dict:
    if loaded is None:
        return _gone("levels", "daily bars did not load")
    if price is None:
        return _gone("levels", "no live price to measure the distance from")
    try:
        tech, _warn = techcalc.compute(loaded)
    except UsageError as error:
        return _gone("levels", error.reason)

    def level(kind, item):
        return {"kind": kind, "price": item["price"], "date": item.get("date"), "touches": item.get("touches"),
                "distancePct": _r(_pct(item["price"], price)), "side": "above" if item["price"] > price else "below"}

    levels = [level("support", i) for i in tech["levels"]["support"]] + [level("resistance", i) for i in tech["levels"]["resistance"]]
    levels.sort(key=lambda x: x["price"], reverse=True)
    averages = {f"sma{n}": {"price": tech["sma"].get(str(n)), "distancePct": _r(_pct(price, tech["sma"].get(str(n))))} for n in (20, 50, 200)}
    nearest_below = next((x for x in levels if x["price"] <= price), None)
    nearest_above = next((x for x in reversed(levels) if x["price"] > price), None)
    watch = _watch_levels(workspace, symbol, price)
    return _ok("levels", "yahoo_chart (daily bars) + live price", output.iso_ct(now), basisDate=tech["basisDate"],
               basis=f"levels from the daily chart, last finished session {tech['basisDate']}; distance = level / live price - 1 (positive = level above the price)",
               livePrice=price, levels=levels, nearestBelow=nearest_below, nearestAbove=nearest_above, averages=averages,
               rsi14=tech["rsi14"], atr14=tech["atr14"], atrPct=tech["atrPct"], trend=tech["trend"]["label"], watchLevels=watch)


def _watch_levels(workspace: Path, symbol: str, price: float) -> dict | None:
    path = workspace / "state" / "watch_levels.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        entry = data["symbols"][symbol]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    out = {"source": "state/watch_levels.json", "asOf": data.get("asOf"), "trend": entry.get("trend"),
           "cut": entry.get("cut"), "target": entry.get("target")}
    out["cutDistancePct"] = _r(_pct(entry["cut"], price)) if isinstance(entry.get("cut"), (int, float)) else None
    out["targetDistancePct"] = _r(_pct(entry["target"], price)) if isinstance(entry.get("target"), (int, float)) else None
    return out


def driver_block(ctx: Context, symbol: str, row: dict | None, sector_map: dict, map_problem: str | None, now: datetime) -> dict:
    """The driver line always prints: a plan with numbers, or `MISSING: <why>`."""
    plan = drv.drivers_for(symbol, sector_map)
    if map_problem and not plan["sector"] and not plan["drivers"]:
        plan["reason"] = f"sector map: {map_problem}"
    if not plan["drivers"]:
        sector_row = None
        if plan["sector"]:
            rows, _n, _p = drv.live_quotes(ctx, [plan["sector"]], [], now)
            sector_row = rows.get(plan["sector"])
        return _ok("driver", sector_row["source"] if sector_row else "driver map", sector_row["asOf"] if sector_row else output.iso_ct(now),
                   sector=plan["sector"], industry=plan["industry"], drivers=[],
                   sectorFund=_view(sector_row), reason=plan["reason"],
                   line=_driver_line(symbol, row, plan, [], sector_row))
    etrade_names, yahoo_names = [], []
    for key, _rel in plan["drivers"]:
        d = drv.DRIVERS[key]
        if d.etrade:
            etrade_names.append(d.etrade)
        if key in ("crude", "gold") and d.yahoo:
            yahoo_names.append(d.yahoo)  # the futures line next to the fund
    if plan["sector"]:
        etrade_names.append(plan["sector"])
    rows, notes, problems = drv.live_quotes(ctx, etrade_names, yahoo_names, now)
    items = []
    for key, rel in plan["drivers"]:
        d = drv.DRIVERS[key]
        main = drv.scaled(rows.get(d.etrade), d) if d.etrade else None
        fut = rows.get(d.yahoo) if key in ("crude", "gold") and d.yahoo else None
        items.append({"key": key, "label": d.label, "relation": rel, "instrument": _view(main), "futures": _view(fut)})
    sector_row = rows.get(plan["sector"]) if plan["sector"] else None
    have = [i for i in items if i["instrument"]]
    stamps = [i["instrument"]["asOf"] for i in have if i["instrument"].get("asOf")]
    sources = sorted({i["instrument"]["source"] for i in have})
    block = _ok("driver", ", ".join(sources) or "driver map", min(stamps) if stamps else None, sector=plan["sector"], industry=plan["industry"],
               drivers=items, sectorFund=_view(sector_row), reason=plan["reason"],
               line=_driver_line(symbol, row, plan, items, sector_row))
    if not have:
        block["status"], block["reason"] = "MISSING", "driver instruments gave no quote: " + "; ".join(problems or ["not returned"])
    return block


def _view(row: dict | None) -> dict | None:
    if not row or row.get("price") is None:
        return None
    return {k: row.get(k) for k in ("symbol", "price", "changePct", "asOf", "source", "stale", "session")}


def _driver_line(symbol: str, row: dict | None, plan: dict, items: list[dict], sector_row: dict | None) -> str:
    """One plain line. Always present: when no driver is known it says MISSING and why."""
    if not plan["drivers"] and not plan["sector"]:
        return f"DRIVER: MISSING: {plan['reason']}"
    label = plan["industry"] or (plan["sector"] or "")
    parts = []
    for i in items:
        m, f = i["instrument"], i["futures"]
        if not m:
            parts.append(f"{i['label']} MISSING")
            continue
        unit = "%" if i["key"] == "y10" else ""
        text = f"{i['label']} {m['price']:.2f}{unit} {_sg(m['changePct'])} [{m['source']}, {_time(m['asOf'])}]"
        if f:
            text += f"; futures {f['symbol']} {f['price']:.2f} {_sg(f['changePct'])} [{f['source']}, {_time(f['asOf'])}]"
        if i["relation"] == "inverse":
            text += " (moves against this name)"
        parts.append(text)
    if sector_row and sector_row.get("price") is not None:
        parts.append(f"sector {plan['sector']} {_sg(sector_row['changePct'])}")
    elif plan["sector"]:
        parts.append(f"sector {plan['sector']} MISSING")
    if row and row.get("changePct") is not None:
        parts.append(f"{symbol} {_sg(row['changePct'])}")
    head = f"DRIVER ({label}): " if label else "DRIVER: "
    if not items and plan["reason"]:
        return head + "; ".join(parts) + f" | {plan['reason']}"
    return head + "; ".join(parts)


def news_block(ctx: Context, symbol: str) -> dict:
    if ctx.deadline.remaining() < 8:
        return _gone("news", "command deadline; news not read")
    args = argparse.Namespace(symbol=symbol, symbol_opt=None, days=NEWS_DAYS, limit=NEWS_ROWS, name=None, ir_feed=[], force_fallback=False)
    try:
        result = company_news.run(args, ctx)
    except (ConfigError, UsageError, DeadlineExceeded):
        raise
    except DataError as error:
        return _gone("news", error.reason)
    rows = [{"publishedAt": r.get("published_at"), "title": r.get("title"), "source": r.get("source"), "kind": r.get("kind"),
             "afterMove": r.get("after_move"), "namesCompany": r.get("title_names_company")} for r in result.data["rows"]]
    if not rows:
        return _gone("news", f"no item for {symbol} in the last {NEWS_DAYS} days")
    fetched = max((s.get("fetchedAt") for s in result.data["sources"] if s.get("fetchedAt")), default=None)
    return _ok("news", "company-news (" + ", ".join(s["source"] for s in result.data["sources"] if s.get("ok")) + ")", fetched,
               rows=rows, window=f"last {NEWS_DAYS} days", notice=result.data.get("notice"),
               sourceGaps=[f"{m.get('source')}: {m.get('reason')}" for m in result.missing] or None)


def position_block(workspace: Path, symbol: str, row: dict | None, now: datetime) -> dict:
    path = workspace / "state" / "portfolio_state.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return _gone("position", "portfolio_state.json does not exist")
    except (OSError, ValueError):
        return _gone("position", "portfolio_state.json is unreadable")
    stamp = data.get("asOf")
    try:
        moment = datetime.fromisoformat(stamp)
    except (TypeError, ValueError):
        return _gone("position", "portfolio_state.json has no asOf")
    age = max(0, int((now - moment).total_seconds()))
    stock = [p for p in (data.get("stock") or {}).get("positions", []) if str(p.get("symbol", "")).upper() == symbol]
    opts = [p for p in (data.get("options") or {}).get("positions", []) if str(p.get("underlying") or p.get("symbol", "")).upper() == symbol]
    held = {"shares": None, "options": None}
    price = row.get("price") if row else None
    if stock:
        qty = sum(p.get("quantity") or 0 for p in stock)
        held["shares"] = {"quantity": qty, "marketValueAtState": sum(p.get("marketValue") or 0 for p in stock),
                          "marketValueAtLivePrice": _r(qty * price) if price is not None else None}
    if opts:
        held["options"] = [{"symbol": p.get("symbol"), "quantity": p.get("quantity"), "marketValueAtState": p.get("marketValue")} for p in opts]
    return _ok("position", "state/portfolio_state.json", stamp, ageSec=age, stale=age > 15 * 60, accountId=data.get("accountId"),
               held=bool(stock or opts), **held, note=None if (stock or opts) else f"{symbol} is not held (per the state file)")


def report_block(ctx: Context, row: dict | None, now: datetime, symbol: str) -> dict:
    """Next report date: E*TRADE first, Nasdaq second (it also gives before open / after close). Both agree or both are shown.

    `date: None` with status ok means a source answered and has no announced date. MISSING means no source answered."""
    today = now.astimezone(output.NY).date()
    parts, errors = [], []
    if row and row.get("source") == drv.ETRADE:
        day = etrade_bridge.parse_date(row.get("nextEarningDate"))
        if day and day < today:
            errors.append(f"E*TRADE date {day.isoformat()} is in the past, so it is not the next report")
        elif day:
            parts.append({"source": drv.ETRADE, "asOf": row["asOf"], "date": day.isoformat(), "time": None})
    else:
        errors.append("E*TRADE quote not available")
    if ctx.deadline.remaining() > 6:
        found = cardparts.next_report(ctx, symbol, today)
        if found.error is not None:
            errors.append(f"Nasdaq: {found.error.reason}")
        else:
            part = found.part
            when = part.get("time") or ""
            word = "before open (BMO)" if "pre" in when.lower() or when.upper() == "BMO" else                    "after close (AMC)" if "after" in when.lower() or when.upper() == "AMC" else None
            parts.append({"source": part["source"], "asOf": _to_ct(part["asOf"]), "date": part.get("date"), "time": word,
                          "estimated": part.get("estimated"), "epsEstimate": part.get("epsEstimate"), "note": part.get("note")})
    else:
        errors.append("command deadline; Nasdaq not asked")
    answered = [p for p in parts if p["date"]]
    if not parts:
        return _gone("reportDate", "; ".join(errors) or "no source answered")
    first = answered[0] if answered else parts[0]
    day = date.fromisoformat(first["date"]) if first["date"] else None
    dates = sorted({p["date"] for p in answered})
    return _ok("reportDate", ", ".join(p["source"] for p in parts), min(p["asOf"] for p in parts if p.get("asOf")),
               date=first["date"], daysAway=(day - today).days if day else None, time=next((p["time"] for p in parts if p.get("time")), None),
               sources=parts, disagree=len(dates) > 1 or None,
               note=("report date: " + " vs ".join(dates) + " (sources disagree)") if len(dates) > 1 else
               (None if day else f"no report date announced by {', '.join(p['source'] for p in parts)}"),
               sourceGaps=errors or None)


def options_block(symbol: str, price: float | None, args, now: datetime, remaining: float) -> dict:
    if etrade_bridge.token_state() != etrade_bridge.ACTIVE:
        return _gone("options", f"E*TRADE token is {etrade_bridge.token_state()}; this tool never logs in", drv.ETRADE)
    if remaining < 8:
        return _gone("options", "command deadline; chains not read", drv.ETRADE)
    today = now.astimezone(output.NY).date()
    reply = etrade_bridge.option_chains(symbol, max(1, min(args.expiries, 6)), args.max_dte, today, max(6.0, remaining - 4))
    if not reply.expiries:
        return _gone("options", reply.reason or f"no chain for {symbol}", unusual_options.SOURCE)
    expiries = []
    stamps = []
    for chain in reply.expiries:
        summary, rows = unusual_options.expiry_block(chain, today)
        near = chain.get("nearPrice") if isinstance(chain.get("nearPrice"), (int, float)) else price
        strikes = sorted({r["strike"] for r in rows if r["strike"] is not None})
        if near is not None and strikes:
            center = min(range(len(strikes)), key=lambda i: abs(strikes[i] - near))
            keep = set(strikes[max(0, center - NEAR_STRIKES): center + NEAR_STRIKES + 1])
        else:
            keep = set()
        contracts = [
            {k: r[k] for k in ("type", "strike", "osi", "bid", "ask", "mid", "spreadPct", "ivPct", "delta", "volume", "openInterest",
                               "lastPrice", "inTheMoney", "strikeVsPricePct")}
            | {"spreadUsd": _r(r["ask"] - r["bid"], 2) if r["ask"] is not None and r["bid"] is not None else None}
            for r in rows if r["strike"] in keep
        ]
        contracts.sort(key=lambda c: (c["strike"], c["type"]))
        if summary["chainTime"]:
            stamps.append(summary["chainTime"])
        expiries.append({"expiry": summary["expiry"], "dte": summary["dte"], "expiryType": summary["expiryType"], "atm": summary["atm"],
                         "putCallVolume": summary["putCallVolumeRatio"], "callVolume": summary["callVolume"], "putVolume": summary["putVolume"],
                         "callOpenInterest": summary["callOpenInterest"], "putOpenInterest": summary["putOpenInterest"],
                         "quoteType": summary["quoteType"], "chainTime": summary["chainTime"], "nearPrice": near, "contracts": contracts})
    block = _ok("options", unusual_options.SOURCE, min(stamps) if stamps else output.iso_ct(now), expiries=expiries,
                nearest=f"{NEAR_STRIKES} strikes each side of the money", status_note=reply.reason)
    if reply.status != "ok":
        block["partial"] = reply.reason
    return block


# ---- text view ------------------------------------------------------------------------------------------------------


def render(symbol: str, blocks: dict, now: datetime) -> list[str]:
    out = [f"TICKER NOW {symbol} {output.iso_ct(now)}"]

    def head(b, title):
        if b["status"] != "ok":
            out.append(f"MISSING: {title}: {b['reason']}")
            return False
        out.append(f"{title} [{b['source']}, asOf {_time(b['asOf'])}]")
        return True

    b = blocks["quote"]
    if head(b, "QUOTE"):
        stale = " STALE" if b.get("stale") else ""
        out.append(f"  {symbol} {b['price']:.2f} {_sg(b['changePct'])} vs prior close {b['previousClose']}; session {b['session']}{stale}")
        e = b.get("extended")
        if e:
            out.append(f"  extended hours {e['price']:.2f} ({_sg(e['changePct'])}, {e['status']}) at {_time(e['asOf'])}")
        out.append(f"  52w {b['low52']} to {b['high52']}: {_sg(b['pctFrom52wHigh'])} from high, {_sg(b['pctFrom52wLow'])} from low")
    b = blocks["volume"]
    if head(b, "VOLUME"):
        out.append(f"  {b['cumVolume']:,.0f} so far; pace {b['pace']}x of avg ({b['avgBasis']}; session {b['basis']})")
    b = blocks["driver"]
    out.append(b["line"] if b["status"] == "ok" else f"MISSING: DRIVER: {b['reason']} | {b['line']}")
    b = blocks["levels"]
    if head(b, "LEVELS"):
        for lv in b["levels"]:
            out.append(f"  {lv['kind']} {lv['price']} ({_sg(lv['distancePct'])} from live {b['livePrice']}; {lv['touches']} touches, {lv['date']})")
        a = b["averages"]
        out.append("  " + " | ".join(f"{k.upper()} {v['price']} ({_sg(v['distancePct'])})" for k, v in a.items() if v["price"] is not None))
        out.append(f"  RSI14 {b['rsi14']} ATR14 {b['atr14']} ({b['atrPct']}%) trend {b['trend']}")
        if b.get("watchLevels"):
            w = b["watchLevels"]
            cut = f"{w['cut']} ({_sg(w['cutDistancePct'])})" if w["cut"] is not None else "none set"
            target = f"{w['target']} ({_sg(w['targetDistancePct'])})" if w["target"] is not None else "none set"
            out.append(f"  watch levels [{w['source']}, asOf {_time(w['asOf'])}]: cut {cut}, target {target}")
    b = blocks["position"]
    if head(b, "POSITION"):
        if not b["held"]:
            out.append(f"  {b['note']}")
        if b["shares"]:
            s = b["shares"]
            out.append(f"  shares {s['quantity']:g}: ${s['marketValueAtLivePrice']} at the live price (state file ${s['marketValueAtState']})")
        for o in b["options"] or []:
            out.append(f"  option {o['symbol']} x{o['quantity']:g}: ${o['marketValueAtState']} (state file value)")
        out.append(f"  state file age {b['ageSec'] // 60} min" + (" STALE" if b["stale"] else ""))
    b = blocks["reportDate"]
    if head(b, "REPORT DATE"):
        if b["date"]:
            out.append(f"  {b['date']} {b.get('time') or 'time not given'} ({b['daysAway']} days away)" + (f"; {b['note']}" if b.get("note") else ""))
        else:
            out.append(f"  none announced: {b['note']}")
    b = blocks["news"]
    if head(b, f"NEWS ({NEWS_DAYS} days)"):
        for r in b["rows"]:
            out.append(f"  {_time(r['publishedAt'])} {r['title']} [{r['source']}]")
    if "options" in blocks:
        b = blocks["options"]
        if head(b, "OPTIONS"):
            for e in b["expiries"]:
                atm = e["atm"] or {}
                out.append(f"  {e['expiry']} ({e['dte']} DTE) ATM IV {atm.get('meanIvPct', 'MISSING')}% put/call vol {e['putCallVolume']} [chain {_time(e['chainTime'])}]")
                for c in e["contracts"]:
                    out.append(f"    {c['type']} {c['strike']} bid {c['bid']} ask {c['ask']} spread {c['spreadUsd']} ({c['spreadPct']}%) IV {c['ivPct']}% delta {c['delta']} vol {c['volume']} OI {c['openInterest']}")
    return out


# ---- run ------------------------------------------------------------------------------------------------------------


def run(args, ctx: Context) -> Result:
    symbol = bardata.check_symbol(args.symbol)
    if not 1 <= args.expiries <= 6:
        raise UsageError("--expiries: use 1 to 6")
    started = ctx.now()
    now = started
    workspace = Path(args.workspace or drv.DEFAULT_WORKSPACE)
    warnings: list[str] = []
    yahoo_symbol = drv.YAHOO_NAME.get(symbol, symbol)
    rows, notes, problems = drv.live_quotes(ctx, [symbol], [], now)
    row = rows.get(symbol) or rows.get(yahoo_symbol)
    for p in problems:
        warnings.append(f"quote source problem: {p}")
    if row and row["source"] != drv.ETRADE:
        warnings.append(f"PRIMARY E*TRADE gave no quote; the quote comes from {row['source']} (15 minutes late)")

    loaded = None
    if ctx.deadline.remaining() > 8:
        got, error = attempt(bardata.load, ctx, symbol)
        if error is None:
            loaded = got
        else:
            warnings.append(f"daily bars: {error.reason}")
    stats = bottom_pack.bar_stats(loaded, now) if loaded else None
    sector_map, map_problem = drv.load_sector_map(workspace)
    price = row["price"] if row and row.get("price") is not None else None

    blocks = {
        "quote": quote_block(row, symbol),
        "volume": volume_block(row, stats, now),
        "driver": driver_block(ctx, symbol, row, sector_map, map_problem, now),
        "levels": levels_block(symbol, price, loaded, workspace, now),
        "news": news_block(ctx, symbol),
        "position": position_block(workspace, symbol, row, now),
        "reportDate": report_block(ctx, row, now, symbol),
    }
    if symbol in (notes.get("rejected") or {}):
        blocks["quote"]["reason"] = notes["rejected"][symbol]
    if args.options:
        blocks["options"] = options_block(symbol, price, args, now, ctx.deadline.remaining())
    if blocks["quote"]["status"] != "ok":
        raise DataError(f"ticker-now {symbol}: {blocks['quote']['reason']}")
    missing = [{"source": b.get("source"), "item": b["name"], "reason": b["reason"]} for b in blocks.values() if b["status"] != "ok"]
    if row.get("stale") and row.get("session") == "regular":
        warnings.append(f"STALE quote: {symbol} asOf {row['asOf']} in a regular session")
    data = {
        "symbol": symbol, "asOf": output.iso_ct(now), "session": row.get("session"),
        "blocks": [{"name": b["name"], "status": b["status"], "source": b["source"], "asOf": b["asOf"]} for b in blocks.values()],
        "driverLine": blocks["driver"]["line"], **blocks, "text": render(symbol, blocks, now),
    }
    data["runtimeSec"] = round((ctx.now() - started).total_seconds(), 1)
    return Result(data, warnings, missing)
