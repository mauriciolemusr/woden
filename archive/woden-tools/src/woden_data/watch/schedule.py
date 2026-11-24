"""The sweep times (CT) and the market calendar (design 2.3). 28 in-session slots, 8 outside, on a normal day.

Holidays and early closes: the list below is a stop-gap until the holiday list of lane L1 is merged.
"""

import datetime as dt
from zoneinfo import ZoneInfo

from . import rules

CT = ZoneInfo("America/Chicago")

PRE = ("07:00", "07:30", "08:00", "08:20")
REGULAR = ("08:35", "08:45") + tuple(f"{h:02d}:{m:02d}" for h in range(9, 15) for m in (0, 15, 30, 45)) + ("14:55", "15:05")
POST = ("15:30", "16:15", "17:00", "18:30")
CLOSE_CHECK_SLOT = "14:45"
CLOSE_PRINT_SLOT = "15:05"

HOLIDAYS = {dt.date(2026, *md) for md in ((1, 1), (1, 19), (2, 16), (4, 3), (5, 25), (6, 19), (7, 3), (9, 7), (11, 26), (12, 25))}
EARLY_CLOSE = {dt.date(2026, 11, 27), dt.date(2026, 12, 24)}  # 12:00 CT
EARLY_REGULAR = tuple(s for s in REGULAR if s <= "11:45") + ("11:55", "12:05")


def minutes(slot: str) -> int:
    h, m = slot.split(":")
    return int(h) * 60 + int(m)


def day_kind(day: dt.date) -> str:
    if day.weekday() >= 5 or day in HOLIDAYS:
        return "closed"
    return "early" if day in EARLY_CLOSE else "open"


def slots_for(day: dt.date) -> list[tuple[str, str]]:
    """[(slot, session)] for the day. A closed day has none."""
    kind = day_kind(day)
    if kind == "closed":
        return []
    regular = EARLY_REGULAR if kind == "early" else REGULAR
    out = [(s, "pre") for s in PRE] + [(s, "regular") for s in regular]
    if kind == "open":
        out += [(s, "post") for s in POST]
    return out


def close_check_slot(day: dt.date) -> str:
    return "11:45" if day_kind(day) == "early" else CLOSE_CHECK_SLOT


def close_print_slot(day: dt.date) -> str:
    return "12:05" if day_kind(day) == "early" else CLOSE_PRINT_SLOT


def to_ct(moment: dt.datetime) -> dt.datetime:
    return moment.astimezone(CT)


def find_slot(now_ct: dt.datetime, tolerance: int = rules.SWEEP_TOLERANCE_MIN) -> tuple[str, str] | None:
    """The slot nearest to `now_ct` within the tolerance, else None."""
    here = now_ct.hour * 60 + now_ct.minute
    best = None
    for slot, session in slots_for(now_ct.date()):
        gap = abs(minutes(slot) - here)
        if gap <= tolerance and (best is None or gap < best[0]):
            best = (gap, slot, session)
    return (best[1], best[2]) if best else None


def session_of(day: dt.date, slot: str) -> str | None:
    for s, session in slots_for(day):
        if s == slot:
            return session
    return None
