"""Trigger rules T1 to T8 (design 2.4). Pure functions: they read numbers and return candidates; they place nothing.

A candidate has a type, a level key (for the "one trigger per type per name per level per day" rule), a direction
("up", "down" or "none"), a strong flag, one plain summary line and the numbers with asOf and source.
"""

from dataclasses import dataclass, field

from . import rules, schedule


@dataclass
class Candidate:
    type: str
    level_key: str
    direction: str
    strong: bool
    summary: str
    data: dict = field(default_factory=dict)


def _sign(x) -> str:
    return "none" if x is None or x == 0 else ("up" if x > 0 else "down")


def _pct(x) -> float:
    return round(x * 100, 2)


def _data(tick: dict, **more) -> dict:
    keep = {k: tick.get(k) for k in ("last", "day_move", "move_15", "range_pos", "pace", "vs_sector", "vs_market", "spread", "volume")}
    return {**keep, "asOf": tick.get("as_of"), "source": tick.get("source"), "slot": tick.get("slot"), **more}


def _atr_pct(base: dict) -> float | None:
    atr, close = base.get("atr"), base.get("close")
    return atr / close * 100 if atr and close else None


def t1(sym, tick, prev, base, levels) -> list[Candidate]:
    """Level cross: past a level by 0.25 ATR on one sweep, or past it on 2 sweeps in a row. A cross needs the prior close on the other side."""
    last, pclose, atr = tick.get("last"), tick.get("prev_close"), base.get("atr")
    if last is None or pclose is None:
        return []
    prev_last = prev.get("last") if prev else None
    out: list[Candidate] = []
    strong = (tick.get("pace") or 0) >= rules.T1_PACE_STRONG
    for lv in levels:
        p = lv["price"]
        for direction, side_ok, past, far in (
            ("up", pclose < p, last > p, atr and last >= p + rules.T1_ATR * atr),
            ("down", pclose > p, last < p, atr and last <= p - rules.T1_ATR * atr),
        ):
            if not (side_ok and past):
                continue
            two = prev_last is not None and ((prev_last > p) if direction == "up" else (prev_last < p))
            if not (far or two):
                continue
            dist = (last - p) / atr if atr else None
            word = "above" if direction == "up" else "below"
            out.append(Candidate(
                "T1", lv["key"], direction, strong,
                f"{sym} level cross {direction}: last {last:g} {word} {lv['label']} {p:g}"
                + (f" by {abs(dist):.2f} ATR" if dist is not None else "") + (f", pace {tick['pace']:.1f}" if tick.get("pace") else ""),
                _data(tick, level=p, levelLabel=lv["label"], distAtr=None if dist is None else round(dist, 2), twoSweeps=bool(two and not far)),
            ))
    return out


def t2(sym, tick, base, entry) -> list[Candidate]:
    """Entry zone: inside the entry range of an armed setup, or at the "wait for" level (within 0.25 ATR). Always strong."""
    last, atr = tick.get("last"), base.get("atr")
    if last is None or not isinstance(entry, dict):
        return []
    side = str(entry.get("side") or "").lower()
    direction = "up" if side in ("call", "buy", "long", "up") else "down" if side in ("put", "short", "down") else "none"
    out = []
    rng = entry.get("entry")
    if isinstance(rng, dict) and isinstance(rng.get("lo"), (int, float)) and isinstance(rng.get("hi"), (int, float)):
        if rng["lo"] <= last <= rng["hi"]:
            out.append(Candidate("T2", "entry", direction, True, f"{sym} entry zone: last {last:g} inside {rng['lo']:g} to {rng['hi']:g}",
                                 _data(tick, entryLo=rng["lo"], entryHi=rng["hi"])))
    wait = entry.get("wait_for")
    if isinstance(wait, (int, float)) and wait > 0 and atr and abs(last - wait) <= rules.T2_ATR * atr:
        out.append(Candidate("T2", "wait_for", direction, True, f"{sym} at the wait-for level {wait:g}: last {last:g}",
                             _data(tick, waitFor=wait)))
    return out


def t3(sym, tick, base, minute: int) -> list[Candidate]:
    """Volume pace. Before 09:00 CT the numbers are 3.0 and 4.0. No volume trigger at 08:35."""
    pace, dm = tick.get("pace"), tick.get("day_move")
    if pace is None or dm is None or minute <= schedule.minutes("08:35"):
        return []
    early = minute < schedule.minutes("09:00")
    with_move, alone = (rules.T3_PRE_PACE, rules.T3_PRE_PACE_ALONE) if early else (rules.T3_PACE, rules.T3_PACE_ALONE)
    atrp, move = _atr_pct(base), abs(dm) * 100
    ok = pace >= alone or (atrp is not None and pace >= with_move and move >= rules.T3_MOVE_ATR * atrp)
    if not ok:
        return []
    strong = pace >= rules.T3_STRONG_PACE and atrp is not None and move >= rules.T3_STRONG_MOVE_ATR * atrp
    return [Candidate("T3", "pace", _sign(dm), strong, f"{sym} volume pace {pace:.1f} with day move {_pct(dm):+g}%", _data(tick))]


