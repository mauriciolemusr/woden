"""Weekly bars from daily bars. Pure.

A week is the ISO calendar week. The weekly bar is dated with its LAST session. The last week
of a series can be short (`sessions` < 5, `complete` False): it is the week to date.
"""

from datetime import date


def _volume(values: list) -> float | None:
    got = [v for v in values if v is not None]
    return sum(got) if got else None


def weekly_bars(rows: list[dict]) -> list[dict]:
    """Group daily rows (oldest first, keys date/open/high/low/close/volume) into weekly rows.

    Return rows with date, open, high, low, close, volume, sessions, first (first session date)
    and complete (True when the week ends on its last session of the calendar week, i.e. a later
    week exists, or the last session is a Friday).
    """
    out: list[dict] = []
    group: list[dict] = []
    key = None
    for row in rows:
        iso = date.fromisoformat(row["date"]).isocalendar()
        week = (iso[0], iso[1])
        if week != key and group:
            out.append(_close(group, True))
            group = []
        key = week
        group.append(row)
    if group:
        last = date.fromisoformat(group[-1]["date"])
        out.append(_close(group, last.weekday() == 4))
    return out


def _close(group: list[dict], complete: bool) -> dict:
    return {
        "date": group[-1]["date"],
        "first": group[0]["date"],
        "open": group[0]["open"],
        "high": max(r["high"] for r in group),
        "low": min(r["low"] for r in group),
        "close": group[-1]["close"],
        "volume": _volume([r["volume"] for r in group]),
        "sessions": len(group),
        "complete": complete,
    }
