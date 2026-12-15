"""The timing rule. Pure date logic, no network.

- before = the close of the last trading day BEFORE the report day (D-1), for BMO and AMC alike.
- after = the close of the reaction day: BMO on D gives D; AMC on D gives the next trading day after D.
- A report time that is not BMO or AMC gives no reaction day (None): the move is not guessed.

Trading days come from the bar dates when the caller has them. Else weekdays minus the NYSE holidays listed here.
"""

from datetime import date, timedelta

# NYSE full-day closes (2026 and early 2027). Half days are open days. Extend this list each year.
HOLIDAYS = frozenset(date.fromisoformat(d) for d in (
    "2026-01-01", "2026-01-19", "2026-02-16", "2026-04-03", "2026-05-25", "2026-06-19", "2026-07-03",
    "2026-09-07", "2026-11-26", "2026-12-25", "2027-01-01", "2027-01-18", "2027-02-15",
))


def is_trading_day(day: date, bar_dates: set[str] | None = None) -> bool:
    if bar_dates is not None and day.isoformat() in bar_dates:
        return True
    return day.weekday() < 5 and day not in HOLIDAYS


def next_trading_day(day: date, bar_dates: set[str] | None = None) -> date:
    """The first trading day after `day`."""
    day += timedelta(days=1)
    while not is_trading_day(day, bar_dates):
        day += timedelta(days=1)
    return day


def prev_trading_day(day: date, bar_dates: set[str] | None = None) -> date:
    """The last trading day before `day`."""
    day -= timedelta(days=1)
    while not is_trading_day(day, bar_dates):
        day -= timedelta(days=1)
    return day


def before_day(report: date, bar_dates: set[str] | None = None) -> date:
    return prev_trading_day(report, bar_dates)


def reaction_day(report: date, time: str | None, bar_dates: set[str] | None = None) -> date | None:
    """BMO (or during the session): the report day, or the next trading day when it is none. AMC: the next trading day."""
    if time == "AMC":
        return next_trading_day(report, bar_dates)
    if time in ("BMO", "DURING"):
        return report if is_trading_day(report, bar_dates) else next_trading_day(report, bar_dates)
    return None


def phases_due(report: date, time: str | None, today: date, bar_dates: set[str] | None = None) -> list[str]:
    """The phases whose snapshot day is `today` (a New York date). Both can never be due on one day."""
    due = []
    if before_day(report, bar_dates) == today:
        due.append("before")
    react = reaction_day(report, time, bar_dates)
    if react == today:
        due.append("after")
    return due
