"""`recent-ipos [--months 12]`: deals the Nasdaq IPO calendar lists as priced in the last N months, with the price today.

Scouting angle `ipo` (first base after listing, above the IPO price, lock-up passed). One Nasdaq request per month
(`api.nasdaq.com/api/ipo/calendar?date=YYYY-MM`); a month that is over is cached for a day, the current month for an hour.
Then one Yahoo quote call per 100 symbols for the current price (backup: E*TRADE quotes; `--force-fallback` goes there).

Row: `symbol, name, pricedDate, ipoPrice, currentPrice, pctVsIpo, daysSinceListing, exchange, sharesOffered, amount,
spac, source, asOf` plus `priceSource`, `priceTime`, `priceStale`. `daysSinceListing` counts from the priced date (the first
trade is usually the next session). Blank-check (SPAC) deals are left out unless `--include-spacs`; their count is in `counts`.
Rows are listed newest first. No ranking, no filter other than the flags. The Nasdaq calendar has no backup source:
a failed month goes to `missing` (exit 10, the other months still come).
"""

import argparse
import re
from datetime import date, datetime, timedelta

from .. import output
from ..core import Context, Result
from ..errors import ConfigError, DataError, DeadlineExceeded, UsageError
from ..sources import nasdaq_ipo, yahoo_quote
from ..sources._cal import CT
from ..sources._util import attempt, parse_number
from . import quote as quote_cmd

NAME = "recent-ipos"
HELP = "Nasdaq IPO calendar priced deals of the last N months (default 12) with IPO price, current price, %% vs IPO and days since listing."
DEFAULT_TIMEOUT = 240.0
MAX_MONTHS = 24
PAST_MONTH_TTL = 86400.0
CURRENT_MONTH_TTL = 3600.0
PRICE_STALE_DAYS = 5  # a quote older than this many calendar days = priceStale (a long weekend is 4 days)

_SPAC = re.compile(r"\b(acquisition|merger|blank check|spac)\b", re.I)


