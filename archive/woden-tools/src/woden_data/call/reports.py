"""The next report date of a name (v2 fix 4) and its past report moves (v2 fix 7).

Next report date. Ranking of the sources, best first:
1. E*TRADE `nextEarningDate`, only when it is today or later. A past date is stale: it is never shown as the next report.
2. The stored calendar (Nasdaq earnings rows of the next 30 days).
3. An estimate: the report date of the same fiscal quarter a year ago (Nasdaq earnings history) plus 52 weeks. When the
   estimate is near enough for the Nasdaq day calendar (about 7 weeks), the calendar row near it replaces the estimate.
Label: `confirmed` = two sources name the same day, or the Nasdaq calendar lists it and it is 21 days or less away
(companies announce about 3 to 4 weeks ahead). Everything else is `estimated`, with the basis in words.

Past moves: the dates of the last 8 reports (Nasdaq earnings surprise table = 4, SEC 8-K item 2.02 filings = about 8), the
move of a report = the larger of the move on the report day and on the next session (the L8 earnings block rule), and the
implied move from the L8 straddle code (`setups.earn`). The L8 block code is imported; nothing there is edited.
"""

import datetime as dt

from ..setups import earn
from . import inputs

CONFIRM_DAYS = 21
NASDAQ_REACH_DAYS = 50  # the Nasdaq day calendar has rows up to about 7 weeks ahead
WEEK = dt.timedelta(days=7)
MERGE_DAYS = 30


def _date(text) -> dt.date | None:
    try:
        return dt.date.fromisoformat(str(text)[:10])
    except ValueError:
        return None


def label_of(day: dt.date, today: dt.date, two_sources: bool, on_calendar: bool) -> str:
    return "confirmed" if two_sources or (on_calendar and (day - today).days <= CONFIRM_DAYS) else "estimated"


def estimate_from_history(rows: list[dict], today: dt.date) -> dict | None:
    """Same fiscal quarter a year ago + 52 weeks. `rows` = Nasdaq earnings surprise rows (fiscalQtrEnd, dateReported), newest first.

    The next quarter is the one after the newest report; its year-ago row has the fiscal quarter end 12 months earlier.
    No year-ago row: the newest report + 13 weeks. Returns {date, basis} or None.
    """
    done = sorted((r for r in rows if _date(r.get("dateReported")) and _date(r["dateReported"]) <= today), key=lambda r: r["dateReported"], reverse=True)
    if not done:
        return None
    newest = done[0]
    qe = _quarter_end(newest.get("fiscalQtrEnd"))
    year_ago = None
    if qe:
        month, year = qe[1] + 3, qe[0]  # the next quarter ...
        if month > 12:
            month, year = month - 12, year + 1
        want = (year - 1, month)  # ... one year earlier
        year_ago = next((r for r in done if _quarter_end(r.get("fiscalQtrEnd")) == want), None)
    if year_ago:
        day = _date(year_ago["dateReported"]) + 52 * WEEK
        basis = f"the same quarter reported {year_ago['dateReported']} a year ago, plus 52 weeks"
    else:
        day = _date(newest["dateReported"]) + 13 * WEEK
        basis = f"the last report {newest['dateReported']} plus 13 weeks"
    while day < today:  # an old history: step by quarters until the date is ahead
        day += 13 * WEEK
    return {"date": day, "basis": basis}


