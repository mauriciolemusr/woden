"""BLS release schedule (`bls.ics`): CPI, PPI, Employment Situation (jobs), JOLTS.

BLS refuses a browser user agent (HTTP 403, Akamai) and accepts a plain bot user agent with a
contact, so the host uses the "sec" user agent (placeholder contact only). The ICS times are
New York wall clock (`TZID=US-Eastern`); the rows are in Central Time.
"""

import re
from datetime import datetime

from ..core import CacheInfo, Context
from ..errors import SourceError
from ._cal import et_to_ct, event_row
from ._util import fetch_checked

SOURCE = "bls_ics"
URL = "https://www.bls.gov/schedule/news_release/bls.ics"
TTL = 6 * 3600

# SUMMARY (exact) -> (kind, event name). Other BLS releases are not calendar events for Woden.
WANTED = {
    "Consumer Price Index": ("CPI", "CPI (Consumer Price Index)"),
    "Producer Price Index": ("PPI", "PPI (Producer Price Index)"),
    "Employment Situation": ("JOBS", "Jobs report (Employment Situation)"),
    "Job Openings and Labor Turnover Survey": ("JOLTS", "JOLTS (Job Openings)"),
}
_START = re.compile(r"^DTSTART(?:;TZID=[^:;]+)?:(\d{8})T(\d{6})$")


def unfold(text: str) -> list[str]:
    """RFC 5545 line unfolding: a line that starts with a space or a tab continues the line before."""
    lines: list[str] = []
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if raw[:1] in (" ", "\t") and lines:
            lines[-1] += raw[1:]
        else:
            lines.append(raw)
    return lines


def parse_ics(text: str) -> list[dict]:
    """Return the wanted rows of an ICS text. Raise SourceError when it is not a BLS calendar."""
    if "BEGIN:VCALENDAR" not in text[:400] or "BEGIN:VEVENT" not in text:
        raise SourceError("BLS schedule is not an ICS calendar (the shape changed)")
    rows: list[dict] = []
    inside = False
    summary = start = None
    for line in unfold(text):
        if line == "BEGIN:VEVENT":
            inside, summary, start = True, None, None
        elif line == "END:VEVENT":
            inside = False
            if summary in WANTED and start is not None:
                kind, name = WANTED[summary]
                rows.append(event_row(kind, et_to_ct(start), name, SOURCE, releaseEt=start.strftime("%Y-%m-%d %H:%M")))
        elif inside and line.startswith("SUMMARY:"):
            summary = line[8:].strip()
        elif inside:
            m = _START.match(line)
            if m:
                start = datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S")
    if not rows:
        raise SourceError("BLS schedule has no CPI, PPI, jobs or JOLTS event (the shape changed)")
    return sorted(rows, key=lambda r: (r["date"], r["time_ct"], r["kind"]))


def fetch(ctx: Context) -> tuple[list[dict], CacheInfo]:
    return fetch_checked(ctx, URL, None, source=SOURCE, ttl=TTL, parse=parse_ics, expect="text")
