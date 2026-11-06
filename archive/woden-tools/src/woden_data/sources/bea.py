"""BEA release schedule page: GDP estimates and Personal Income and Outlays (the PCE release).

The page shows month and day with no year (`November 25`, `8:30 AM`). The year is the first one that puts
the first date within 45 days before or 400 days after today; it rises by one when the month goes down.
Times are New York wall clock; the rows are in Central Time.
"""

import re
from datetime import date, datetime

from .. import output
from ..core import CacheInfo, Context
from ..errors import SourceError
from ._cal import et_to_ct, event_row
from ._util import fetch_checked, strip_html

SOURCE = "bea_schedule"
URL = "https://www.bea.gov/news/schedule"
TTL = 12 * 3600

_ROW = re.compile(
    r'class="release-date">\s*([A-Za-z]+ \d{1,2})\s*</div>\s*<small[^>]*>\s*([^<]*?)\s*</small>.*?'
    r'release-title[^>]*>(.*?)</td>',
    re.S,
)


def _classify(title: str) -> tuple[str, str] | None:
    if title.startswith("GDP ("):
        return "GDP", "GDP (" + title[5:].split(")", 1)[0] + ")"
    if title.startswith("Personal Income and Outlays"):
        return "PCE", "PCE (" + title + ")"
    return None


def parse_schedule(html_text: str, today: date) -> list[dict]:
    """Return the GDP and PCE rows. Raise SourceError when the table is not there."""
    found = _ROW.findall(html_text)
    if not found:
        raise SourceError("BEA schedule has no release rows (the shape changed)")
    rows: list[dict] = []
    year = today.year
    previous_month = None
    for day_text, time_text, title_html in found:
        try:
            moment = datetime.strptime(f"{day_text} 2000", "%B %d %Y")
        except ValueError:
            continue
        if previous_month is None:
            for candidate in (today.year - 1, today.year, today.year + 1):
                delta = (date(candidate, moment.month, moment.day) - today).days
                if -45 <= delta <= 400:
                    year = candidate
                    break
        elif moment.month < previous_month:
            year += 1
        previous_month = moment.month
        title = strip_html(title_html)
        kind = _classify(title)
        if kind is None:
            continue
        try:
            clock_text = datetime.strptime(time_text.strip().upper().replace(".", ""), "%I:%M %p")
        except ValueError:
            continue  # no time: not a dated release row
        when = et_to_ct(datetime(year, moment.month, moment.day, clock_text.hour, clock_text.minute))
        rows.append(event_row(kind[0], when, kind[1], SOURCE, title=title))
    if not rows:
        raise SourceError("BEA schedule has no GDP or Personal Income and Outlays row (the shape changed)")
    return sorted(rows, key=lambda r: (r["date"], r["time_ct"], r["kind"]))


def fetch(ctx: Context) -> tuple[list[dict], CacheInfo]:
    today = ctx.now().astimezone(output.NY).date()
    return fetch_checked(
        ctx, URL, None, source=SOURCE, ttl=TTL, parse=lambda body: parse_schedule(body, today), expect="text"
    )
