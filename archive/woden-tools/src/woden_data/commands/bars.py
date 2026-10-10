"""`bars SYM [--range 1y|2y]`: daily OHLCV bars."""

from datetime import date, timedelta

from .. import bardata
from ..core import Context, Result

NAME = "bars"
HELP = "Daily OHLCV bars for one symbol (cached)."

RANGE_YEARS = {"1y": 1, "2y": 2}
TRADING_DAYS_PER_YEAR = 252
PRICE_FIELDS = ("open", "high", "low", "close", "adjClose")


def add_arguments(parser) -> None:
    parser.add_argument("symbol", metavar="SYM")
    parser.add_argument("--range", choices=sorted(RANGE_YEARS), default="2y", dest="range_")


def _rounded(row: dict) -> dict:
    """Prices to 4 decimals in the output only; the cache keeps full precision."""
    out = {k: (round(v, 4) if k in PRICE_FIELDS and v is not None else v) for k, v in row.items()}
    if out["volume"] is not None and float(out["volume"]).is_integer():
        out["volume"] = int(out["volume"])
    return out


def run(args, ctx: Context) -> Result:
    symbol = bardata.check_symbol(args.symbol)
    loaded = bardata.load(ctx, symbol)
    years = RANGE_YEARS[args.range_]
    last = date.fromisoformat(loaded.last_date)
    cutoff = (last - timedelta(days=365 * years)).isoformat()
    rows = [_rounded(r) for r in loaded.rows if r["date"] > cutoff]
    warnings = list(loaded.warnings)
    expected = int(TRADING_DAYS_PER_YEAR * years * 0.9)
    if len(rows) < expected:
        warnings.append(
            f"only {len(rows)} bars for range {args.range_} (expected about {TRADING_DAYS_PER_YEAR * years}); "
            "the symbol may be a new listing"
        )
    if loaded.partial:
        rows[-1]["partial"] = True
    data = {
        "symbol": symbol,
        "source": loaded.source,
        "asOf": loaded.last_date,
        "range": args.range_,
        "count": len(rows),
        "firstDate": rows[0]["date"],
        "lastDate": rows[-1]["date"],
        "meta": loaded.meta,
        "bars": rows,
        "cache": loaded.cache.to_dict(),
    }
    return Result(data, warnings)
