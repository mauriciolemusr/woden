"""`unusual-volume`: symbols the Finviz "Unusual Volume" signal lists, with the measured values.

Raw rows only. The Finviz signal is the filter; this tool adds none and ranks nothing. Rows come
as Finviz lists them (relative volume, high to low). Optional flags: --limit, --min-rel-volume, --min-price.
Backup when Finviz fails: Yahoo daily bars for the symbols you pass with --symbols (relative volume
= last session volume / mean of the 20 sessions before it), always named in the output.
`--force-fallback` skips Finviz and uses that backup. It needs --symbols; without them it fails ("no backup source").
"""

import argparse
import re

from .. import bardata, output
from ..core import Context, Result
from ..errors import ConfigError, DataError, DeadlineExceeded, SourceError, UsageError
from ..sources import finviz_screener as fs
from ..sources._util import fetch_checked

NAME = "unusual-volume"
HELP = "Symbols on the Finviz Unusual Volume list, with volume, average volume, relative volume, price, change. Backup: Yahoo bars for --symbols."
DEFAULT_TIMEOUT = 120.0
LOOKBACK = 20


def _positive_int(text: str) -> int:
    try:
        v = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError("use a whole number") from None
    if v < 1:
        raise argparse.ArgumentTypeError("use a number above 0")
    return v


def _nonneg(text: str) -> float:
    try:
        v = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError("use a number") from None
    if v < 0:
        raise argparse.ArgumentTypeError("use a number of 0 or more")
    return v


def add_arguments(parser) -> None:
    parser.add_argument("--limit", type=_positive_int, help="return at most N rows (and fetch only the pages needed)")
    parser.add_argument("--min-rel-volume", type=_nonneg, help="keep rows with relative volume at or above this (rows without it are dropped)")
    parser.add_argument("--min-price", type=_nonneg, help="keep rows with a price at or above this")
    parser.add_argument("--symbols", help="comma list: backup symbols for Yahoo bars if Finviz fails")
    parser.add_argument("--force-fallback", action="store_true", help="skip Finviz; use Yahoo bars for --symbols (needs --symbols)")


def fetch_pages(ctx: Context, limit: int | None) -> tuple[list[dict], int | None, str, list[str]]:
    """Page through the screener. Return (rows, total matches, asOf of the last page, warnings)."""
    rows: list[dict] = []
    total = None
    as_of = None
    warnings: list[str] = []
    start = 1
    while start <= fs.MAX_ROWS:
        params = {"v": "152", "s": "ta_unusualvolume", "c": fs.COLUMNS}
        if start > 1:
            params["r"] = str(start)
        (page, n), info = fetch_checked(
            ctx, fs.URL, params, source=fs.SOURCE, ttl=fs.TTL, expect="text", parse=lambda t: fs.parse(t)
        )
        as_of = output.iso_ny(info.fetched_at)
        total = n if n is not None else total
        if not page:
            break
        rows.extend(page)
        if (limit and len(rows) >= limit) or (total is not None and len(rows) >= total) or len(page) < fs.PAGE_SIZE:
            break
        start += fs.PAGE_SIZE
    if total is not None and len(rows) < total and not limit:
        warnings.append(f"Finviz lists {total} matches but {len(rows)} rows were read")
    return rows, total, as_of, warnings


def backup_rows(ctx: Context, symbols: list[str]) -> tuple[list[dict], list[dict], str]:
    """Relative volume from Yahoo daily bars. Return (rows, missing, asOf)."""
    rows, missing, stamp = [], [], None
    for symbol in symbols:
        try:
            loaded = bardata.load(ctx, symbol)
        except DataError as error:
            if isinstance(error, (ConfigError, UsageError, DeadlineExceeded)):
                raise
            missing.append({"symbol": symbol, "reason": error.reason})
            continue
        vols = [r["volume"] for r in loaded.rows if r.get("volume")]
        if len(vols) <= LOOKBACK:
            missing.append({"symbol": symbol, "reason": f"fewer than {LOOKBACK + 1} sessions with volume"})
            continue
        last, base = vols[-1], vols[-1 - LOOKBACK:-1]
        avg = sum(base) / LOOKBACK
        closes = [r["close"] for r in loaded.rows if r.get("close") is not None]
        rows.append(
            {
                "symbol": symbol,
                "volume": int(last),
                "averageVolume": round(avg, 2),
                "relativeVolume": round(last / avg, 2) if avg else None,
                "price": round(closes[-1], 4) if closes else None,
                "change": round((closes[-1] / closes[-2] - 1) * 100, 2) if len(closes) > 1 and closes[-2] else None,
                "barDate": loaded.last_date,
                "barSource": loaded.source,
            }
        )
        stamp = output.iso_ny(ctx.now())
    return rows, missing, stamp


def run(args, ctx: Context) -> Result:
    symbols = []
    for s in (args.symbols or "").split(","):
        s = s.strip().upper()
        if s:
            if not re.fullmatch(r"[A-Z][A-Z0-9.\-]{0,9}", s):
                raise UsageError(f"bad symbol {s!r}")
            symbols.append(s)
    warnings: list[str] = []
    missing: list = []
    fallback = None
    forced = bool(getattr(args, "force_fallback", False))
    if forced and not symbols:
        raise UsageError("no backup source without --symbols: the backup is Yahoo bars for the symbols you pass")
    try:
        if forced:
            raise SourceError("forced by --force-fallback")
        rows, total, as_of, w = fetch_pages(ctx, args.limit)
        warnings.extend(w)
        source = fs.SOURCE
        for r in rows:
            r["source"], r["asOf"] = fs.SOURCE, as_of
        warnings.append("Finviz free data can be delayed up to about 15 minutes; `asOf` is the fetch time, not the quote time")
    except (ConfigError, UsageError, DeadlineExceeded):
        raise
    except DataError as primary:
        if not symbols:
            raise
        fallback = {"from": fs.SOURCE, "reason": primary.reason, "to": "yahoo_bars"}
        rows, missing, as_of = backup_rows(ctx, symbols)
        total, source = None, "yahoo_bars"
        for r in rows:
            r["source"], r["asOf"] = "yahoo_bars", as_of
        why = f"PRIMARY {fs.SOURCE} skipped (--force-fallback)" if forced else f"PRIMARY FAILED ({primary.reason})"
        warnings.append(f"{why}; data comes from backup source yahoo_bars for the {len(symbols)} symbol(s) you passed")
    before = len(rows)
    if args.min_rel_volume is not None:
        rows = [r for r in rows if r.get("relativeVolume") is not None and r["relativeVolume"] >= args.min_rel_volume]
    if args.min_price is not None:
        rows = [r for r in rows if r.get("price") is not None and r["price"] >= args.min_price]
    if args.limit:
        rows = rows[: args.limit]
    data = {
        "source": source,
        "fallback": fallback,
        "filters": {"limit": args.limit, "minRelVolume": args.min_rel_volume, "minPrice": args.min_price},
        "counts": {"finvizTotal": total, "rowsRead": before, "rows": len(rows)},
        "asOf": {source: as_of},
        "rows": rows,
    }
    return Result(data, warnings=warnings, missing=missing)