_MONTHS = {m: i + 1 for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"))}


def _quarter_end(text) -> tuple[int, int] | None:
    """'Sep 2026' -> (2026, 9). None when the text has another shape."""
    try:
        month, year = str(text).split()
        return int(year), _MONTHS[month[:3].lower()]
    except (ValueError, KeyError):
        return None


def resolve(ctx, symbol: str, today: dt.date, etrade_date: dt.date | None, quote_asof: str | None):
    """-> (report | None, notes). `report` = {date, label, source, asOf, basis, time}. `notes` = plain not-checked or info lines."""
    notes: list[str] = []
    stale = f"E*TRADE gave {etrade_date} (past)" if etrade_date and etrade_date < today else None
    valid = etrade_date if etrade_date and etrade_date >= today else None
    stored, why_stored = inputs.read_report_date(symbol, today)
    sday = stored["date"] if stored else None

    def made(day, source, as_of, basis, time, two, on_cal):
        report = {"date": day, "label": label_of(day, today, two, on_cal), "source": source, "asOf": as_of, "basis": basis, "time": time or "unknown"}
        if stale:
            report["note"] = f"{stale}: not used"
        return report, notes

    if valid:
        if sday == valid:
            return made(valid, "E*TRADE quotes + " + stored["source"], quote_asof, "E*TRADE and the stored Nasdaq calendar name the same day", stored.get("part"), True, True)
        if sday:
            notes.append(f"report date: E*TRADE says {valid}, the stored Nasdaq calendar says {sday}; the calendar date is used")
            return made(sday, stored["source"], stored["asOf"], f"Nasdaq calendar; E*TRADE said {valid}", stored.get("part"), False, True)
        if (valid - today).days <= NASDAQ_REACH_DAYS:
            row, _ = inputs.read_nasdaq_day(ctx, symbol, valid)
            if row:
                return made(valid, f"E*TRADE quotes + {row['source']}", quote_asof, "E*TRADE and the Nasdaq calendar name the same day", row.get("time"), True, True)
        return made(valid, "E*TRADE quotes", quote_asof, "E*TRADE date only; the Nasdaq calendar does not list it", None, False, False)
    if sday:
        return made(sday, stored["source"], stored["asOf"], "Nasdaq calendar (stored)", stored.get("part"), False, True)
    est, why = inputs.estimate_report_date(ctx, symbol, today)
    if est is None:
        notes.append(f"report date (E*TRADE gave {'a past date' if stale else 'none'}; {why_stored}; {why})")
        return None, notes
    day = est["date"]
    on_cal = False
    time = None
    if (day - today).days <= NASDAQ_REACH_DAYS:
        for near in _weekdays_around(day, 3):
            row, _ = inputs.read_nasdaq_day(ctx, symbol, near)
            if row:
                day, on_cal, time = near, True, row.get("time")
                break
    if on_cal:
        return made(day, f"{row['source']} (day calendar)", est.get("asOf"), f"Nasdaq calendar row near the estimate; {est['basis']}", time, False, True)
    return made(day, "estimate from Nasdaq earnings history", est.get("asOf"), est["basis"], None, False, False)


def _weekdays_around(day: dt.date, span: int) -> list[dt.date]:
    out = [day]
    for k in range(1, span + 1):
        out += [day - dt.timedelta(days=k), day + dt.timedelta(days=k)]
    return [d for d in out if d.weekday() < 5]


def merge_dates(nasdaq_dates: list[str], sec_dates: list[str], today: dt.date, count: int = 8) -> list[str]:
    """The newest `count` report dates before today. Reports are about 13 weeks apart: a SEC date within 30 days of a date
    already taken is the same report (a second 2.02 filing, or a Nasdaq date a few days off). Nasdaq dates come first."""
    out = sorted({d for d in nasdaq_dates if _date(d) and _date(d) < today}, reverse=True)
    for d in sorted(sec_dates, reverse=True):
        day = _date(d)
        if day and day < today and all(abs((day - _date(k)).days) > MERGE_DAYS for k in out):
            out.append(d)
    return sorted(out, reverse=True)[:count]


def past_block(series, dates: list[str], source: str) -> dict:
    """The `past` dict of the L8 block (`earn.block_row`): moves, count, average and largest, from the daily bars of `series`."""
    moves = []
    for d in dates:
        if d not in series.index:
            continue
        i = series.index[d]
        cand = [abs(series.c[j] / series.c[j - 1] - 1) for j in (i, i + 1) if 0 < j < series.n]
        if cand:
            moves.append({"date": d, "move": round(max(cand), 4)})
    vals = [m["move"] for m in moves]
    return {"moves": moves, "reports": len(vals), "avgPct": round(100 * sum(vals) / len(vals), 2) if vals else None,
            "largestPct": round(100 * max(vals), 2) if vals else None, "source": source}


def block(symbol: str, report: dict, series, past: dict | None, straddle: dict | None) -> dict:
    """One L8 earnings-block row (`earn.block_row`) for the call. Every missing figure is the word MISSING."""
    row = earn.block_row({"symbol": symbol, "name": None, "date": report["date"].isoformat(), "time": report.get("time") or "unknown"},
                         series, 0, past, straddle, None, {})
    return row
