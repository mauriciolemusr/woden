"""Federal Reserve FOMC calendar page: meeting decisions and minutes.

The page lists each meeting as a month and a day range (`27-28`, `17-18*`; a meeting across two months
has `Apr/May` and `30-1`). The decision (statement) comes out on the last day at 2:00 pm New York =
1:00 pm Central. The minutes have a printed release date for past meetings. For a meeting with no
printed date the minutes row is an estimate: decision day + 21 days (`estimated: true`).
"""

import re
from datetime import date, datetime, timedelta

from ..core import CacheInfo, Context
from ..errors import SourceError
from ._cal import et_to_ct, event_row
from ._util import fetch_checked, strip_html

SOURCE = "fed_fomc"
URL = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"
TTL = 12 * 3600
MINUTES_LAG_DAYS = 21
RELEASE_HOUR_ET = 14

_PANEL = re.compile(
    r'<h4><a id="[^"]*">(\d{4}) FOMC Meetings</a></h4>(.*?)(?=<h4><a id="[^"]*">\d{4} FOMC Meetings|\Z)', re.S
)
_MEETING = re.compile(
    r"fomc-meeting__month[^>]*><strong>([^<]+)</strong>.*?fomc-meeting__date[^>]*>([^<]+)<(.*?)(?=fomc-meeting__month|\Z)",
    re.S,
)
_RELEASED = re.compile(r"\(Released ([A-Za-z]+ \d{1,2}, \d{4})\)")
_MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]


def _month(text: str) -> int:
    key = text.strip().lower()[:3]
    if key not in _MONTHS:
        raise ValueError(text)
    return _MONTHS.index(key) + 1


def _decision_day(year: int, month_text: str, days_text: str) -> tuple[date, str]:
    """The last day of the meeting, and a label such as `Oct 27-28`."""
    days = days_text.replace("*", "").strip()
    months = [_month(p) for p in month_text.split("/")]
    nums = [int(n) for n in re.findall(r"\d+", days)]
    if not nums:
        raise ValueError(days_text)
    return date(year, months[-1], nums[-1]), f"{month_text.strip()[:3]} {days}"


def parse_fomc(html_text: str) -> list[dict]:
    """Return decision rows and minutes rows for every year on the page. Raise SourceError on a changed shape."""
    panels = _PANEL.findall(html_text)
    if not panels:
        raise SourceError("FOMC page has no 'FOMC Meetings' year block (the shape changed)")
    rows: list[dict] = []
    for year_text, block in panels:
        year = int(year_text)
        for month_text, days_text, rest in _MEETING.findall(block):
            try:
                day, label = _decision_day(year, month_text, days_text)
            except ValueError:
                continue
            when = et_to_ct(datetime(day.year, day.month, day.day, RELEASE_HOUR_ET))
            tag = " (with projections)" if "*" in days_text else ""
            rows.append(event_row("FOMC", when, f"FOMC decision{tag}", SOURCE, meeting=label))
            released = _RELEASED.search(strip_html(rest))
            if released:
                minutes_day = datetime.strptime(released.group(1), "%B %d, %Y").date()
                estimated = False
            else:
                minutes_day = day + timedelta(days=MINUTES_LAG_DAYS)
                estimated = True
            when_min = et_to_ct(datetime(minutes_day.year, minutes_day.month, minutes_day.day, RELEASE_HOUR_ET))
            note = "FOMC minutes (date estimated: decision + 21 days)" if estimated else "FOMC minutes"
            rows.append(event_row("FOMC_MIN", when_min, note, SOURCE, meeting=label, estimated=estimated))
    if not rows:
        raise SourceError("FOMC page has no meeting rows (the shape changed)")
    return sorted(rows, key=lambda r: (r["date"], r["time_ct"], r["kind"]))


def fetch(ctx: Context) -> tuple[list[dict], CacheInfo]:
    return fetch_checked(ctx, URL, None, source=SOURCE, ttl=TTL, parse=parse_fomc, expect="text")
