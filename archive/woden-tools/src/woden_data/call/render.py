"""The call as plain lines (design 3.1). One line per row of the table. Code numbers only; Woden words the final message."""

from .util import pct, usd

LABEL = {"buy": "Buy shares of", "call": "Buy a call on", "put": "Buy a put on"}


def _name(call: dict) -> str:
    if call.get("name") and call["name"].upper() != call["symbol"]:
        return f"{call['name']} ({call['symbol']})"
    return call["symbol"] if call.get("name") else f"{call['symbol']} (company name not checked)"


def _entry(call: dict) -> str:
    e = call.get("entry")
    if not e:
        return "not checked: entry (no price)"
    if "waitFor" in e:
        return f"wait for {usd(e['waitFor'])} ({e['source']})"
    lim = f"; limit at mid {usd(call['limit'])}" if call.get("limit") else ""
    return f"{usd(e['lo'])} to {usd(e['hi'])} ({e['source']}){lim}"


def _size(call: dict) -> str:
    s, v = call.get("size"), call.get("vehicle") or {}
    if not s:
        return "not checked: size"
    if v.get("kind") == "option":
        if s.get("contracts") is None:
            return "not checked: size (" + "; ".join(s.get("notChecked") or ["no option premium"]) + ")"
        if s["contracts"] == 0:
            return f"0 contracts fit: {s.get('note') or 'the options bucket has no room'}; limited by {s.get('binding')}" + _caps(s)
        text = (f"{s['contracts']} contract(s), premium {usd(s['premium'])} = {pct(s['pctAccount'])} of the account, bucket options; "
                f"most you lose {usd(s['maxLoss'])}")
        if s.get("lossAtCut") is not None:
            text += f"; at the cut level the model says the loss is {usd(s['lossAtCut'])}"
        if s.get("optionRoom") is not None:
            text += f"; option room {usd(s['optionRoom'])}"
        text += f"; limited by {s.get('binding')}" + _caps(s)
        return text + (f". Note: {s['note']}" if s.get("note") else "")
    if s.get("qty") is None:
        return f"not checked: size ({'; '.join(s.get('notChecked') or ['no guide quantity'])})"
    text = f"{s['qty']} share(s) at {usd(s['entryPrice'])} = {usd(s.get('dollars'))}"
    if s.get("pctAccount") is not None:
        text += f" ({pct(s['pctAccount'])} of the account)"
    if s.get("lossAtCut") is not None:
        text += f"; loss at the cut level {usd(s['lossAtCut'])} ({pct(s['lossPctAccount'])} of the account)"
    text += f"; bucket {s['bucket']}; limited by {s.get('binding')}"
    return text + _caps(s) + (f". Note: {s['note']}" if s.get("note") else "")


def _caps(s: dict) -> str:
    """Which caps were looked at and what each one allowed, so Woden sees why the size is what it is."""
    parts = [f"{name} {n}" for name, n in (s.get("caps") or {}).items()]
    b = s.get("budget")
    text = f" (the caps allow: {', '.join(parts)})" if parts else ""
    if b:
        text += f"; bucket budget {usd(b['budget'])} (a third of the account), held now {usd(b['held']) if b['held'] is not None else 'not checked'}, room {usd(b['room'])}"
        untagged = [h["symbol"] for h in s.get("heldBy") or [] if not h.get("tagged")]
        if untagged:
            text += f"; {', '.join(untagged)} has no bucket tag and counts as growth"
    return text


def _vehicle(call: dict) -> str:
    v = call.get("vehicle") or {}
    if v.get("kind") == "shares":
        return f"shares, limit at mid {usd(v.get('limit'))}"
    if v.get("strike") is None:
        return "not checked: option contract (no chain row)"
    text = (f"{v['right']} {v['expiry']} strike {v['strike']:g}, {v['dte']} days to expiry vs a horizon of {call['horizonDays']} days; "
            f"delta {v['delta']}; bid {usd(v['bid'])} ask {usd(v['ask'])}, mid {usd(v['mid'])}; spread {usd(v['spreadUsd'])} per contract "
            f"({pct(v['spreadPct'])}); open interest {v['openInterest']:g}; {v['ivVsRealized']}")
    if v.get("breakeven") is not None:
        text += f"; breakeven {usd(v['breakeven'])} ({pct(v['breakevenMovePct'])} from the live price)"
    if v.get("impliedMovePct") is not None:
        text += f"; the chain implies a move of about {pct(v['impliedMovePct'])} to expiry"
        if v.get("realizedMovePct") is not None:
            text += f" vs {pct(v['realizedMovePct'])} from realized vol"
    if v.get("modelValueAtTarget") is not None:
        text += f"; model value {usd(v['modelValueAtTarget'])} at the target, {usd(v['modelValueAtCut'])} at the cut level ({v['model']})"
    return text + f" [chain asOf {v['asOf']}, {v['quoteType']}]"


