"""Shared pieces of the calendar sources: Central Time rows and event ids."""

from datetime import datetime
from zoneinfo import ZoneInfo

CT = ZoneInfo("America/Chicago")
ET = ZoneInfo("America/New_York")


def to_ct(moment: datetime) -> datetime:
    """A timezone-aware moment in Central Time."""
    return moment.astimezone(CT)


def et_to_ct(moment_et: datetime) -> datetime:
    """A naive wall-clock moment in New York to an aware Central Time moment."""
    return moment_et.replace(tzinfo=ET).astimezone(CT)


def event_row(kind: str, when_ct: datetime, event: str, source: str, **more) -> dict:
    """One calendar row. `event_id` is `<KIND>_<YYYY-MM-DD>` (Central Time date)."""
    row = {
        "event_id": f"{kind}_{when_ct.date().isoformat()}",
        "kind": kind,
        "date": when_ct.date().isoformat(),
        "time_ct": when_ct.strftime("%H:%M"),
        "event": event,
        "source": source,
    }
    row.update(more)
    return row