def t4(sym, tick, base) -> list[Candidate]:
    """Day move 1.5 x ATR% and 2% or more. Without an ATR only 5% or more counts."""
    dm = tick.get("day_move")
    if dm is None:
        return []
    atrp, move = _atr_pct(base), abs(dm) * 100
    strong = move >= rules.T4_STRONG_PCT or (atrp is not None and move >= rules.T4_STRONG_ATR * atrp)
    ok = strong or (atrp is not None and move >= rules.T4_ATR * atrp and move >= rules.T4_MIN_PCT)
    return [Candidate("T4", "move", _sign(dm), strong, f"{sym} day move {_pct(dm):+g}%", _data(tick, atrPct=None if atrp is None else round(atrp, 2)))] if ok else []


def t5(sym, tick, base, gap_min) -> list[Candidate]:
    """Fast move: 15-minute move 0.75 x ATR% and 1.5% or more. 3% or more is strong and asks for a news search."""
    m = tick.get("move_15")
    if m is None or gap_min is None or gap_min > rules.T5_MAX_GAP_MIN:
        return []
    atrp, move = _atr_pct(base), abs(m) * 100
    strong = move >= rules.T5_STRONG_PCT
    ok = strong or (atrp is not None and move >= rules.T5_ATR * atrp and move >= rules.T5_MIN_PCT)
    if not ok:
        return []
    return [Candidate("T5", "fast", _sign(m), strong, f"{sym} fast move {_pct(m):+g}% in {gap_min} minutes" + (" (news search)" if strong else ""),
                      _data(tick, move=_pct(m), minutes=gap_min, newsSearch=strong))]


def t6(sym, tick, base, sector_fund, sector_move, market_move) -> list[Candidate]:
    """Move vs sector and market."""
    dm, vs = tick.get("day_move"), tick.get("vs_sector")
    if dm is None or vs is None or sector_move is None:
        return []
    atrp = _atr_pct(base)
    gap_pts = abs(vs) * 100
    gap_ok = gap_pts >= rules.T6_POINTS and atrp is not None and gap_pts >= rules.T6_ATR * atrp
    against = dm * sector_move < 0 and abs(dm) * 100 >= rules.T6_AGAINST_PCT and abs(sector_move) * 100 >= rules.T6_AGAINST_PCT
    if not (gap_ok or against):
        return []
    vm = tick.get("vs_market")
    strong = vm is not None and abs(vm) * 100 >= rules.T6_POINTS and vm * vs > 0
    return [Candidate("T6", f"sector:{sector_fund}", _sign(vs if gap_ok else dm), strong,
                      f"{sym} {_pct(dm):+g}% vs {sector_fund} {_pct(sector_move):+g}% (gap {_pct(vs):+g} points)", _data(tick, sectorFund=sector_fund, sectorMove=_pct(sector_move)))]


def t6s(fund, tick, market_move, names) -> list[Candidate]:
    """Sector move: the sector fund moves 1.5% or more and 1.0 point or more vs SPY. One trigger for the sector."""
    dm = tick.get("day_move")
    if fund == rules.MARKET or dm is None or market_move is None:
        return []
    if abs(dm) * 100 >= rules.T6S_PCT and abs(dm - market_move) * 100 >= rules.T6S_VS_SPY:
        return [Candidate("T6s", "sector", _sign(dm), abs(dm) * 100 >= rules.T6S_STRONG_PCT,
                          f"sector {fund} {_pct(dm):+g}% ({_pct(dm - market_move):+g} points vs SPY); names: {', '.join(names) or 'none'}",
                          _data(tick, names=names))]
    return []


def t7(sym, tick, base, levels) -> list[Candidate]:
    """Gap: at the open (08:35) or pre-market, 2% or more from the prior close and 1 x ATR% or more."""
    pclose = tick.get("prev_close")
    price = tick.get("open") if tick.get("session") == "regular" and tick.get("open") else tick.get("last")
    if pclose is None or price is None:
        return []
    g = price / pclose - 1
    atrp, move = _atr_pct(base), abs(g) * 100
    through = any(min(pclose, price) < lv["price"] < max(pclose, price) for lv in levels)
    big = move >= rules.T7_STRONG_PCT
    ok = big or (move >= rules.T7_PCT and atrp is not None and move >= rules.T7_ATR * atrp)
    if not ok:
        return []
    strong = big or through
    return [Candidate("T7", "gap:strong" if strong else "gap", _sign(g), strong,
                      f"{sym} gap {_pct(g):+g}% from the prior close {pclose:g}" + (" through a level" if through else ""),
                      _data(tick, gapPct=_pct(g), throughLevel=through, priceUsed=price))]


def t8(sym, tick, held: bool, tier: str, news_id: str, moved: float | None) -> list[Candidate]:
    """News hit from news-watch. Strong when the name is held, the tag is top tier, or the price moved 2% or more since the news."""
    strong = bool(held or tier == "top" or (moved is not None and abs(moved) >= 0.02))
    return [Candidate("T8", f"news:{news_id}", _sign(moved), strong,
                      f"{sym} news hit ({tier} tier)" + (f", price {_pct(moved):+g}% since the news" if moved is not None else ""),
                      _data(tick, tier=tier, held=held, sinceNewsPct=None if moved is None else _pct(moved)))]
