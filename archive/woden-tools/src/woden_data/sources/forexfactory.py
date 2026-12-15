"""ForexFactory week JSON: consensus and prior for US events. UNOFFICIAL, the named backup only.

The file covers the current week only. It is never the only source for a calendar that has an official
source: the official rows carry the consensus from here as `consensus`, and when an official source
fails, the rows from here fill in with `source: "forexfactory"` and `unofficial: true`.
"""

import re
from datetime import datetime

from ..core import CacheInfo, Context
from ..errors import SourceError
from ._cal import event_row, to_ct
from ._util import fetch_checked

SOURCE = "forexfactory"
URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
TTL = 3600

# Title pattern -> kind. USD rows only; a title that matches none is not a calendar event for Woden.
KINDS = (
    (re.compile(r"^(Core )?CPI\b"), "CPI"),
    (re.compile(r"^(Core )?PPI\b"), "PPI"),
    (re.compile(r"^(Non-Farm Employment Change|Unemployment Rate|Average Hourly Earnings)"), "JOBS"),
    (re.compile(r"^JOLTS\b"), "JOLTS"),
    (re.compile(r"^(Core )?PCE Price Index"), "PCE"),
    (re.compile(r"^(Advance|Prelim|Final|Second)?\s*GDP\b"), "GDP"),
    (re.compile(r"^(FOMC Statement|Federal Funds Rate)"), "FOMC"),
    (re.compile(r"^FOMC Meeting Minutes"), "FOMC_MIN"),
)
LABELS = {
    "CPI": "CPI (Consumer Price Index)",
    "PPI": "PPI (Producer Price Index)",
    "JOBS": "Jobs report (Employment Situation)",
    "JOLTS": "JOLTS (Job Openings)",
    "PCE": "PCE (Personal Income and Outlays)",
    "GDP": "GDP",
    "FOMC": "FOMC decision",
    "FOMC_MIN": "FOMC minutes",
}


def kind_of(title: str) -> str | None:
    for pattern, kind in KINDS:
        if pattern.search(title):
            return kind
    return None


def parse_week(data) -> list[dict]:
    """Return one detail row per USD event of interest. Raise SourceError when the shape is not a list of events."""
    if not isinstance(data, list) or not all(isinstance(x, dict) for x in data):
        raise SourceError("ForexFactory reply is not a list of events (the shape changed)")
    if data and not all({"title", "country", "date"} <= set(x) for x in data):
        raise SourceError("ForexFactory events lack title, country or date (the shape changed)")
    out: list[dict] = []
    for raw in data:
        if raw.get("country") != "USD":
            continue
        kind = kind_of(str(raw.get("title", "")))
        if kind is None:
            continue
        try:
            when = to_ct(datetime.fromisoformat(raw["date"]))
        except (ValueError, TypeError):
            continue
        out.append({
            "kind": kind,
            "title": raw["title"],
            "date": when.date().isoformat(),
            "time_ct": when.strftime("%H:%M"),
            "forecast": raw.get("forecast") or None,
            "previous": raw.get("previous") or None,
            "impact": raw.get("impact"),
            "when": when,
        })
    return out


def consensus(details: list[dict]) -> dict[tuple[str, str], list[dict]]:
    """Group detail rows by (kind, date) into `[{title, forecast, previous}]`."""
    grouped: dict[tuple[str, str], list[dict]] = {}
    for d in details:
        grouped.setdefault((d["kind"], d["date"]), []).append(
            {"title": d["title"], "forecast": d["forecast"], "previous": d["previous"]}
        )
    return grouped


def as_rows(details: list[dict]) -> list[dict]:
    """Backup rows: one per (kind, date), at the earliest time, with the consensus list."""
    groups = consensus(details)
    first: dict[tuple[str, str], dict] = {}
    for d in sorted(details, key=lambda x: x["when"]):
        first.setdefault((d["kind"], d["date"]), d)
    rows = []
    for key, d in first.items():
        rows.append(event_row(
            d["kind"], d["when"], LABELS[d["kind"]], SOURCE, unofficial=True, consensus=groups[key], impact=d["impact"],
        ))
    return sorted(rows, key=lambda r: (r["date"], r["time_ct"], r["kind"]))


def fetch(ctx: Context) -> tuple[list[dict], CacheInfo]:
    return fetch_checked(ctx, URL, None, source=SOURCE, ttl=TTL, parse=parse_week)
