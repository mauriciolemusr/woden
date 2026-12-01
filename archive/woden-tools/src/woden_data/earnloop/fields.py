"""Pure field maths for the earnings snapshot. No network, no clock."""

import math
import re
from dataclasses import replace
from datetime import date

from .. import techcalc
from ..bardata import Loaded
from ..commands import unusual_options

NOT_CHECKED = "not checked: "


def cut(loaded: Loaded, last_day: str) -> Loaded | None:
    """The bars up to and including `last_day`; None when there is none. A cut bar is final, so `partial` clears."""
    rows = [r for r in loaded.rows if r["date"] <= last_day]
    if not rows:
        return None
    partial = loaded.partial and rows[-1]["date"] == loaded.rows[-1]["date"]
    return replace(loaded, rows=rows, partial=partial, warnings=[])


def realized_vol_pct(closes: list[float], n: int = 20) -> float | None:
    """Annualised stdev of the last `n` daily log returns, in percent."""
    if len(closes) < n + 1:
        return None
    tail = closes[-n - 1:]
    rets = [math.log(b / a) for a, b in zip(tail, tail[1:]) if a > 0 and b > 0]
    if len(rets) < n:
        return None
    mean = sum(rets) / n
    var = sum((r - mean) ** 2 for r in rets) / (n - 1)
    return math.sqrt(var) * math.sqrt(252) * 100


def bar_fields(loaded: Loaded, day: str) -> tuple[dict, list[str]]:
    """Price, SMA20/50/200, RSI14, ATR14, volume pace, RV20 as of the close of `day`. Return (fields, notes)."""
    sub = cut(loaded, day)
    if sub is None:
        return {}, [f"{NOT_CHECKED}no bar on or before {day}"]
    tech, warnings = techcalc.compute(sub)
    last = tech["asOf"]
    notes = []
    if last != day:
        notes.append(f"close_date is {last}, not {day}: no bar for {day} yet")
    for w in warnings:
        if "is null" in w:
            notes.append(f"{NOT_CHECKED}{w}")
    out = {
        "close": tech["close"], "close_date": last,
        "sma20": tech["sma"]["20"], "sma50": tech["sma"]["50"], "sma200": tech["sma"]["200"],
        "rsi14": tech["rsi14"], "atr14": tech["atr14"], "atr_pct": tech["atrPct"],
        "volume_last": tech["volume"]["last"], "volume_avg20": tech["volume"]["avg20"], "volume_pace": tech["volume"]["ratio"],
    }
    rv = realized_vol_pct([r["close"] for r in sub.rows])
    out["rv20_pct"] = None if rv is None else round(rv, 2)
    return out, notes


def round4(value):
    return None if value is None else round(value, 4)


def move_pct(base: float | None, price: float | None) -> float | None:
    return round((price / base - 1) * 100, 2) if base and price else None


def moves(rows: list[dict], before_day: str, reaction: str) -> tuple[dict, list[str]]:
    """Reaction-day move, 5-session move and the ATR comparison. `rows` are all bars (oldest first).

    move_1d_pct: close of the reaction day against the close of the before day.
    move_5d_pct: close of the 5th session counted from the reaction day (the reaction day is session 1), same base.
    """
    by_date = {r["date"]: r["close"] for r in rows}
    notes = []
    base = by_date.get(before_day)
    out = {"before_close": round4(base), "before_close_date": before_day if base else None,
           "after_close": round4(by_date.get(reaction)), "after_close_date": reaction if reaction in by_date else None}
    if base is None:
        notes.append(f"{NOT_CHECKED}no bar for the before day {before_day}")
    if out["after_close"] is None:
        notes.append(f"{NOT_CHECKED}no bar for the reaction day {reaction} yet")
    out["move_1d_pct"] = move_pct(base, out["after_close"])
    later = sorted(d for d in by_date if d >= reaction)
    if len(later) >= 5 and reaction in by_date:
        out["move_5d_pct"], out["move_5d_date"] = move_pct(base, by_date[later[4]]), later[4]
    else:
        out["move_5d_pct"], out["move_5d_date"] = None, None
        notes.append(f"{NOT_CHECKED}5-day move: only {len(later)} session(s) from {reaction} so far")
    return out, notes


