"""US market session helpers. Weekdays only; holidays and half days are not modelled.

The regular session runs 09:30 to 16:00 New York time. These helpers decide
whether a bar is partial and whether cached bars are still good.
"""

from datetime import date, datetime, time, timedelta

from .output import NY

OPEN = time(9, 30)
CLOSE = time(16, 0)


def session_end(day: date) -> datetime:
    return datetime.combine(day, CLOSE, tzinfo=NY)


def is_open(moment: datetime) -> bool:
    local = moment.astimezone(NY)
    return local.weekday() < 5 and OPEN <= local.time() < CLOSE


def last_close_before(moment: datetime) -> datetime:
    """The most recent weekday 16:00 New York time at or before `moment`."""
    local = moment.astimezone(NY)
    day = local.date()
    if local.weekday() < 5 and local.time() >= CLOSE:
        return session_end(day)
    day -= timedelta(days=1)
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return session_end(day)
