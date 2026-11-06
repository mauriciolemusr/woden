"""`bars SYM [--range 1y|2y]`: daily OHLCV bars.

`--force-fallback` skips the Yahoo read and uses the stored bars of any age (named backup: the local cache). The result
is labelled `stale`. A symbol with no stored bars fails with "no backup source".
"""

from datetime import date, timedelta

from .. import bardata, market, output
from ..core import CacheInfo, Context, Result
from ..errors import Unavailable

NAME = "bars"
HELP = "Daily OHLCV bars for one symbol (cached)."

RANGE_YEARS = {"1y": 1, "2y": 2}
TRADING_DAYS_PER_YEAR = 252
PRICE_FIELDS = ("open", "high", "low", "close", "adjClose")


def add_arguments(parser) -> None:
    parser.add_argument("symbol", metavar="SYM")
    parser.add_argument("--range", choices=sorted(RANGE_YEARS), default="2y", dest="range_")
    parser.add_argument("--force-fallback", action="store_true", help="skip Yahoo; use the stored bars of any age (labelled stale)")


def load_cached(ctx: Context, symbol: str) -> tuple[bardata.Loaded, dict]:
    """Stored bars of any age, no network. Return (Loaded, fallback block). Shared with `technicals`."""
    stored = ctx.cache.load_bars(symbol)
    if stored is None or not stored.rows:
        raise Unavailable(f"no backup source: no stored bars for {symbol} (run the command once without --force-fallback)")
    last = stored.rows[-1]["date"]
    partial = stored.fetched_at < market.session_end(date.fromisoformat(last))
    age = (output.now_ny().date() - date.fromisoformat(last)).days
    loaded = bardata.Loaded(
        symbol, stored.source, stored.rows, stored.meta, stored.dropped, CacheInfo(True, stored.fetched_at), partial,
        [
            f"PRIMARY {stored.source} skipped (--force-fallback); bars come from backup source local cache "
            f"(fetched {output.iso_ny(stored.fetched_at)}), STALE (not refreshed): the last bar is {last} ({age} days old)"
        ],
    )
    if stored.dropped:
        loaded.warnings.append(f"{stored.dropped} row(s) with a null price field were dropped")
    if partial:
        loaded.warnings.append(f"the last bar ({last}) is partial: its session was not finished")
    block = {"from": stored.source, "reason": "forced by --force-fallback", "to": "local_cache", "cachedAt": output.iso_ny(stored.fetched_at)}
    return loaded, block


def _rounded(row: dict) -> dict:
    """Prices to 4 decimals in the output only; the cache keeps full precision."""
    out = {k: (round(v, 4) if k in PRICE_FIELDS and v is not None else v) for k, v in row.items()}
    if out["volume"] is not None and float(out["volume"]).is_integer():
        out["volume"] = int(out["volume"])
    return out


def run(args, ctx: Context) -> Result:
    symbol = bardata.check_symbol(args.symbol)
    forced = bool(getattr(args, "force_fallback", False))
    loaded, block = load_cached(ctx, symbol) if forced else (bardata.load(ctx, symbol), None)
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
    if forced:
        data["stale"], data["fallback"] = True, block
    return Result(data, warnings)
