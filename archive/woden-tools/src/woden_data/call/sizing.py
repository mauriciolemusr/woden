"""Size math (design 3.3). Guides, not limits: a number over a guide is shown with a note, never blocked.

Buckets:
- safe: position 8 to 12% of the account (guide 10%), bought in 3 tranches; the call sizes tranche 1.
- growth: loss at the cut level about 1 to 2% of the account (guide 1.5%); one buy (owner: "default one buy, then add/cut/close").
- options: premium about 5% of the account per play; one entry.
Bucket budget (v2 fix 11/24): each bucket may hold about 1/3 of the account (design 3.3 "about thirds across buckets").
The new buy is capped by that budget MINUS what the bucket holds now. The call takes the smallest cap and names it.
Cash account: only settled cash can pay. The cash cushion ($250) is a note, not a block.
"""

import math

from .util import num, r2

BUCKETS = ("safe", "growth", "options")
SAFE_POSITION_PCT = 10.0
SAFE_TRANCHES = 3
GROWTH_RISK_PCT = 1.5
OPTION_PREMIUM_PCT = 5.0
CASH_CUSHION = 250.0
BUCKET_SHARE = 1 / 3  # each bucket's share of the account value
OPTION_MULTIPLIER = 100


def bucket_room(bucket: str, account: float | None, held: float | None) -> dict | None:
    """The bucket budget (1/3 of the account) less the holdings of the bucket. None when the account value is unknown."""
    if not account:
        return None
    budget = account * BUCKET_SHARE
    room = max(budget - (held or 0.0), 0.0)
    return {"bucket": bucket, "budget": r2(budget), "held": None if held is None else r2(held), "room": r2(room)}


def share_size(bucket: str, price: float, cut: float | None, account: float | None, settled: float | None, held: float | None = None) -> dict:
    """Shares for `safe` or `growth`. `price` = the entry price used for the math. Returns a dict with `notChecked` reasons.

    Caps: the bucket guide (safe: position guide; growth: loss at the cut level), the bucket budget (1/3 of the account less
    `held`, the dollars the bucket holds now) and the settled cash less the cushion. The smallest cap wins; `binding` names it.
    `held` None = the holdings were not read: the budget is then the full third and the call says so.
    """
    out: dict = {"vehicle": "shares", "bucket": bucket, "entryPrice": r2(price), "notChecked": []}
    if not account:
        out["notChecked"].append("account value (size needs it)")
    if settled is None:
        out["notChecked"].append("settled cash (cash account: only settled cash can pay)")
    if not price or price <= 0:
        out["notChecked"].append("entry price")
        return out
    if account and held is None:
        out["notChecked"].append(f"{bucket} bucket holdings (the budget is the full third of the account)")
    by_cash = None if settled is None else math.floor(max(settled - CASH_CUSHION, 0) / price)
    by_guide = by_risk = by_budget = None
    room = bucket_room(bucket, account, held)
    if room:
        by_budget = math.floor(room["room"] / price)
        out["budget"] = room
    if account:
        if bucket == "safe":
            by_guide = math.floor(account * SAFE_POSITION_PCT / 100 / SAFE_TRANCHES / price)
            out["guide"] = f"position about {SAFE_POSITION_PCT:g}% of the account in {SAFE_TRANCHES} tranches; this is tranche 1"
        elif bucket == "growth":
            if cut is None or abs(price - cut) <= 0:
                out["notChecked"].append("cut level (growth size comes from the loss at the cut level)")
            else:
                by_risk = math.floor(account * GROWTH_RISK_PCT / 100 / abs(price - cut))
                out["guide"] = f"loss at the cut level about {GROWTH_RISK_PCT:g}% of the account (1 to 2%)"
    want = by_guide if bucket == "safe" else by_risk
    if want is None:  # no guide quantity: the call does not guess a size from cash alone
        out["qty"] = None
        return out
    guide_name = "position guide" if bucket == "safe" else "loss at the cut level"
    caps = {k: v for k, v in ((guide_name, want), ("bucket budget", by_budget), ("settled cash less cushion", by_cash)) if v is not None}
    qty = min(caps.values())
    out["caps"] = caps
    out["binding"] = next(k for k, v in caps.items() if v == qty)
    out["qty"] = qty
    out["dollars"] = r2(qty * price)
    out["pctAccount"] = r2(qty * price / account * 100) if account else None
    if cut is not None:
        loss = qty * abs(price - cut)
        out["lossAtCut"] = r2(loss)
        out["lossPctAccount"] = r2(loss / account * 100) if account else None
    if qty == 0:
        out["note"] = "0 shares fit: " + ("the bucket budget is used up by the holdings" if out["binding"] == "bucket budget"
                                         else "the price is above the size the guide or the settled cash allows")
    return out


def option_size(premium: float | None, cut_value: float | None, account: float | None, room: float | None, held: float | None = None) -> dict:
    """Contracts for the options bucket. `premium` = limit price per share of the contract (the mid); `cut_value` = model
    price of the option with the stock at the cut level (None = not checked)."""
    out: dict = {"vehicle": "option", "bucket": "options", "notChecked": []}
    if premium is None or premium <= 0:
        out["notChecked"].append("option premium (no usable bid and ask)")
        out["contracts"] = None
        return out
    per = premium * OPTION_MULTIPLIER
    out["premiumPerContract"] = r2(per)
    if not account:
        out["notChecked"].append("account value (size needs it)")
        out["contracts"] = None
        return out
    guide = account * OPTION_PREMIUM_PCT / 100
    n = math.floor(guide / per)
    out["guide"] = f"premium about {OPTION_PREMIUM_PCT:g}% of the account (${guide:,.2f})"
    notes = []
    binding = "premium guide"
    if n < 1:
        n = 1
        notes.append(f"1 contract (${per:,.2f}) is over the {OPTION_PREMIUM_PCT:g}% guide (${guide:,.2f}); a cheaper strike or expiry, or a cheaper name, fits the guide")
    if held is None:
        out["notChecked"].append("options bucket holdings (the budget is the full third of the account)")
    budget = bucket_room("options", account, held)
    out["budget"] = budget
    by_budget = math.floor(budget["room"] / per)
    if by_budget < n:
        n, binding = by_budget, "bucket budget"
        notes.append(f"the options bucket has ${budget['room']:,.2f} left of ${budget['budget']:,.2f} (a third of the account less ${budget['held'] or 0:,.2f} held)"
                     + ("; 1 contract does not fit" if n == 0 else ""))
    out["binding"] = binding
    if room is not None and n * per > room:
        notes.append(f"premium ${n * per:,.2f} is over the option room ${room:,.2f} (20% option cap): new options are not allowed by the cap")
    out.update(contracts=n, premium=r2(n * per), pctAccount=r2(n * per / account * 100), maxLoss=r2(n * per))
    if n == 0:
        out["optionRoom"] = None if room is None else r2(room)
        out["note"] = "; ".join(notes)
        return out
    if cut_value is not None:
        out["lossAtCut"] = r2(n * max(premium - cut_value, 0) * OPTION_MULTIPLIER)
        out["valueAtCut"] = r2(n * cut_value * OPTION_MULTIPLIER)
    else:
        out["notChecked"].append("option value at the cut level (no IV for the model)")
    out["optionRoom"] = None if room is None else r2(room)
    if notes:
        out["note"] = "; ".join(notes)
    return out
