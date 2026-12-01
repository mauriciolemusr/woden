"""The week list: Earnings Whispers calweek names (rank, date, BMO/AMC), gaps filled from the Nasdaq calendar."""

from datetime import date, timedelta

from ..core import Context
from ..errors import ConfigError, DataError
from ..sources import earningswhispers as ew
from ..sources import nasdaq
from ..sources._util import attempt


def merge(parsed: dict, nasdaq_rows: dict[str, dict] | None) -> list[dict]:
    """Rows: symbol, rank (EW ranking or None), sessionRank, company, date, time, source.

    A name EW ranks but has no cell for gets date and time from `nasdaq_rows` ({symbol: row}) when given.
    """
    by_symbol: dict[str, dict] = {}
    for c in parsed["cells"]:
        by_symbol.setdefault(c["symbol"], {"symbol": c["symbol"], "rank": None, "sessionRank": c["sessionRank"], "company": None,
                                           "date": c["date"], "time": c["time"], "source": ew.SOURCE})
    for r in parsed["ranked"]:
        row = by_symbol.setdefault(r["symbol"], {"symbol": r["symbol"], "sessionRank": None, "date": None, "time": None, "source": ew.SOURCE})
        row.update(rank=r["rank"], company=r["company"])
        if row["date"] is None and nasdaq_rows and r["symbol"] in nasdaq_rows:
            n = nasdaq_rows[r["symbol"]]
            row.update(date=n["date"], time=n["time"], source=nasdaq.SOURCE)
        if row["date"] is None:
            row["time"] = "unknown"
    rows = list(by_symbol.values())
    rows.sort(key=lambda r: (r["rank"] is None, r["rank"] or 0, r["date"] or "9", r["sessionRank"] or 99))
    return rows


def week_days(monday: date) -> list[date]:
    return [monday + timedelta(days=i) for i in range(5)]


def build(ctx: Context, monday: date) -> tuple[list[dict], dict, list[str]]:
    """Return (rows, info, notes). Raise a DataError when the EW page itself fails."""
    parsed, cache = ew.load(ctx, monday)
    notes: list[str] = []
    rows = merge(parsed, None)
    gaps = [r for r in rows if r["date"] is None]
    if gaps:
        found: dict[str, dict] = {}
        for day in week_days(monday):
            got, error = attempt(nasdaq.fetch_day, ctx, day)
            if error is not None:
                notes.append(f"nasdaq calendar {day}: {error.reason}")
                continue
            found.update({r["symbol"]: r for r in got[0]})
        rows = merge(parsed, found)
    info = {"source": ew.SOURCE, "weekBegin": parsed["weekBegin"], "cache": cache.to_dict()}
    return rows, info, notes
