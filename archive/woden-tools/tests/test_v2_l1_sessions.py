"""v2-L1: market calendar, session word, data date."""

from datetime import date, datetime

from woden_etrade import sessions
from woden_etrade.tokens import NY


def at(y, m, d, h, mi=0):
    return datetime(y, m, d, h, mi, tzinfo=NY)


def test_holidays_2026_list_and_1126_is_closed():
    assert sorted(sessions.holidays(2026)) == [
        date(2026, 1, 1), date(2026, 1, 19), date(2026, 2, 16), date(2026, 4, 3), date(2026, 5, 25),
        date(2026, 6, 19), date(2026, 7, 3), date(2026, 9, 7), date(2026, 11, 26), date(2026, 12, 25),
    ]
    status = sessions.day_status(date(2026, 11, 26))
    assert status["session"] == "closed" and status["holiday"] == "Thanksgiving Day"


def test_observed_rules_and_early_close():
    assert date(2027, 12, 24) in sessions.holidays(2027)  # Dec 25 is a Saturday
    assert date(2027, 12, 31) not in sessions.holidays(2027)  # Jan 1 2028 is a Saturday: no move
    assert date(2027, 7, 5) in sessions.holidays(2027)  # Jul 4 is a Sunday
    assert sessions.is_early_close(date(2026, 11, 27)) and sessions.is_early_close(date(2026, 12, 24))
    assert not sessions.is_early_close(date(2026, 11, 26))


def test_session_words():
    assert sessions.session_of(at(2026, 11, 23, 6, 59)) == "closed"
    assert sessions.session_of(at(2026, 11, 23, 8)) == "pre"
    assert sessions.session_of(at(2026, 11, 23, 9, 30)) == "regular"
    assert sessions.session_of(at(2026, 11, 23, 16)) == "post"
    assert sessions.session_of(at(2026, 11, 23, 20)) == "closed"
    assert sessions.session_of(at(2026, 11, 28, 11)) == "closed"  # Saturday
    assert sessions.session_of(at(2026, 11, 27, 13)) == "post"  # early close


def test_data_date_is_the_last_session_before_the_open():
    assert sessions.data_date(at(2026, 11, 24, 0, 15)) == date(2026, 11, 23)
    assert sessions.data_date(at(2026, 11, 24, 10)) == date(2026, 11, 24)
    assert sessions.data_date(at(2026, 11, 29, 12)) == date(2026, 11, 27)
