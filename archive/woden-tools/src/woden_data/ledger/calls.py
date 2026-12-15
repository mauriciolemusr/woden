"""Calls, taken or not (owner decision 1: untaken calls are paper trades).

A call is Woden's view: side, entry, target, cut level, size. The cut level and the target are STOCK price levels, also for an
option (owner decision 3). `entry_plan` is `one` (default: one buy, then add, cut or close; decision 2) or `scaled` (the call says why).
`taken` is set by `trades.link_calls` when a broker buy of the same name follows. An untaken call is scored on paper:
walk the daily bars after the call date; a bar that touches the cut level or the target ends the paper trade
(both on one day: the cut counts, the worse case). No level hit = still open, marked to the last close.
"""

import sqlite3

from .. import clock, output
from . import MISSING
from .prices import Closes

SIDES = {"buy": 1, "call": 1, "put": -1}
VEHICLES = ("shares", "option")
BUCKETS = ("safe", "growth", "aggressive")
ENTRY_PLANS = ("one", "scaled")


def add_call(conn: sqlite3.Connection, symbol: str, side: str, vehicle: str, *, made_date: str | None = None, contract=None, horizon=None,
             conviction=None, setup=None, bucket=None, entry_lo=None, entry_hi=None, entry_px=None, target=None, target2=None,
             cut=None, size_usd=None, entry_plan="one", thesis=None, thesis_breaks=None, expires_date=None, source="woden", ref=None) -> tuple[int, list[str]]:
    """Store one call. Return (id, warnings). Raise ValueError for a bad side, vehicle, bucket, plan or level."""
    side = side.lower()
    if side not in SIDES:
        raise ValueError("side must be buy, call or put")
    if vehicle not in VEHICLES:
        raise ValueError("vehicle must be shares or option")
    if bucket is not None and bucket not in BUCKETS:
        raise ValueError("bucket must be safe, growth or aggressive")
    if entry_plan not in ENTRY_PLANS:
        raise ValueError("entry plan must be one or scaled")
    if side == "put" and vehicle == "shares":
        raise ValueError("a put is an option")
    direction = SIDES[side]
    ref_px = entry_px if entry_px is not None else (None if entry_lo is None or entry_hi is None else (entry_lo + entry_hi) / 2)
    warnings: list[str] = []
    if ref_px is not None:
        if cut is not None and direction * (cut - ref_px) >= 0:
            raise ValueError(f"cut level {cut:g} is on the wrong side of the entry {ref_px:g} for a {side}")
        if target is not None and direction * (target - ref_px) <= 0:
            raise ValueError(f"target {target:g} is on the wrong side of the entry {ref_px:g} for a {side}")
    for name, value in (("entry price", ref_px), ("target", target), ("cut level", cut), ("size", size_usd)):
        if value is None:
            warnings.append(f"{name} is MISSING: the call is stored, but the paper score needs it")
    now = clock.now()
    day = made_date or output.iso_ct(now)[:10]
    if ref:
        old = conn.execute("SELECT id FROM calls WHERE ref = ?", (ref,)).fetchone()
        if old:
            return old["id"], [f"call ref {ref} exists already (id {old['id']}); nothing stored"]
    cur = conn.execute(
        "INSERT INTO calls(made_at,made_date,symbol,side,vehicle,contract,horizon,conviction,setup,bucket,entry_lo,entry_hi,entry_px,target,target2,cut,"
        "size_usd,entry_plan,thesis,thesis_breaks,expires_date,origin,source,ref) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (output.iso_ct(now), day, symbol.upper(), side, vehicle, contract, horizon, conviction, setup, bucket, entry_lo, entry_hi, ref_px, target,
         target2, cut, size_usd, entry_plan, thesis, thesis_breaks, expires_date, "v2", source, ref))
    return cur.lastrowid, warnings


def paper_result(call: dict, prices: Closes) -> dict:
    """Score a call on the stock price (shares and options both). Dollars only for shares with a size; MISSING otherwise.

    Return {status: open|cut|target|no_entry|no_bars, entry, exit, pct, dollars, ended, basis}."""
    entry = call.get("entry_px")
    direction = SIDES.get(call["side"], 1)
    basis = "shares" if call["vehicle"] == "shares" else "stock level (option marks not available)"
    if entry is None:
        return {"status": "no_entry", "entry": MISSING, "pct": MISSING, "dollars": MISSING, "basis": basis}
    bars = prices.after(call["symbol"], call["made_date"])
    if not bars:
        return {"status": "no_bars", "entry": entry, "pct": MISSING, "dollars": MISSING, "basis": basis,
                "why": prices.failed.get(call["symbol"].upper(), "no finished session after the call date yet")}
    cut, target = call.get("cut"), call.get("target")
    status, exit_px, ended = "open", bars[-1]["close"], None
    for b in bars:
        hit_cut = cut is not None and ((direction > 0 and b["low"] <= cut) or (direction < 0 and b["high"] >= cut))
        hit_target = target is not None and ((direction > 0 and b["high"] >= target) or (direction < 0 and b["low"] <= target))
        if hit_cut:  # a gap through the cut fills at the open, not at the level
            gap = b["open"] is not None and direction * (b["open"] - cut) < 0
            status, exit_px, ended = "cut", (b["open"] if gap else cut), b["date"]
            break
        if hit_target:
            gap = b["open"] is not None and direction * (b["open"] - target) > 0
            status, exit_px, ended = "target", (b["open"] if gap else target), b["date"]
            break
    pct = round(direction * (exit_px - entry) / entry * 100, 2)
    dollars = MISSING
    if call["vehicle"] == "shares" and call.get("size_usd"):
        dollars = round(call["size_usd"] * pct / 100, 2)
    return {"status": status, "entry": entry, "exit": round(exit_px, 4), "pct": pct, "dollars": dollars, "ended": ended,
            "asof": bars[-1]["date"], "source": f"{prices.source} (high/low walk)", "basis": basis}
