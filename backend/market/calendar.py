"""
Woden Trading Assistant - Market Calendar

NYSE market hours, holidays, and trading session management.
Uses the `holidays` library for accurate NYSE holiday data.
"""

import logging
from datetime import date, datetime, time, timedelta
from typing import Optional
from zoneinfo import ZoneInfo

import holidays

from backend.models.market import MarketStatus
from backend.models.enums import MarketSession

logger = logging.getLogger(__name__)

# NYSE timezone
NYSE_TZ = ZoneInfo("America/New_York")

# Market hours (Eastern Time)
PRE_MARKET_OPEN = time(4, 0)  # 4:00 AM ET
MARKET_OPEN = time(9, 30)  # 9:30 AM ET
MARKET_CLOSE = time(16, 0)  # 4:00 PM ET
AFTER_HOURS_CLOSE = time(20, 0)  # 8:00 PM ET

# Early close time (some holidays)
EARLY_CLOSE = time(13, 0)  # 1:00 PM ET


class MarketCalendar:
    """
    NYSE market calendar with holiday and trading hours support.

    Features:
    - Accurate NYSE holiday detection using `holidays` library
    - Pre-market, regular, and after-hours session detection
    - Early close handling (e.g., day before Thanksgiving)
    - Next open/close time calculations
    """

    def __init__(self, year_range: int = 5):
        """
        Initialize the market calendar.

        Args:
            year_range: Number of years to pre-load holidays (before and after current year)
        """
        self._year_range = year_range
        self._holidays = self._load_holidays()
        self._early_close_dates = self._get_early_close_dates()

    def _load_holidays(self) -> holidays.NYSE:
        """Load NYSE holidays for the configured year range."""
        current_year = date.today().year
        years = range(current_year - self._year_range, current_year + self._year_range + 1)
        return holidays.NYSE(years=years)

    def _get_early_close_dates(self) -> set[date]:
        """
        Get dates with early market close.

        NYSE typically closes early (1 PM ET) on:
        - Day before Independence Day (if July 4 is weekday)
        - Black Friday (day after Thanksgiving)
        - Christmas Eve (if Dec 24 is weekday)
        """
        early_closes = set()
        current_year = date.today().year

        for year in range(current_year - self._year_range, current_year + self._year_range + 1):
            # Black Friday (day after Thanksgiving)
            # Thanksgiving is 4th Thursday of November
            nov_1 = date(year, 11, 1)
            thanksgiving_offset = (3 - nov_1.weekday()) % 7 + 21  # 4th Thursday
            thanksgiving = nov_1 + timedelta(days=thanksgiving_offset)
            black_friday = thanksgiving + timedelta(days=1)
            early_closes.add(black_friday)

            # Day before July 4th (if July 3 is a weekday)
            july_3 = date(year, 7, 3)
            if july_3.weekday() < 5:  # Not weekend
                early_closes.add(july_3)

            # Christmas Eve (if Dec 24 is a weekday)
            dec_24 = date(year, 12, 24)
            if dec_24.weekday() < 5:  # Not weekend
                early_closes.add(dec_24)

        return early_closes

    def is_holiday(self, check_date: date) -> bool:
        """
        Check if a date is an NYSE holiday.

        Args:
            check_date: Date to check

        Returns:
            True if holiday, False otherwise
        """
        return check_date in self._holidays

    def get_holiday_name(self, check_date: date) -> Optional[str]:
        """
        Get the name of a holiday for a date.

        Args:
            check_date: Date to check

        Returns:
            Holiday name or None if not a holiday
        """
        return self._holidays.get(check_date)

    def is_early_close(self, check_date: date) -> bool:
        """
        Check if a date has early market close.

        Args:
            check_date: Date to check

        Returns:
            True if early close, False otherwise
        """
        return check_date in self._early_close_dates

    def is_trading_day(self, check_date: date) -> bool:
        """
        Check if a date is a trading day.

        Args:
            check_date: Date to check

        Returns:
            True if trading day, False if weekend or holiday
        """
        # Weekend check
        if check_date.weekday() >= 5:
            return False

        # Holiday check
        if self.is_holiday(check_date):
            return False

        return True

    def get_market_close_time(self, check_date: date) -> time:
        """
        Get the market close time for a date.

        Args:
            check_date: Date to check

        Returns:
            Close time (may be early close)
        """
        if self.is_early_close(check_date):
            return EARLY_CLOSE
        return MARKET_CLOSE

    def get_session(self, dt: Optional[datetime] = None) -> MarketSession:
        """
        Get the current market session.

        Args:
            dt: Datetime to check (defaults to now)

        Returns:
            MarketSession enum value
        """
        if dt is None:
            dt = datetime.now(NYSE_TZ)
        elif dt.tzinfo is None:
            dt = dt.replace(tzinfo=NYSE_TZ)
        else:
            dt = dt.astimezone(NYSE_TZ)

        current_date = dt.date()
        current_time = dt.time()

        # Check if trading day
        if not self.is_trading_day(current_date):
            return MarketSession.CLOSED

        close_time = self.get_market_close_time(current_date)
        after_hours_close = AFTER_HOURS_CLOSE

        # Determine session based on time
        if current_time < PRE_MARKET_OPEN:
            return MarketSession.CLOSED
        elif current_time < MARKET_OPEN:
            return MarketSession.PRE_MARKET
        elif current_time < close_time:
            return MarketSession.REGULAR
        elif current_time < after_hours_close:
            return MarketSession.AFTER_HOURS
        else:
            return MarketSession.CLOSED

    def is_market_open(self, dt: Optional[datetime] = None) -> bool:
        """
        Check if the regular market session is open.

        Args:
            dt: Datetime to check (defaults to now)

        Returns:
            True if regular session is open
        """
        return self.get_session(dt) == MarketSession.REGULAR

    def is_any_session_open(self, dt: Optional[datetime] = None) -> bool:
        """
        Check if any trading session is open (pre-market, regular, or after-hours).

        Args:
            dt: Datetime to check (defaults to now)

        Returns:
            True if any session is open
        """
        session = self.get_session(dt)
        return session in (
            MarketSession.PRE_MARKET,
            MarketSession.REGULAR,
            MarketSession.AFTER_HOURS,
        )

    def get_next_open(self, from_dt: Optional[datetime] = None) -> datetime:
        """
        Get the next market open time.

        Args:
            from_dt: Start datetime (defaults to now)

        Returns:
            Next market open datetime
        """
        if from_dt is None:
            from_dt = datetime.now(NYSE_TZ)
        elif from_dt.tzinfo is None:
            from_dt = from_dt.replace(tzinfo=NYSE_TZ)
        else:
            from_dt = from_dt.astimezone(NYSE_TZ)

        current_date = from_dt.date()
        current_time = from_dt.time()

        # Check if market opens today
        if self.is_trading_day(current_date) and current_time < MARKET_OPEN:
            return datetime.combine(current_date, MARKET_OPEN, tzinfo=NYSE_TZ)

        # Find next trading day
        next_date = current_date + timedelta(days=1)
        while not self.is_trading_day(next_date):
            next_date += timedelta(days=1)

        return datetime.combine(next_date, MARKET_OPEN, tzinfo=NYSE_TZ)

    def get_next_close(self, from_dt: Optional[datetime] = None) -> datetime:
        """
        Get the next market close time.

        Args:
            from_dt: Start datetime (defaults to now)

        Returns:
            Next market close datetime
        """
        if from_dt is None:
            from_dt = datetime.now(NYSE_TZ)
        elif from_dt.tzinfo is None:
            from_dt = from_dt.replace(tzinfo=NYSE_TZ)
        else:
            from_dt = from_dt.astimezone(NYSE_TZ)

        current_date = from_dt.date()
        current_time = from_dt.time()
        close_time = self.get_market_close_time(current_date)

        # Check if market closes today (and hasn't closed yet)
        if self.is_trading_day(current_date) and current_time < close_time:
            return datetime.combine(current_date, close_time, tzinfo=NYSE_TZ)

        # Find next trading day
        next_date = current_date + timedelta(days=1)
        while not self.is_trading_day(next_date):
            next_date += timedelta(days=1)

        next_close_time = self.get_market_close_time(next_date)
        return datetime.combine(next_date, next_close_time, tzinfo=NYSE_TZ)

    def get_trading_days(
        self, start_date: date, end_date: date
    ) -> list[date]:
        """
        Get list of trading days in a date range.

        Args:
            start_date: Start of range (inclusive)
            end_date: End of range (inclusive)

        Returns:
            List of trading days
        """
        trading_days = []
        current = start_date

        while current <= end_date:
            if self.is_trading_day(current):
                trading_days.append(current)
            current += timedelta(days=1)

        return trading_days

    def get_previous_trading_day(
        self, from_date: Optional[date] = None
    ) -> date:
        """
        Get the previous trading day.

        Args:
            from_date: Date to start from (defaults to today)

        Returns:
            Previous trading day
        """
        if from_date is None:
            from_date = date.today()

        check_date = from_date - timedelta(days=1)
        while not self.is_trading_day(check_date):
            check_date -= timedelta(days=1)

        return check_date

    def get_next_trading_day(
        self, from_date: Optional[date] = None
    ) -> date:
        """
        Get the next trading day.

        Args:
            from_date: Date to start from (defaults to today)

        Returns:
            Next trading day
        """
        if from_date is None:
            from_date = date.today()

        check_date = from_date + timedelta(days=1)
        while not self.is_trading_day(check_date):
            check_date += timedelta(days=1)

        return check_date

    def time_until_open(self, from_dt: Optional[datetime] = None) -> timedelta:
        """
        Get time until next market open.

        Args:
            from_dt: Start datetime (defaults to now)

        Returns:
            Timedelta until next open
        """
        if from_dt is None:
            from_dt = datetime.now(NYSE_TZ)
        elif from_dt.tzinfo is None:
            from_dt = from_dt.replace(tzinfo=NYSE_TZ)
        else:
            from_dt = from_dt.astimezone(NYSE_TZ)

        next_open = self.get_next_open(from_dt)
        return next_open - from_dt

    def time_until_close(self, from_dt: Optional[datetime] = None) -> timedelta:
        """
        Get time until next market close.

        Args:
            from_dt: Start datetime (defaults to now)

        Returns:
            Timedelta until next close
        """
        if from_dt is None:
            from_dt = datetime.now(NYSE_TZ)
        elif from_dt.tzinfo is None:
            from_dt = from_dt.replace(tzinfo=NYSE_TZ)
        else:
            from_dt = from_dt.astimezone(NYSE_TZ)

        next_close = self.get_next_close(from_dt)
        return next_close - from_dt

    def get_market_status(self, dt: Optional[datetime] = None) -> MarketStatus:
        """
        Get comprehensive market status.

        Args:
            dt: Datetime to check (defaults to now)

        Returns:
            MarketStatus object with all relevant information
        """
        if dt is None:
            dt = datetime.now(NYSE_TZ)
        elif dt.tzinfo is None:
            dt = dt.replace(tzinfo=NYSE_TZ)
        else:
            dt = dt.astimezone(NYSE_TZ)

        session = self.get_session(dt)
        is_open = session == MarketSession.REGULAR

        # Calculate next open/close
        next_open = None
        next_close = None

        if session == MarketSession.CLOSED:
            next_open = self.get_next_open(dt)
        elif session == MarketSession.PRE_MARKET:
            next_open = self.get_next_open(dt)
            next_close = self.get_next_close(dt)
        else:
            next_close = self.get_next_close(dt)

        # Check holiday
        current_date = dt.date()
        is_holiday = self.is_holiday(current_date)
        holiday_name = self.get_holiday_name(current_date) if is_holiday else None

        return MarketStatus(
            session=session,
            is_open=is_open,
            next_open=next_open,
            next_close=next_close,
            is_holiday=is_holiday,
            holiday_name=holiday_name,
            timestamp=dt,
        )


# Global singleton instance
_market_calendar: Optional[MarketCalendar] = None


def get_market_calendar() -> MarketCalendar:
    """Get the global market calendar instance."""
    global _market_calendar
    if _market_calendar is None:
        _market_calendar = MarketCalendar()
    return _market_calendar


def set_market_calendar(calendar: MarketCalendar) -> None:
    """Set the global market calendar instance."""
    global _market_calendar
    _market_calendar = calendar
