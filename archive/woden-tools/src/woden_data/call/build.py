"""Build one call (design 3.1). Woden gives the judgment; code gives the numbers; a missing input is "not checked".

`build_call` never raises on a missing data input. It returns a dict with `ready` (the call has entry, target, cut level and
size: design 3.2 "no spam") and `notChecked` (one plain line per input that was not read). The result never claims a trade.
"""

import datetime as dt
import time
from dataclasses import dataclass, field

from .. import output
from . import history, inputs, levels, sizing
from . import options as opt
from .util import num, r2

DIRECTIONS = ("buy", "call", "put")
CONFIDENCE = ("high", "medium", "low")


@dataclass
class Spec:
    symbol: str
    direction: str  # buy | call | put
    horizon_days: int
    reason: str = ""
    kill_facts: list[str] = field(default_factory=list)
    confidence: str = "medium"
    confidence_reason: str = ""
    bucket: str | None = None
    account: str | None = None
    entry_lo: float | None = None
    entry_hi: float | None = None
    entry_wait: float | None = None
    targets: list[float] = field(default_factory=list)
    cut: float | None = None
    strike: float | None = None
    expiry: str | None = None
    events_plan: str = ""
    levels_file: str | None = None
    seconds: float = 30.0


def default_bucket(direction: str) -> str:
    return "options" if direction in ("call", "put") else "growth"


def _stock_price(quote, chart):
    """-> (price, source, asOf, note). `note` is a not-checked line when the live quote did not give the price."""
    if quote and quote.get("price"):
        return quote["price"], quote["source"], quote["asOf"], None
    tech = (chart or {}).get("tech") or {}
    last = num((tech.get("lastPrice") or {}).get("value"))
    if last:
        return last, f"{tech['source']} lastPrice", (tech["lastPrice"] or {}).get("time"), "price is the chart source lastPrice, not a live E*TRADE quote"
    close = num(tech.get("close"))
    if close:
        return close, "daily bars close", tech["asOf"], "price is the last daily close, not a live quote"
    return None, None, None, "price (no quote and no chart)"


def _limit_mid(quote, price):
    bid, ask = (quote or {}).get("bid"), (quote or {}).get("ask")
    if bid and ask and ask >= bid:
        return round((bid + ask) / 2, 2), None
    return price, ("bid and ask (the limit uses the last price)" if price else None)


def _timed(timings: dict, name: str, fn, *args):
    start = time.perf_counter()
    try:
        return fn(*args)
    finally:
        timings[name] = round(time.perf_counter() - start, 2)


