"""FINRA free files on `cdn.finra.org`: Reg SHO daily short volume and the bi-monthly equity short interest.

Daily short volume (`equity/regsho/daily/CNMSshvol<YYYYMMDD>.txt`, consolidated NMS): pipe-delimited
`Date|Symbol|ShortVolume|ShortExemptVolume|TotalVolume|Market`. One file per trading day, posted after the close.
`short_volume_ratio = ShortVolume / TotalVolume`. It is the share of the day's volume that was sold short, not the short interest.

Short interest (`equity/otcmarket/biweekly/shrt<YYYYMMDD>.csv`): quoted, pipe-delimited. One file per settlement date
(the 15th and the last business day of the month, moved back when it is a weekend or a holiday), posted about
7 business days later. It holds shares short, the average daily volume and `daysToCoverQuantity`. It holds no float.

A file that is not posted yet answers HTTP 403 or 404 from the CDN. `latest_*` walks back the candidate dates
and returns the newest file that exists. Any other failure (network, 5xx) goes up at once.
"""

import csv
import io
import re
from datetime import date, timedelta

from ..core import Context
from ..errors import NotFound, SourceError
from ._util import fetch_checked

SOURCE_SHORT_VOLUME = "finra_regsho_daily"
SOURCE_SHORT_INTEREST = "finra_short_interest"
REGSHO_URL = "https://cdn.finra.org/equity/regsho/daily/CNMSshvol{day}.txt"
SI_URL = "https://cdn.finra.org/equity/otcmarket/biweekly/shrt{day}.csv"
REGSHO_TTL = 6 * 3600.0
SI_TTL = 12 * 3600.0
REGSHO_LOOKBACK_DAYS = 8
SI_TRIES = 8

REGSHO_HEADER = ["Date", "Symbol", "ShortVolume", "ShortExemptVolume", "TotalVolume", "Market"]
SI_NEEDED = ["symbolCode", "issueName", "currentShortPositionQuantity", "previousShortPositionQuantity",
             "averageDailyVolumeQuantity", "daysToCoverQuantity", "changePercent", "settlementDate"]


def key(symbol: str) -> str:
    return symbol.strip().upper()


def variants(symbol: str) -> list[str]:
    """Spellings of one class-share symbol. Finviz and Yahoo write BRK-B; the Reg SHO file writes BF/B; the short interest file writes BFB."""
    base = key(symbol)
    out = [base]
    for sep in (".", "/", "-", ""):
        out.append(re.sub(r"[.\-/]", sep, base))
    return list(dict.fromkeys(out))


def lookup(table: dict[str, dict] | None, symbol: str) -> dict | None:
    """The row of `symbol` in a FINRA table, trying the class-share spellings. None when absent."""
    if not table:
        return None
    for name in variants(symbol):
        if name in table:
            return table[name]
    return None


def _num(text):
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def parse_regsho(text: str) -> dict[str, dict]:
    """{symbol: {date, short_volume, short_exempt_volume, total_volume, short_volume_ratio}}. Raise SourceError on a changed header."""
    lines = text.splitlines()
    if not lines or [c.strip() for c in lines[0].split("|")] != REGSHO_HEADER:
        raise SourceError("FINRA Reg SHO file has a different header (the shape changed)")
    out: dict[str, dict] = {}
    for line in lines[1:]:
        parts = line.split("|")
        if len(parts) < 5 or not parts[0].isdigit() or len(parts[0]) != 8:
            continue  # trailer or blank line
        short, total = _num(parts[2]), _num(parts[4])
        if short is None or total is None:
            continue
        day = f"{parts[0][:4]}-{parts[0][4:6]}-{parts[0][6:]}"
        row = out.setdefault(key(parts[1]), {"date": day, "short_volume": 0.0, "short_exempt_volume": 0.0, "total_volume": 0.0})
        row["short_volume"] += short
        row["short_exempt_volume"] += _num(parts[3]) or 0.0
        row["total_volume"] += total
    if not out:
        raise SourceError("FINRA Reg SHO file has no rows")
    for row in out.values():
        row["short_volume_ratio"] = round(row["short_volume"] / row["total_volume"], 4) if row["total_volume"] else None
        row["short_volume"] = round(row["short_volume"])
        row["total_volume"] = round(row["total_volume"])
        row["short_exempt_volume"] = round(row["short_exempt_volume"])
    return out


