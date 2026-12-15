"""Volume pace: day volume against the usual volume at this time of day (design 2.3)."""

from statistics import median

from . import rules, schedule

# usual share of the day's volume by time (CT); 08:30 (the open) is 0
START_CURVE = [
    (schedule.minutes(t), s / 100)
    for t, s in (
        ("08:30", 0), ("08:45", 6), ("09:00", 11), ("09:30", 19), ("10:00", 26), ("10:30", 32), ("11:00", 37),
        ("12:00", 46), ("13:00", 55), ("14:00", 66), ("14:30", 75), ("14:45", 81), ("15:05", 100),
    )
]


def share(minute: int, curve: list[tuple[int, float]] = START_CURVE) -> float | None:
    """Straight-line reading of the curve. None before the open."""
    if minute < curve[0][0]:
        return None
    if minute >= curve[-1][0]:
        return curve[-1][1]
    for (m0, s0), (m1, s1) in zip(curve, curve[1:]):
        if m0 <= minute <= m1:
            return s0 + (s1 - s0) * (minute - m0) / (m1 - m0)
    return None


def pace(volume, avg20, minute: int, curve: list[tuple[int, float]] = START_CURVE) -> float | None:
    """Day volume / (20-day average volume x usual share). None when an input is missing."""
    usual = share(minute, curve)
    if volume is None or not avg20 or avg20 <= 0 or not usual or usual <= 0:
        return None
    return volume / (avg20 * usual)


def own_curve(samples: dict[str, dict[str, int]], min_days: int = rules.OWN_CURVE_DAYS) -> list[tuple[int, float]] | None:
    """The median curve of one name. `samples` = {day: {slot: day volume}}; a day counts when it holds the close print.

    Returns None under `min_days` finished sessions: the starting curve stays in use.
    """
    shares: dict[int, list[float]] = {}
    days = 0
    for per_slot in samples.values():
        final = per_slot.get(schedule.CLOSE_PRINT_SLOT)
        if not final or final <= 0:
            continue
        days += 1
        for slot, volume in per_slot.items():
            shares.setdefault(schedule.minutes(slot), []).append(min(volume / final, 1.0))
    if days < min_days:
        return None
    points = sorted((m, median(v)) for m, v in shares.items() if len(v) >= max(5, min_days // 2))
    if len(points) < 4:
        return None
    return [(schedule.minutes("08:30"), 0.0)] + points