def build_call(ctx, spec: Spec, now: dt.datetime) -> dict:
    today = now.astimezone(output.CT).date()
    horizon_end = today + dt.timedelta(days=spec.horizon_days)
    up = levels.is_up(spec.direction)
    bucket = spec.bucket or default_bucket(spec.direction)
    nc: list[str] = []  # not checked
    timings: dict[str, float] = {}  # seconds per input (the scale check reads this)

    quote, why = _timed(timings, "quote", inputs.read_quote, spec.symbol, spec.seconds, now)
    if why:
        nc.append(f"live quote: {why}")
    chart, why = _timed(timings, "chart", inputs.read_chart, ctx, spec.symbol)
    if why:
        nc.append(why)
    price, price_source, price_asof, price_note = _stock_price(quote, chart)
    if price_note:
        nc.append(price_note)
    tech = (chart or {}).get("tech")

    account, why = _timed(timings, "account", inputs.read_account, spec.account, spec.seconds)
    if account is None:
        stored, why2 = inputs.read_account_file()
        if stored:
            account = stored
            nc.append(f"live balance ({why}); account figures come from the stored file, asOf {stored['asOf']}")
        else:
            nc.append(f"account value and settled cash ({why}; {why2})")
    elif account.get("optionRoomProblem"):
        nc.append(account["optionRoomProblem"])

    file_block = levels.read_levels_file(spec.levels_file, spec.symbol) if spec.levels_file else None
    if price:
        prop = levels.propose(spec.direction, price, tech, file_block)
    else:
        prop = {"entry": None, "targets": [], "cut": None, "atr": None, "notes": []}
    nc.extend(prop["notes"])

    # Entry, targets, cut: Woden's value wins over the code proposal.
    if spec.entry_wait is not None:
        entry = {"waitFor": spec.entry_wait, "source": "Woden: wait for this level"}
    elif spec.entry_lo is not None or spec.entry_hi is not None:
        lo = spec.entry_lo if spec.entry_lo is not None else spec.entry_hi
        hi = spec.entry_hi if spec.entry_hi is not None else spec.entry_lo
        entry = {"lo": min(lo, hi), "hi": max(lo, hi), "source": "Woden"}
    else:
        entry = prop["entry"]
    targets = [{"price": t, "source": "Woden"} for t in spec.targets] or prop["targets"]
    cut = {"price": spec.cut, "source": "Woden"} if spec.cut is not None else prop["cut"]
    if entry is None:
        nc.append("entry (no price)")
    if cut is None:
        nc.append("cut level (no chart level and no ATR)")
    if not targets:
        nc.append("target (no chart level and no ATR)")

    limit, why = _limit_mid(quote, price)
    if why:
        nc.append(why)
    ref = None  # the stock price the size math starts from
    if entry and "waitFor" in entry:
        ref = entry["waitFor"]
    elif entry:
        ref = min(max(limit, entry["lo"]), entry["hi"]) if limit else entry["hi"]
    cut_p = cut["price"] if cut else None
    tgt_p = [t["price"] for t in targets]
    problems = levels.wrong_side(spec.direction, ref, cut_p, tgt_p) if ref else []
    rr = None
    if ref and cut_p and tgt_p and abs(ref - cut_p) > 0:
        rr = r2(abs(tgt_p[0] - ref) / abs(ref - cut_p))

    realized = history.realized_vol((chart or {}).get("closes") or [])
    acct = account or {}
    chain_rows: list = []
    if spec.direction == "buy":
        size = sizing.share_size(bucket, ref, cut_p, acct.get("accountValue"), acct.get("settledCash")) if ref else None
        vehicle = {"kind": "shares", "limit": limit}
    else:
        right = spec.direction.upper()
        rows, why = _timed(timings, "chain", inputs.read_chain, spec.symbol, right, spec.horizon_days, today, spec.expiry, spec.seconds)
        if why:
            nc.append(f"option chain: {why}")
        chosen, near, pick_why = (None, [], "")
        chain_rows = rows or []
        if rows:
            chosen, near, pick_why = opt.pick(rows, spec.strike, spec.expiry)
            if chosen is None:
                nc.append(f"option contract: {pick_why}")
        if chosen:
            vehicle = {"kind": "option", **opt.details(chosen, ref or price, spec.horizon_days, realized, tgt_p[0] if tgt_p else None, cut_p, today),
                       "pickedBy": pick_why,
                       "alternatives": [{k: n[k] for k in ("expiry", "strike", "mid", "delta", "spreadPct")} for n in near]}
            vehicle["limit"] = chosen["mid"]
            size = sizing.option_size(chosen["mid"], vehicle.get("modelValueAtCut"), acct.get("accountValue"), acct.get("optionRoom"))
        else:
            size = sizing.option_size(None, None, acct.get("accountValue"), None)
            vehicle = {"kind": "option", "right": right}
    if size:
        nc.extend(f"size: {x}" for x in size.get("notChecked", []))
    else:
        nc.append("size (no entry price)")

    events = _timed(timings, "events", _events, ctx, quote, vehicle, today, horizon_end, spec, nc)
    if chart:
        line = history.two_year_line(chart["rows"], up, spec.horizon_days)
    else:
        line = {"text": "not checked: 2-year line (no daily bars)"}
    if line["text"].startswith("not checked"):
        nc.append(line["text"].removeprefix("not checked: "))

    afford = _affordable(size, acct)
    if afford:
        problems.append(afford)
    sized = bool(size) and (size.get("qty") is not None or size.get("contracts") is not None)
    missing = [name for name, ok in (("entry", entry), ("target", targets), ("cut level", cut), ("size", sized),
                                     ("reason", spec.reason), ("kill facts", spec.kill_facts)) if not ok]
    return {
        "v": 1, "callId": f"{now.astimezone(output.CT):%Y%m%dT%H%M%S}-{spec.symbol}-{spec.direction}", "madeAt": output.iso_ct(now),
        "symbol": spec.symbol, "name": (quote or {}).get("name"), "direction": spec.direction, "bucket": bucket,
        "horizonDays": spec.horizon_days, "horizonEnd": horizon_end.isoformat(),
        "confidence": {"level": spec.confidence, "reason": spec.confidence_reason}, "reason": spec.reason, "killFacts": spec.kill_facts,
        "price": {"value": price if price is not None else "MISSING", "source": price_source or "MISSING", "asOf": price_asof or "MISSING",
                  "session": (quote or {}).get("session")},
        "entry": entry, "limit": limit, "targets": targets, "cut": cut, "riskReward": rr, "levelProblems": problems,
        "chart": _chart_facts(tech), "size": size, "vehicle": vehicle, "events": events, "history": line,
        "account": _account_facts(account), "timings": timings,
        "scale": {"barRows": len((chart or {}).get("rows") or []), "chainRows": len(chain_rows), "chainRequests": getattr(chain_rows, "requests", 0),
                  "quoteRequests": (quote or {}).get("requests", 0), "symbols": 1}, "notChecked": nc, "missingForCall": missing, "ready": not missing and not problems, "placed": False,
    }


