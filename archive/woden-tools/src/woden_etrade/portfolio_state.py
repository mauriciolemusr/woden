"""`portfolio-state`: the 80/20 tracker. READ ONLY (balance + portfolio), no trade call.

Prints and writes: options % of the account by market value (GME options count), stock %, cash against the
cushion, slot weights against a plan file, the options headroom in USD and "new options allowed: yes/no".

Rules (Mauricio, 2026-11-05, fleet/decisions.md):
- 80% stock holdings / 20% options. "max 20% of account in options" ("Yes": GME counts toward the 20%).
- Options % = option market value / total account value. No new options until at or under 20%.
- Cash cushion ~ $250.
Headroom USD = 20% x account value - option market value. "New options allowed" is yes only when the headroom is above 0.

`stock` = every non-option position that is not cash-like. `cash_like` = the money-market sweep (balance `Cash.moneyMktBalance`)
plus positions whose symbol is in the plan's `cash_like_symbols` (default SGOV). Set `cash_like_symbols` to [] to count SGOV as stock.
Slot weights still count cash-like positions (the ANT reserve slot holds SGOV).
`deposits` = ACH deposits this calendar month (NY time) from the transactions list. `sameBet` = theme groups from the plan's `themes`.
The plan file is JSON (see docs/portfolio-plan.sample.json). No plan file = slot weights are null, with a warning.
"""

import json
import os
from datetime import datetime
from pathlib import Path

from . import api, output, tokens
from .errors import ApiError, NetworkError, RateLimited, Unavailable, UsageError

DEFAULT_OUT = "C:/Users/you/AppData/Local/hermes/profiles/woden/workspace/state/portfolio_state.json"
DEFAULT_PLAN = "C:/Users/you/AppData/Local/hermes/profiles/woden/workspace/state/portfolio_plan.json"
OUT_ENV = "WODEN_PORTFOLIO_STATE_FILE"
PLAN_ENV = "WODEN_PORTFOLIO_PLAN_FILE"
OPTIONS_CAP_PCT = 20.0
CASH_CUSHION = 250.0
CASH_LIKE_SYMBOLS = ("SGOV",)
RECONCILE_TOLERANCE_USD = 5.0


def out_path(arg: str | None) -> str:
    return arg or os.environ.get(OUT_ENV) or DEFAULT_OUT


def plan_path(arg: str | None) -> str:
    return arg or os.environ.get(PLAN_ENV) or DEFAULT_PLAN