def _months(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError("use a whole number") from None
    if not 1 <= value <= MAX_MONTHS:
        raise argparse.ArgumentTypeError(f"use a number from 1 to {MAX_MONTHS}")
    return value


def _limit(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError("use a whole number") from None
    if value < 1:
        raise argparse.ArgumentTypeError("use a number above 0")
    return value


def add_arguments(parser) -> None:
    parser.add_argument("--months", type=_months, default=12, help=f"look back this many months, 1-{MAX_MONTHS} (default 12)")
    parser.add_argument("--include-spacs", action="store_true", help="keep blank-check (SPAC) deals; they are left out by default")
    parser.add_argument("--limit", type=_limit, help="return at most N rows (newest first)")
    parser.add_argument("--force-fallback", action="store_true", help="read current prices from the E*TRADE quotes backup instead of Yahoo")


def is_spac(company: str) -> bool:
    return bool(_SPAC.search(company or ""))


def _int(text):
    try:
        value = parse_number(text)
    except ValueError:
        return None
    return int(value) if value is not None else None


def listing_rows(month_rows: list[dict], cutoff: date, today: date, include_spacs: bool) -> tuple[list[dict], dict]:
    """Priced rows on or after `cutoff`, with the fields that need no quote. Return (rows, counts)."""
    counts = {"pricedInWindow": 0, "spacsLeftOut": 0, "noSymbol": 0}
    rows: list[dict] = []
    seen: set[str] = set()
    for r in month_rows:
        if r["status"] != "priced" or not r.get("date"):
            continue
        day = date.fromisoformat(r["date"])
        if day < cutoff or day > today:
            continue
        key = r.get("dealId") or f"{r['symbol']}:{r['date']}"
        if key in seen:
            continue
        seen.add(key)
        counts["pricedInWindow"] += 1
        spac = is_spac(r["company"])
        if spac and not include_spacs:
            counts["spacsLeftOut"] += 1
            continue
        if not r.get("symbol"):
            counts["noSymbol"] += 1
            continue
        try:
            ipo_price = parse_number(r.get("price"))
        except ValueError:
            ipo_price = None
        rows.append({
            "symbol": str(r["symbol"]).strip().upper(), "name": r["company"], "pricedDate": r["date"],
            "ipoPrice": ipo_price, "currentPrice": None, "pctVsIpo": None,
            "daysSinceListing": (today - day).days, "exchange": r.get("exchange"),
            "sharesOffered": _int(r.get("shares")), "amount": _int(r.get("amount")), "spac": spac,
        })
    rows.sort(key=lambda r: (r["pricedDate"], r["symbol"]), reverse=True)
    return rows, counts


def apply_quotes(rows: list[dict], quotes: dict[str, dict], today: date) -> None:
    for r in rows:
        q = quotes.get(r["symbol"])
        if not q or not isinstance(q.get("price"), (int, float)):
            continue
        r["currentPrice"] = q["price"]
        if r["ipoPrice"]:
            r["pctVsIpo"] = round((q["price"] / r["ipoPrice"] - 1) * 100, 2)
        r["priceTime"] = q.get("priceTime")
        r["priceSource"] = q.get("source")
        try:
            r["priceStale"] = (today - datetime.fromisoformat(q["priceTime"]).astimezone(CT).date()).days > PRICE_STALE_DAYS
        except (TypeError, ValueError):
            r["priceStale"] = None


def fetch_quotes(ctx: Context, symbols: list[str], forced: bool, warnings: list[str]) -> tuple[dict[str, dict], str]:
    """Current quotes. Yahoo, 100 symbols per call; E*TRADE as the named backup. Return ({symbol: row}, source)."""
    out: dict[str, dict] = {}
    source = yahoo_quote.SOURCE
    try:
        if forced:
            raise DataError("forced by --force-fallback")
        for i in range(0, len(symbols), yahoo_quote.MAX_SYMBOLS):
            chunk = symbols[i : i + yahoo_quote.MAX_SYMBOLS]
            for raw in yahoo_quote.check(ctx.http.get_crumbed(yahoo_quote.URL, yahoo_quote.params(chunk))):
                row = yahoo_quote.row(raw)
                out[row["symbol"]] = {**row, "source": source}
        return out, source
    except (ConfigError, UsageError, DeadlineExceeded):
        raise
    except DataError as primary:
        why = f"PRIMARY {yahoo_quote.SOURCE} skipped (--force-fallback)" if forced else f"PRIMARY FAILED ({primary.reason})"
        rows, reason = quote_cmd._etrade_backup(symbols, max(5.0, ctx.deadline.remaining() - 2))
        if not rows:
            warnings.append(f"{why}; backup source {quote_cmd.ETRADE_SOURCE} gave no rows ({reason or 'empty reply'}): current prices are null")
            return {}, "none"
        warnings.append(f"{why}; current prices come from backup source {quote_cmd.ETRADE_SOURCE}")
        return {r["symbol"]: {**r, "source": quote_cmd.ETRADE_SOURCE} for r in rows}, quote_cmd.ETRADE_SOURCE


def run(args, ctx: Context) -> Result:
    today = ctx.now().astimezone(CT).date()
    cutoff = today - timedelta(days=round(args.months * 365 / 12))
    warnings: list[str] = []
    missing: list[dict] = []
    errors: list[DataError] = []
    month_rows: list[dict] = []
    stamp = output.iso_ny(ctx.now())
    names = nasdaq_ipo.months_back(today, args.months + 1)  # +1: the cutoff day falls inside the oldest month
    this_month = names[-1]
    ok_months = 0
    for month in names:
        got, error = attempt(nasdaq_ipo.fetch_month, ctx, month, CURRENT_MONTH_TTL if month == this_month else PAST_MONTH_TTL)
        if error is not None:
            errors.append(error)
            missing.append({"source": nasdaq_ipo.SOURCE, "item": month, "reason": error.reason})
            continue
        ok_months += 1
        month_rows.extend(got[0])
    if ok_months == 0:
        raise errors[0]
    rows, counts = listing_rows(month_rows, cutoff, today, args.include_spacs)
    if args.limit:
        rows = rows[: args.limit]
    if rows:
        quotes, price_source = fetch_quotes(ctx, [r["symbol"] for r in rows], bool(args.force_fallback), warnings)
    else:
        quotes, price_source = {}, "none"
    apply_quotes(rows, quotes, today)
    for r in rows:
        r["source"], r["asOf"] = nasdaq_ipo.SOURCE, stamp
    no_price = sum(1 for r in rows if r["currentPrice"] is None)
    if no_price:
        warnings.append(f"{no_price} row(s) have no current price (no quote: delisted, renamed or not yet trading)")
    if price_source == yahoo_quote.SOURCE:
        warnings.append("Yahoo quotes can be delayed 15-20 minutes: check priceTime per row")
    data = {
        "window": {"months": args.months, "from": cutoff.isoformat(), "to": today.isoformat()},
        "source": nasdaq_ipo.SOURCE,
        "priceSource": price_source,
        "counts": {**counts, "rows": len(rows), "noCurrentPrice": no_price, "monthsRead": ok_months, "monthsAsked": len(names)},
        "asOf": {nasdaq_ipo.SOURCE: stamp},
        "rows": rows,
    }
    return Result(data, warnings=warnings, missing=missing)