def _affordable(size, acct):
    """Cash account: only settled cash pays. A cost above it makes the call not ready (the other guides never block)."""
    cash = acct.get("settledCash")
    cost = (size or {}).get("premium") if (size or {}).get("contracts") is not None else (size or {}).get("dollars")
    if cash is not None and cost is not None and cost > cash:
        return f"cost {r2(cost)} is above the settled cash {r2(cash)}: the buy cannot be paid"
    return None


def _chart_facts(tech):
    if not tech:
        return None
    price = tech["close"]
    sma20, atr = (tech.get("sma") or {}).get("20"), tech.get("atr14")
    return {"asOf": tech["asOf"], "source": tech["source"], "close": price, "trend": (tech.get("trend") or {}).get("label"),
            "sma": tech.get("sma"), "rsi14": tech.get("rsi14"), "atr14": atr,
            "stretchAtr": r2((price - sma20) / atr) if sma20 and atr else None,
            "range52w": {"high": tech["range52w"]["high"], "low": tech["range52w"]["low"]}, "volumeRatio": (tech.get("volume") or {}).get("ratio")}


def _account_facts(a):
    if not a:
        return None
    return {k: a.get(k) for k in ("accountValue", "settledCash", "optionLevel", "optionRoom", "asOf", "source")}


def _events(ctx, quote, vehicle, today, horizon_end, spec, nc):
    expiry = dt.date.fromisoformat(vehicle["expiry"]) if vehicle and vehicle.get("expiry") else None
    end = max(horizon_end, expiry) if expiry else horizon_end
    rows, why = inputs.read_events(ctx, today, end)
    if why:
        nc.append(f"economic calendar: {why}")
    earn = (quote or {}).get("nextEarningDate")
    report_src, report_asof = "E*TRADE quotes", (quote or {}).get("asOf")
    if earn is None:
        found, why = inputs.read_report_date(spec.symbol, today)
        if found:
            earn, report_src, report_asof = found["date"], found["source"], found["asOf"]
        else:
            nc.append(f"report date (E*TRADE gave none; {why})" if quote else f"report date (no live quote; {why})")
    ev = {"window": f"{today.isoformat()} to {end.isoformat()}", "macro": rows or [], "plan": spec.events_plan or None}
    if earn:
        where = "after the window"
        if today <= earn <= horizon_end:
            where = "inside the hold"
        elif expiry and today <= earn <= expiry:
            where = "after the horizon, before expiry"
        elif earn < today:
            where = "date is in the past (stale)"
        ev["report"] = {"date": earn.isoformat(), "daysAway": (earn - today).days, "where": where, "source": report_src, "asOf": report_asof}
        if where != "after the window":
            nc.append("implied move vs the last 8 report moves (L8 earnings block is not live)")
    inside = bool(rows) or bool(earn and today <= earn <= end)
    if inside and not spec.events_plan:
        nc.append("plan for each event (Woden gives it)")
    return ev


def dry_run_ticket(call: dict) -> dict:
    """Dry run: the trade the call would send. NOTHING is sent: no broker call of any kind."""
    size = call.get("size") or {}
    veh = call.get("vehicle") or {}
    base = {"symbol": call["symbol"], "placed": False, "sent": False,
            "note": "DRY RUN: this ticket goes nowhere; Mauricio approves every opening trade"}
    if call["direction"] == "buy":
        return {**base, "type": "EQ", "action": "BUY", "qty": size.get("qty"), "priceType": "LIMIT", "limit": veh.get("limit"), "tif": "DAY"}
    return {**base, "type": "OPTN", "action": "BUY_OPEN", "right": call["direction"].upper(), "expiry": veh.get("expiry"),
            "strike": veh.get("strike"), "qty": size.get("contracts"), "priceType": "LIMIT", "limit": veh.get("limit"), "tif": "DAY"}