def _num(value):
    if isinstance(value, bool) or value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def load_plan(path: str, explicit: bool) -> tuple[dict | None, str | None]:
    """Return (plan or None, warning or None). An explicit path that cannot be read is a usage error."""
    p = Path(path)
    if not p.is_file():
        if explicit:
            raise UsageError("cannot read the plan file")
        return None, f"no plan file at {path}: slot weights are null (copy docs/portfolio-plan.sample.json there and edit it)"
    try:
        plan = json.loads(p.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        raise UsageError("the plan file is not valid JSON") from None
    if not isinstance(plan, dict) or not isinstance(plan.get("slots"), list):
        raise UsageError("the plan file needs a 'slots' list")
    for slot in plan["slots"]:
        if not isinstance(slot, dict) or not slot.get("name") or not isinstance(slot.get("symbols", []), list):
            raise UsageError("each plan slot needs a name and a symbols list")
    return plan, None


def _is_option(position: dict) -> bool:
    product = position.get("Product") if isinstance(position.get("Product"), dict) else {}
    return str(product.get("securityType", "")).upper() in ("OPTN", "OPTION")


def _symbol(position: dict) -> str:
    product = position.get("Product") if isinstance(position.get("Product"), dict) else {}
    return str(product.get("symbol") or position.get("symbolDescription") or "?").upper()


def _underlying(position: dict) -> str:
    """Underlying of an option: the first word of the description or the symbol (GME, not 'GME Dec 18 2026 $25 Call')."""
    return _symbol(position).split()[0].split("-")[0]


def deposits_this_month(transactions: list, now: datetime) -> dict:
    """ACH deposits in the current calendar month (NY time). A deposit row is an 'ACH' description with a positive amount."""
    local = now.astimezone(tokens.NY)
    total, count = 0.0, 0
    for t in transactions or []:
        amount, ms = _num(t.get("amount")), _num(t.get("transactionDate"))
        if amount is None or ms is None or amount <= 0 or "ACH" not in str(t.get("description", "")).upper():
            continue
        when = datetime.fromtimestamp(ms / 1000, tz=tokens.NY)
        if (when.year, when.month) == (local.year, local.month):
            total += amount
            count += 1
    return {"month": f"{local.year}-{local.month:02d}", "totalUsd": round(total, 2), "count": count}


def day_return(port: dict, account_value: float) -> tuple[dict, list[str]]:
    """Day return from the BROKER's own day gain, never from account-value differences.

    gain = sum of position `daysGain` (the broker's day P&L per position); if a position has no `daysGain`, the portfolio
    `totals.todaysGainLoss` is used. Start value = account value now - gain (a deposit posts at 02:00 CT, before the open,
    so it is in the start value and is never a gain). Cash, the money-market sweep and deposits have no day gain: an
    all-cash account is 0.00%. Known gap: a position sold today leaves the portfolio list, so its gain is not counted."""
    warnings: list[str] = []
    positions = port.get("positions") or []
    gains = [_num(p.get("daysGain")) for p in positions]
    totals = port.get("totals") if isinstance(port.get("totals"), dict) else {}
    if not positions:
        gain, source = 0.0, "no positions"
    elif all(g is not None for g in gains):
        gain, source = sum(gains), "position daysGain"
    elif _num(totals.get("todaysGainLoss")) is not None:
        gain, source = _num(totals.get("todaysGainLoss")), "totals.todaysGainLoss"
        warnings.append("a position has no daysGain: day gain taken from the portfolio totals")
    else:
        warnings.append("no day gain from the broker: day return is null")
        return {"gainUsd": None, "startValueUsd": None, "returnPct": None, "source": "none"}, warnings
    start = account_value - gain
    ret = round(gain / start * 100, 2) if start > 0 else None
    return {"gainUsd": round(gain, 2), "startValueUsd": round(start, 2), "returnPct": ret, "source": source}, warnings


def same_bet(plan: dict | None, options: list[dict], stocks: list[dict], account_value: float) -> dict | None:
    """Theme groups from the plan: how many distinct names are held in each theme (a theme with 2+ names is one bet repeated)."""
    themes = (plan or {}).get("themes")
    if not isinstance(themes, list):
        return None
    held: dict[str, float] = {}
    for r in stocks:
        held[r["symbol"]] = held.get(r["symbol"], 0.0) + r["marketValue"]
    for r in options:
        held[r["underlying"]] = held.get(r["underlying"], 0.0) + abs(r["marketValue"])
    rows = []
    for theme in themes:
        syms = {str(s).upper() for s in theme.get("symbols", [])}
        names = sorted(n for n in held if n in syms)
        mv = sum(held[n] for n in names)
        rows.append({"name": theme.get("name"), "count": len(names), "names": names,
                     "marketValue": round(mv, 2), "pct": round(mv / account_value * 100, 2)})
    return {"maxCount": max((r["count"] for r in rows), default=0), "themes": rows}


def compute(bal: dict, port: dict, plan: dict | None, now: datetime, cushion: float | None = None,
            cap_pct: float | None = None, deposits: dict | None = None) -> tuple[dict, list[str]]:
    """Pure function: the API data in, the state out. Raises ApiError when the account value is missing."""
    warnings: list[str] = []
    account_value = _num(bal.get("totalAccountValue"))
    if not account_value or account_value <= 0:
        raise ApiError("balance has no usable totalAccountValue: cannot compute percentages (fail closed)")
    cap = _num((plan or {}).get("options_cap_pct")) if _num((plan or {}).get("options_cap_pct")) is not None else (cap_pct or OPTIONS_CAP_PCT)
    cush = _num((plan or {}).get("cash_cushion")) if _num((plan or {}).get("cash_cushion")) is not None else (cushion if cushion is not None else CASH_CUSHION)

    plan_cash_like = (plan or {}).get("cash_like_symbols")
    cash_like_syms = {str(x).upper() for x in (plan_cash_like if isinstance(plan_cash_like, list) else CASH_LIKE_SYMBOLS)}
    option_mv = stock_mv = cash_like_pos_mv = 0.0
    options, stocks, cash_like_pos = [], [], []
    short_options = 0
    for pos in port.get("positions") or []:
        mv = _num(pos.get("marketValue"))
        sym = _symbol(pos)
        if mv is None:
            warnings.append(f"position {sym} has no marketValue: left out of the totals")
            continue
        row = {"symbol": sym, "quantity": _num(pos.get("quantity")), "marketValue": round(mv, 2)}
        if _is_option(pos):
            row["underlying"] = _underlying(pos)
            if str(pos.get("positionType", "")).upper() == "SHORT" or (row["quantity"] or 0) < 0:
                short_options += 1
            option_mv += abs(mv)
            options.append(row)
        elif sym in cash_like_syms:
            cash_like_pos_mv += mv
            cash_like_pos.append(row)
        else:
            stock_mv += mv
            stocks.append(row)
    if short_options:
        warnings.append(f"{short_options} short option position(s): counted by absolute market value")

    cash = _num(bal.get("cashBalance"))
    if cash is None:
        cash = _num(bal.get("netCash"))
    avail = next((v for v in (_num(bal.get("cashAvailableForInvestment")), _num(bal.get("settledCashForInvestment")),
                              _num(bal.get("cashBuyingPower"))) if v is not None), None)
    if cash is None:
        warnings.append("balance has no cashBalance or netCash: cash is null")
    sweep_raw = (bal.get("Cash") or {}).get("moneyMktBalance") if isinstance(bal.get("Cash"), dict) else None
    sweep = _num(sweep_raw) or 0.0  # money-market sweep: cash-like, not a position, not in cashBalance
    cash_like_mv = sweep + cash_like_pos_mv
    spendable = (cash or 0.0) + sweep  # cash + sweep: the cushion check uses what can be spent at once

    def pct(x):
        return None if x is None else round(x / account_value * 100, 2)

    headroom = cap / 100 * account_value - option_mv
    slots, unslotted = None, None
    if plan is not None:
        slots = []
        used: set[str] = set()
        for slot in plan["slots"]:
            syms = {str(s).upper() for s in slot.get("symbols", [])}
            used |= syms
            mv = sum(r["marketValue"] for r in stocks + cash_like_pos if r["symbol"] in syms)
            target_pct = _num(slot.get("target_pct"))
            target_usd = _num(slot.get("target_usd"))
            if target_pct is None and target_usd is not None:
                target_pct = round(target_usd / account_value * 100, 2)
            if target_usd is None and target_pct is not None:
                target_usd = round(target_pct / 100 * account_value, 2)
            w = pct(mv)
            slots.append({
                "name": slot["name"], "kind": slot.get("kind"), "symbols": sorted(syms),
                "marketValue": round(mv, 2), "weightPct": w, "targetPct": target_pct, "targetUsd": target_usd,
                "gapUsd": None if target_usd is None else round(target_usd - mv, 2),
                "status": None if target_pct is None else ("on_plan" if abs(w - target_pct) <= max(1.0, target_pct * 0.1) else ("under" if w < target_pct else "over")),
            })
        unslotted = [r for r in stocks + cash_like_pos if r["symbol"] not in used]
        if unslotted:
            warnings.append("stock positions outside every plan slot: " + ", ".join(r["symbol"] for r in unslotted))

    by_underlying: dict[str, float] = {}
    for r in options:
        by_underlying[r["underlying"]] = round(by_underlying.get(r["underlying"], 0.0) + abs(r["marketValue"]), 2)

    accounted = stock_mv + option_mv + cash_like_mv + (cash or 0.0)
    diff = account_value - accounted
    if abs(diff) > RECONCILE_TOLERANCE_USD:
        warnings.append(f"options + stock + cash-like + cash is {accounted:.2f} but the account value is {account_value:.2f} (difference {diff:.2f}: price drift between the two calls, unsettled cash, margin or an unparsed balance field)")

    rtv = (bal.get("Computed") or {}).get("RealTimeValues") if isinstance(bal.get("Computed"), dict) else None
    net_mv = _num((rtv or {}).get("netMv"))
    balance_diff = None if net_mv is None else account_value - (net_mv + (cash or 0.0) + sweep)  # same-moment check: balance fields only
    if balance_diff is not None and abs(balance_diff) <= RECONCILE_TOLERANCE_USD and abs(diff) > RECONCILE_TOLERANCE_USD:
        warnings.append(f"the balance's own netMv ({net_mv:.2f}) + cash + sweep matches the account value: the {diff:.2f} gap is position price drift (portfolio call vs balance call)")

    same = same_bet(plan, options, stocks + cash_like_pos, account_value)
    if plan is not None and same is None:
        warnings.append("plan file has no 'themes' list: same-bet count is null")
    dep_min = _num((plan or {}).get("monthly_deposit_min"))
    if deposits is not None:
        deposits = {**deposits, "minUsd": dep_min, "metMin": None if dep_min is None else deposits["totalUsd"] >= dep_min}

    day, day_warnings = day_return(port, account_value)
    warnings += day_warnings

    state = {
        "asOf": now.astimezone(tokens.NY).isoformat(timespec="seconds"),
        "accountId": None if bal.get("accountId") is None else output.mask_id(bal["accountId"]),
        "accountValue": round(account_value, 2),
        "day": day,
        "options": {"marketValue": round(option_mv, 2), "pct": pct(option_mv), "capPct": cap,
                    "headroomUsd": round(headroom, 2), "newOptionsAllowed": headroom > 0,
                    "byUnderlying": by_underlying, "positions": options},
        "stock": {"marketValue": round(stock_mv, 2), "pct": pct(stock_mv), "positions": stocks},
        "cash": {"balance": None if cash is None else round(cash, 2), "pct": pct(cash), "availableForInvestment": avail,
                 "spendableUsd": round(spendable, 2) if cash is not None else None,
                 "cushionUsd": cush, "aboveCushionUsd": None if cash is None else round(spendable - cush, 2),
                 "cushionOk": None if cash is None else spendable >= cush,
                 "cushionNote": "cushion is a note, not a block"},
        "cashLike": {"marketValue": round(cash_like_mv, 2), "pct": pct(cash_like_mv), "moneyMarketSweep": round(sweep, 2),
                     "positions": cash_like_pos},
        "deposits": deposits,
        "sameBet": same,
        "slots": slots,
        "unslotted": unslotted,
        "newOptionsAllowed": headroom > 0,
        "reconcileDiffUsd": round(diff, 2),
        "reconcileBalanceDiffUsd": None if balance_diff is None else round(balance_diff, 2),
    }
    state["lines"] = text_lines(state)
    return state, warnings


def text_lines(s: dict) -> list[str]:
    o, st, c = s["options"], s["stock"], s["cash"]
    cash = "n/a" if c["balance"] is None else f"${c['balance']:,.2f}"
    ok = "n/a" if c["cushionOk"] is None else ("OK" if c["cushionOk"] else "BELOW CUSHION")
    if s["slots"] is None:
        slots = "slots: no plan file"
    else:
        parts = []
        for x in s["slots"]:
            tgt = "-" if x["targetPct"] is None else f"{x['targetPct']:g}"
            parts.append(f"{x['name']} {x['weightPct']:.1f}/{tgt}%")
        slots = "slots (now/plan): " + ", ".join(parts)
    cl = s["cashLike"]
    d = s["deposits"]
    if d is None:
        dep = "deposits n/a"
    else:
        dep = f"deposits {d['month']} ${d['totalUsd']:,.0f}" + ("" if d["minUsd"] is None else f" (min ${d['minUsd']:,.0f})")
    sb = s["sameBet"]
    if sb is None:
        bet = "same bet n/a"
    else:
        dup = [f"{t['name']} {t['count']} ({','.join(t['names'])})" for t in sb["themes"] if t["count"] >= 2]
        bet = "same bet max " + str(sb["maxCount"]) + (": " + "; ".join(dup) if dup else " (none repeated)")
    dr = (s.get("day") or {}).get("returnPct")
    today = "n/a" if dr is None else f"{dr:+.2f}% (${s['day']['gainUsd']:+,.2f})"
    return [
        f"Account ${s['accountValue']:,.2f} as of {s['asOf']} | today {today}",
        f"Options {o['pct']:.1f}% (${o['marketValue']:,.2f}, cap {o['capPct']:g}%, GME in) | Stock {st['pct']:.1f}% (${st['marketValue']:,.2f})",
        f"Cash {cash} + cash-like ${cl['marketValue']:,.2f} | cushion ${c['cushionUsd']:,.0f}: {ok} | {dep}",
        slots,
        f"Options headroom ${o['headroomUsd']:,.2f} | New options allowed: {'YES' if s['newOptionsAllowed'] else 'NO'} | {bet}",
    ]


def write_state(path: str, state: dict) -> None:
    """Atomic write: a reader never sees half a file."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_text(json.dumps(state, indent=1, ensure_ascii=True) + "\n", encoding="utf-8")
    os.replace(tmp, target)


def run(client, account: dict, plan_arg: str | None, out_arg: str | None, write: bool, now: datetime) -> api.Result:
    plan, plan_warning = load_plan(plan_path(plan_arg), explicit=bool(plan_arg))
    bal = api.balance(client, account)
    port = api.portfolio(client, account)
    local = now.astimezone(tokens.NY)
    deposits, tx_warnings = None, []
    try:  # deposits are an extra: a transactions failure must not block the 80/20 numbers
        tx = api.transactions(client, account, start=local.date().replace(day=1), end=local.date())
        deposits = deposits_this_month(tx.data.get("transactions", []), now)
        tx_warnings = list(tx.warnings)
    except (ApiError, NetworkError, RateLimited, Unavailable) as exc:
        tx_warnings = [f"deposits left out: transactions call failed ({exc})"]
    state, warnings = compute(bal.data, port.data, plan, now, deposits=deposits)
    warnings = list(bal.warnings) + list(port.warnings) + tx_warnings + warnings + ([plan_warning] if plan_warning else [])
    if write:
        path = out_path(out_arg)
        write_state(path, {**state, "warnings": warnings})
        state["writtenTo"] = path
    return api.Result(state, warnings)
