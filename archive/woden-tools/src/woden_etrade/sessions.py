"""US market calendar and session word: pre | regular | post | closed.

All times are New York. Holidays follow the NYSE rules, computed for any year:
New Year's Day, Martin Luther King Jr. Day, Presidents' Day, Good Friday, Memorial Day,
Juneteenth, Independence Day, Labor Day, Thanksgiving, Christmas. A holiday on a Saturday
moves to the Friday before; on a Sunday it moves to the Monday after. The one exception:
New Year's Day on a Saturday does not move (the market is open on the Friday).
Early close at 13:00: the day after Thanksgiving, Dec 24, and Jul 3 (when each is a trading day
and, for Jul 3 and Dec 24, a weekday).

Extended hours follow E*TRADE: pre-market 07:00-09:30, after-hours 16:00-20:00.
"""

from datetime import date, datetime, time, timedelta

from .tokens import NY

PRE_OPEN = time(7, 0)
OPEN = time(9, 30)
CLOSE = time(16, 0)
EARLY_CLOSE = time(13, 0)
POST_END = time(20, 0)

PRE, REGULAR, POST, CLOSED = "pre", "regular", "post", "closed"


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    """The n-th `weekday` (Mon=0) of the month. n=-1 gives the last one."""
    if n > 0:
        first = date(year, month, 1)
        return first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (n - 1))
    nxt = date(year + (month == 12), month % 12 + 1, 1)
    last = nxt - timedelta(days=1)
    return last - timedelta(days=(last.weekday() - weekday) % 7)


def _easter(year: int) -> date:
    """Western Easter Sunday (anonymous Gregorian algorithm)."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    el = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * el) // 451
    month = (h + el - 7 * m + 114) // 31
    day = (h + el - 7 * m + 114) % 31 + 1
    return date(year, month, day)


def _observed(day: date) -> date | None:
    if day.weekday() == 5:
        return day - timedelta(days=1)
    if day.weekday() == 6:
        return day + timedelta(days=1)
    return day


def holidays(year: int) -> dict[date, str]:
    """Full-day closures that fall in `year`."""
    out: dict[date, str] = {}

    def put(day: date | None, name: str) -> None:
        if day is not None and day.year == year:
            out[day] = name

    new_year = date(year, 1, 1)
    put(None if new_year.weekday() == 5 else _observed(new_year), "New Year's Day")
    put(_nth_weekday(year, 1, 0, 3), "Martin Luther King Jr. Day")
    put(_nth_weekday(year, 2, 0, 3), "Presidents' Day")
    put(_easter(year) - timedelta(days=2), "Good Friday")
    put(_nth_weekday(year, 5, 0, -1), "Memorial Day")
    put(_observed(date(year, 6, 19)), "Juneteenth")
    put(_observed(date(year, 7, 4)), "Independence Day")
    put(_nth_weekday(year, 9, 0, 1), "Labor Day")
    put(_nth_weekday(year, 11, 3, 4), "Thanksgiving Day")
    put(_observed(date(year, 12, 25)), "Christmas Day")
    # New Year's Day of the next year on a Saturday: the market is open on Dec 31. Nothing to add.
    return out


def holiday_name(day: date) -> str | None:
    return holidays(day.year).get(day)


def is_trading_day(day: date) -> bool:
    return day.weekday() < 5 and holiday_name(day) is None


def is_early_close(day: date) -> bool:
    if not is_trading_day(day):
        return False
    thanksgiving = _nth_weekday(day.year, 11, 3, 4)
    return day == thanksgiving + timedelta(days=1) or (day.month, day.day) in ((12, 24), (7, 3))


def session_of(moment: datetime) -> str:
    """pre | regular | post | closed for an aware moment."""
    local = moment.astimezone(NY)
    day, clock_time = local.date(), local.time()
    if not is_trading_day(day):
        return CLOSED
    close = EARLY_CLOSE if is_early_close(day) else CLOSE
    if OPEN <= clock_time < close:
        return REGULAR
    if PRE_OPEN <= clock_time < OPEN:
        return PRE
    if close <= clock_time < POST_END:
        return POST
    return CLOSED


def day_status(day: date) -> dict:
    """What the calendar says about one day: for `woden-etrade calendar` style checks and tests."""
    name = holiday_name(day)
    return {
        "date": day.isoformat(),
        "weekday": day.strftime("%A"),
        "tradingDay": is_trading_day(day),
        "holiday": name,
        "earlyClose": is_early_close(day),
        "session": session_of(datetime.combine(day, time(12, 0), tzinfo=NY)),
    }


def data_date(moment: datetime) -> date:
    """The trading day the market data of `moment` belongs to.

    Before 09:30 New York, on a weekend or on a holiday, the data is still the last session's.
    """
    local = moment.astimezone(NY)
    day = local.date()
    if is_trading_day(day) and local.time() >= OPEN:
        return day
    day -= timedelta(days=1)
    while not is_trading_day(day):
        day -= timedelta(days=1)
    return day