def _events(call: dict) -> str:
    e = call["events"]
    parts = []
    r = e.get("report")
    if r:
        parts.append(f"next report {r['date']} {r['label']} ({r['daysAway']} days away, {r['where']}; {r['source']}, {r['basis']})"
                     + (f" [{r['note']}]" if r.get("note") else ""))
    for m in e.get("macro") or []:
        parts.append(f"{m['event']} {m['date']}")
    text = "; ".join(parts) if parts else f"no report date, Fed or CPI in {e['window']}"
    if e.get("plan"):
        text += f". Plan: {e['plan']}"
    return text


def _moves(call: dict) -> str | None:
    """The L8 earnings-block row: implied move next to the last report moves (information; it never blocks)."""
    m = (call["events"] or {}).get("moves")
    if not m:
        return None
    past = m["pastMoves"] if isinstance(m["pastMoves"], dict) else {}
    moves = ", ".join(f"{x['date']} {x['move'] * 100:.1f}%" for x in past.get("moves") or [])
    n = past.get("reports") or 0
    head = f"last {n} report moves ({past.get('source')}): {moves}; average {m['avgPastMovePct']}%, largest {m['largestPastMovePct']}%"
    implied = m["impliedMovePct"]
    if implied == "MISSING":
        return f"{head}; implied move of this report not checked"
    return (f"implied move {implied}% (straddle {m['implied'].get('expiry')}, asOf {m['implied'].get('asOf')}) vs {head}; "
            f"implied over average {m['impliedOverAvg']}: {m['impliedReading']}")


def lines(call: dict) -> list[str]:
    p, c = call["price"], call.get("chart")
    out = [
        f"The call: {LABEL[call['direction']]} {_name(call)}; horizon {call['horizonDays']} days (to {call['horizonEnd']}); "
        f"confidence {call['confidence']['level']}" + (f" because {call['confidence']['reason']}" if call["confidence"]["reason"] else "")
        + f"; reason: {call['reason'] or 'not given'}",
        f"Price: {usd(p['value']) if p['value'] != 'MISSING' else 'MISSING'} ({p['source']}, {p['asOf']}, session {p['session'] or 'MISSING'})",
    ]
    if c:
        out.append(f"Chart: {c['trend']} trend; stretch from the 20-day average {c['stretchAtr']} ATR; RSI {c['rsi14']}; "
                   f"ATR {usd(c['atr14'])}; 52-week {usd(c['range52w']['low'])} to {usd(c['range52w']['high'])} ({c['source']}, {c['asOf']})")
    else:
        out.append("Chart: not checked")
    out.append(f"Entry: {_entry(call)}")
    tg = "; ".join(f"{usd(t['price'])} ({t['source']})" for t in call["targets"])
    out.append(f"Target: {tg or 'not checked: target'}" + (f"; reward to risk {call['riskReward']}" if call.get("riskReward") else ""))
    cut = call.get("cut")
    kill = "; ".join(call["killFacts"]) or "none given"
    out.append(f"Cut level: stock price {usd(cut['price'])} ({cut['source']}); facts that break the thesis: {kill}" if cut else f"Cut level: not checked; facts that break the thesis: {kill}")
    out.append(f"Size: {_size(call)}")
    a = call.get("account")
    if a:
        out.append(f"Account: value {usd(a['accountValue'])}, settled cash {usd(a['settledCash'])}, option level {a.get('optionLevel') or 'MISSING'}, "
                   f"option room {usd(a.get('optionRoom'))} ({a['source']}, {a['asOf']})")
    out.append(f"Vehicle: {_vehicle(call)}")
    out.append(f"Events: {_events(call)}")
    moves = _moves(call)
    if moves:
        out.append(f"Report moves (info): {moves}")
    out.append(f"History (info): {call['history']['text']}")
    for problem in call.get("levelProblems") or []:
        out.append(f"Check: {problem}")
    for item in call["notChecked"]:
        out.append(f"Not checked: {item}")
    out.append("Ready: yes (entry, target, cut level and size are set)" if call["ready"] else "Ready: no; missing " + ", ".join(call["missingForCall"] or ["a level check"]))
    return out