def parse_short_interest(text: str) -> dict[str, dict]:
    """{symbol: {settlement_date, short_interest_shares, previous_short_interest_shares, avg_daily_volume, days_to_cover, change_pct, name}}."""
    reader = csv.DictReader(io.StringIO(text), delimiter="|")
    if not reader.fieldnames or any(c not in reader.fieldnames for c in SI_NEEDED):
        raise SourceError("FINRA short interest file has different columns (the shape changed)")
    out: dict[str, dict] = {}
    for r in reader:
        symbol = (r.get("symbolCode") or "").strip()
        shares = _num(r.get("currentShortPositionQuantity"))
        if not symbol or shares is None:
            continue
        row = {
            "settlement_date": (r.get("settlementDate") or "").strip(), "name": (r.get("issueName") or "").strip(),
            "short_interest_shares": round(shares), "previous_short_interest_shares": _num(r.get("previousShortPositionQuantity")),
            "avg_daily_volume": _num(r.get("averageDailyVolumeQuantity")), "days_to_cover": _num(r.get("daysToCoverQuantity")),
            "change_pct": _num(r.get("changePercent")),
        }
        old = out.get(key(symbol))
        if old is None or row["short_interest_shares"] > old["short_interest_shares"]:  # one row per symbol; keep the larger issue
            out[key(symbol)] = row
    if not out:
        raise SourceError("FINRA short interest file has no rows")
    return out


def regsho_days(today: date, lookback: int = REGSHO_LOOKBACK_DAYS) -> list[date]:
    """Weekdays, newest first, from `today` back `lookback` calendar days."""
    return [d for d in (today - timedelta(days=i) for i in range(lookback + 1)) if d.weekday() < 5]


def _weekday_on_or_before(day: date) -> date:
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return day


def settlement_candidates(today: date, tries: int = SI_TRIES) -> list[date]:
    """Likely settlement dates, newest first: the 15th and the month end, moved back to a weekday.

    A holiday moves the real date one more day back, so each anchor also gives the weekday before it.
    """
    anchors: list[date] = []
    y, m = today.year, today.month
    for _ in range(4):
        first_next = date(y + (m == 12), 1 if m == 12 else m + 1, 1)
        anchors.append(_weekday_on_or_before(first_next - timedelta(days=1)))
        anchors.append(_weekday_on_or_before(date(y, m, 15)))
        y, m = (y - 1, 12) if m == 1 else (y, m - 1)
    out: list[date] = []
    for a in sorted(set(anchors), reverse=True):
        if a > today:
            continue
        out.append(a)
        out.append(_weekday_on_or_before(a - timedelta(days=1)))
    return list(dict.fromkeys(sorted(out, reverse=True)))[:tries]


def _absent(error: Exception) -> bool:
    return isinstance(error, NotFound) or (isinstance(error, SourceError) and "HTTP 403" in error.reason)


def _latest(ctx: Context, url: str, days: list[date], source: str, ttl: float, parse):
    last: Exception | None = None
    for day in days:
        try:
            parsed, info = fetch_checked(ctx, url.format(day=day.strftime("%Y%m%d")), None, source=source, ttl=ttl, expect="text", parse=parse)
        except (NotFound, SourceError) as error:
            if _absent(error):
                last = error
                continue
            raise
        return parsed, day, info
    raise SourceError(f"no {source} file found for the last {len(days)} candidate dates") from last


def latest_regsho(ctx: Context, today: date):
    """Return ({symbol: row}, file date, CacheInfo) for the newest Reg SHO daily file."""
    return _latest(ctx, REGSHO_URL, regsho_days(today), SOURCE_SHORT_VOLUME, REGSHO_TTL, parse_regsho)


def latest_short_interest(ctx: Context, today: date):
    """Return ({symbol: row}, settlement date, CacheInfo) for the newest short interest file."""
    return _latest(ctx, SI_URL, settlement_candidates(today), SOURCE_SHORT_INTEREST, SI_TTL, parse_short_interest)
