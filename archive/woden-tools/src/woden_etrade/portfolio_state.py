"""`portfolio-state`: the 80/20 tracker. READ ONLY (balance + portfolio), no trade call.

Prints and writes: options % of the account by market value (GME options count), stock %, cash against the
cushion, slot weights against a plan file, the options headroom in USD and "new options allowed: yes/no".

Rules (Mauricio, 2026-11-05, fleet/decisions.md):
- 80% stock holdings / 20% options. "max 20% of account in options" ("Yes": GME counts toward the 20%).
- Options % = option market value / total account value. No new options until at or under 20%.
- Cash cushion ~ $250.
Headroom USD = 20% x account value - option market value. "New options allowed" is yes only when the headroom is above 0.

`stock` = every position that is not an option (ETFs such as SGOV count as stock holdings).
The plan file is JSON (see docs/portfolio-plan.sample.json). No plan file = slot weights are null, with a warning.
"""

import json
import os
from datetime import datetime
from pathlib import Path

from . import api, output, tokens
from .errors import ApiError, UsageError

DEFAULT_OUT = "C:/Users/you/AppData/Local/hermes/profiles/woden/workspace/state/portfolio_state.json"
DEFAULT_PLAN = "C:/Users/you/AppData/Local/hermes/profiles/woden/workspace/state/portfolio_plan.json"
OUT_ENV = "WODEN_PORTFOLIO_STATE_FILE"
PLAN_ENV = "WODEN_PORTFOLIO_PLAN_FILE"
OPTIONS_CAP_PCT = 20.0
CASH_CUSHION = 250.0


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


def compute(bal: dict, port: dict, plan: dict | None, now: datetime, cushion: float | None = None,
            cap_pct: float | None = None) -> tuple[dict, list[str]]:
    """Pure function: the API data in, the state out. Raises ApiError when the account value is missing."""
    warnings: list[str] = []
    account_value = _num(bal.get("totalAccountValue"))
    if not account_value or account_value <= 0:
        raise ApiError("balance has no usable totalAccountValue: cannot compute percentages (fail closed)")
    cap = _num((plan or {}).get("options_cap_pct")) if _num((plan or {}).get("options_cap_pct")) is not None else (cap_pct or OPTIONS_CAP_PCT)
    cush = _num((plan or {}).get("cash_cushion")) if _num((plan or {}).get("cash_cushion")) is not None else (cushion if cushion is not None else CASH_CUSHION)

    option_mv = stock_mv = 0.0
    options, stocks = [], []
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
            mv = sum(r["marketValue"] for r in stocks if r["symbol"] in syms)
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
        unslotted = [r for r in stocks if r["symbol"] not in used]
        if unslotted:
            warnings.append("stock positions outside every plan slot: " + ", ".join(r["symbol"] for r in unslotted))

    by_underlying: dict[str, float] = {}
    for r in options:
        by_underlying[r["underlying"]] = round(by_underlying.get(r["underlying"], 0.0) + abs(r["marketValue"]), 2)

    accounted = stock_mv + option_mv + (cash or 0.0)
    diff = account_value - accounted
    if abs(diff) > max(5.0, account_value * 0.01):
        warnings.append(f"stock + options + cash is {accounted:.2f} but the account value is {account_value:.2f} (difference {diff:.2f}: unsettled cash or margin?)")

    state = {
        "asOf": now.astimezone(tokens.NY).isoformat(timespec="seconds"),
        "accountId": None if bal.get("accountId") is None else output.mask_id(bal["accountId"]),
        "accountValue": round(account_value, 2),
        "options": {"marketValue": round(option_mv, 2), "pct": pct(option_mv), "capPct": cap,
                    "headroomUsd": round(headroom, 2), "newOptionsAllowed": headroom > 0,
                    "byUnderlying": by_underlying, "positions": options},
        "stock": {"marketValue": round(stock_mv, 2), "pct": pct(stock_mv), "positions": stocks},
        "cash": {"balance": None if cash is None else round(cash, 2), "pct": pct(cash), "availableForInvestment": avail,
                 "cushionUsd": cush, "aboveCushionUsd": None if cash is None else round(cash - cush, 2),
                 "cushionOk": None if cash is None else cash >= cush},
        "slots": slots,
        "unslotted": unslotted,
        "newOptionsAllowed": headroom > 0,
        "reconcileDiffUsd": round(diff, 2),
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
    return [
        f"Account ${s['accountValue']:,.2f} as of {s['asOf']}",
        f"Options {o['pct']:.1f}% (${o['marketValue']:,.2f}, cap {o['capPct']:g}%, GME in) | Stock {st['pct']:.1f}% (${st['marketValue']:,.2f})",
        f"Cash {cash} vs ${c['cushionUsd']:,.0f} cushion: {ok}",
        slots,
        f"Options headroom ${o['headroomUsd']:,.2f} | New options allowed: {'YES' if s['newOptionsAllowed'] else 'NO'}",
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
    state, warnings = compute(bal.data, port.data, plan, now)
    warnings = list(bal.warnings) + list(port.warnings) + warnings + ([plan_warning] if plan_warning else [])
    if write:
        path = out_path(out_arg)
        write_state(path, {**state, "warnings": warnings})
        state["writtenTo"] = path
    return api.Result(state, warnings)
