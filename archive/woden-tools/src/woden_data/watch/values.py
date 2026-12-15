"""Values the code computes on each sweep for each name (design 2.3). Pure functions; None = MISSING."""

from . import pace as pace_mod
from . import schedule


def ratio(a, b):
    if a is None or not b:
        return None
    return a / b - 1


def spread(bid, ask):
    """(ask - bid) / mid. None when a side is missing or the book is crossed."""
    if bid is None or ask is None or ask < bid:
        return None
    mid = (bid + ask) / 2
    return (ask - bid) / mid if mid > 0 else None


def range_position(last, low, high):
    if last is None or low is None or high is None or high <= low:
        return None
    return min(1.0, max(0.0, (last - low) / (high - low)))


def compute(row: dict, history: list[dict], base: dict | None, slot: str, regular: bool,
            sector_move: float | None, market_move: float | None, curve=None, early: bool = False) -> dict:
    """Fill the computed fields of one tick row. `history` = earlier ticks of the same day for this name (by slot).

    Moves are fractions (0.02 = 2%). Pace needs the regular session, the 20-day volume of `base`, and a normal-length day.
    """
    last = row.get("last")
    out = {
        "day_move": ratio(last, row.get("prev_close")),
        "move_open": ratio(last, row.get("open")),
        "range_pos": range_position(last, row.get("day_low"), row.get("day_high")),
        "spread": spread(row.get("bid"), row.get("ask")),
        "move_15": None, "move_30": None, "pace": None, "vs_sector": None, "vs_market": None,
    }
    good = [h for h in history if h.get("last") is not None and h.get("status") in ("OK", "DELAYED")]
    if good:
        out["move_15"] = ratio(last, good[-1]["last"])
    if len(good) >= 2:
        out["move_30"] = ratio(last, good[-2]["last"])
    if regular and not early and base:
        out["pace"] = pace_mod.pace(row.get("volume"), base.get("avgVol20"), schedule.minutes(slot), curve or pace_mod.START_CURVE)
    if out["day_move"] is not None:
        if sector_move is not None:
            out["vs_sector"] = out["day_move"] - sector_move
        if market_move is not None:
            out["vs_market"] = out["day_move"] - market_move
    return out


def gap_minutes(slot: str, history: list[dict]) -> int | None:
    """Minutes between this slot and the last good sweep before it."""
    for h in reversed(history):
        if h.get("last") is not None:
            return schedule.minutes(slot) - schedule.minutes(h["slot"])
    return None


def distance_atr(last, level, atr):
    """(Last - level) / ATR."""
    if last is None or level is None or not atr:
        return None
    return (last - level) / atr