def straddle(rows: list[dict], near: float | None) -> dict | None:
    """The ATM straddle: the strike nearest `near`, call mid + put mid. None without a two-sided quote on both legs."""
    strikes = {r["strike"] for r in rows if r["strike"] is not None}
    if near is None or not strikes:
        return None
    strike = min(strikes, key=lambda s: abs(s - near))
    legs = {r["type"]: r for r in rows if r["strike"] == strike}
    call, put = legs.get("CALL"), legs.get("PUT")
    if not call or not put or not call["mid"] or not put["mid"] or not (call["bid"] and put["bid"]):
        return None
    mid = round(call["mid"] + put["mid"], 4)
    return {"strike": strike, "mid": mid, "movePct": round(mid / near * 100, 2)}


def option_fields(chain: dict, price: float | None, today: date) -> tuple[dict, list[str]]:
    """Implied move, ATM IV, put/call volume and OI of ONE expiry (reuses `unusual-options` maths)."""
    summary, rows = unusual_options.expiry_block(chain, today)
    near = price if price else summary.get("nearPrice") or chain.get("nearPrice")
    notes = []
    sd = straddle(rows, near)
    atm = summary.get("atm") or {}
    out = {
        "opt_expiry": chain["date"], "opt_price": near,
        "straddle_mid": sd["mid"] if sd else None, "implied_move_pct": sd["movePct"] if sd else None,
        "atm_iv_pct": atm.get("meanIvPct"),
        "call_volume": summary["callVolume"], "put_volume": summary["putVolume"],
        "call_oi": summary["callOpenInterest"], "put_oi": summary["putOpenInterest"],
        "pc_vol_ratio": summary["putCallVolumeRatio"],
        "pc_oi_ratio": round(summary["putOpenInterest"] / summary["callOpenInterest"], 2) if summary["callOpenInterest"] else None,
    }
    if sd is None:
        notes.append(f"{NOT_CHECKED}implied move: no two-sided ATM quote on {chain['date']}")
    if out["atm_iv_pct"] is None:
        notes.append(f"{NOT_CHECKED}ATM IV: no IV at the ATM strike on {chain['date']}")
    return out, notes


_GUIDE_UP = re.compile(r"\b(rais(?:es|ed|ing)|increas(?:es|ed|ing)|boost(?:s|ed)|lift(?:s|ed)|rais\w+)\b[^.]{0,80}?\b(guidance|outlook|forecast|expectations|targets?)\b"
                       r"|\b(guidance|outlook|forecast)\b[^.]{0,60}?\b(rais(?:ed)|increased|higher|above)\b", re.I)
_GUIDE_DOWN = re.compile(r"\b(lower(?:s|ed|ing)|reduc(?:es|ed|ing)|cut(?:s|ting)?|trim(?:s|med)|withdr(?:aws|ew|awn)|suspend(?:s|ed))\b[^.]{0,80}?\b(guidance|outlook|forecast|expectations|targets?)\b"
                         r"|\b(guidance|outlook|forecast)\b[^.]{0,60}?\b(lowered|reduced|cut|below|withdrawn)\b", re.I)


def guide_from_text(text: str) -> str:
    """HEURISTIC. 'up', 'down' or 'unknown' from keywords in the press release. Both or none gives 'unknown'."""
    up, down = bool(_GUIDE_UP.search(text)), bool(_GUIDE_DOWN.search(text))
    return "up" if up and not down else "down" if down and not up else "unknown"


def eps_vs_consensus(row: dict | None) -> dict:
    if not row:
        return {}
    return {"eps_actual": row.get("epsActual"), "eps_consensus": row.get("epsConsensus"), "eps_surprise_pct": row.get("surprisePct")}
