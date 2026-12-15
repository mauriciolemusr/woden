"""`universe [--count-only]`: the optionable universe (unique option underlyings), cached 7 days."""

from dataclasses import dataclass
from datetime import datetime, timedelta

from .. import clock, output
from ..core import CacheInfo, Context, Result
from ..errors import ConfigError, DataError, SourceError, UsageError
from ..sources import nasdaqtrader

NAME = "universe"
HELP = "List of optionable symbols (Nasdaq Trader options file), cached for 7 days."
DEFAULT_TIMEOUT = 120.0

TTL = 7 * 24 * 3600


def add_arguments(parser) -> None:
    parser.add_argument(
        "--count-only", action="store_true", help="print the counts and the cache block, not the symbol list"
    )


@dataclass
class Universe:
    symbols: list[str]
    as_of: datetime
    fetched_at: datetime
    added: int | None
    removed: int | None
    bytes: int
    seconds: float
    cache: CacheInfo
    warnings: list[str]

    def block(self) -> dict:
        return {
            "source": nasdaqtrader.SOURCE,
            "asOf": output.iso_ny(self.as_of),
            "fetchedAt": output.iso_ny(self.fetched_at),
            "count": len(self.symbols),
            "added": self.added,
            "removed": self.removed,
            "bytes": self.bytes,
            "seconds": self.seconds,
            "cache": self.cache.to_dict(),
        }


def _from_store(stored: dict, hit: bool, warnings: list[str]) -> Universe:
    return Universe(
        stored["symbols"],
        stored["as_of"],
        stored["fetched_at"],
        stored["added"],
        stored["removed"],
        stored["bytes"],
        stored["seconds"],
        CacheInfo(hit, stored["fetched_at"]),
        warnings,
    )


def fetch(ctx: Context) -> Universe:
    """Download the file, check the size of the list, store it. A list that fails the check is not stored."""
    started = clock.monotonic()
    parsed = nasdaqtrader.stream_symbols(ctx)
    seconds = round(clock.monotonic() - started, 2)
    count = len(parsed.symbols)
    if not nasdaqtrader.MIN_SYMBOLS <= count <= nasdaqtrader.MAX_SYMBOLS:
        raise SourceError(
            f"options file gave {count} symbols; expected {nasdaqtrader.MIN_SYMBOLS} to {nasdaqtrader.MAX_SYMBOLS}"
            " (the shape changed); the cached list is kept"
        )
    fetched = ctx.now()
    warnings: list[str] = []
    as_of = parsed.file_time
    if as_of is None:
        as_of = fetched
        warnings.append("options file footer has no readable creation time; asOf is the fetch time")
    if parsed.bad_symbols:
        warnings.append(f"{parsed.bad_symbols} underlying symbol(s) with an unusual form were left out")
    if parsed.short_rows:
        warnings.append(f"{parsed.short_rows} row(s) with too few columns were skipped")
    symbols = sorted(parsed.symbols)
    change = ctx.cache.save_universe(nasdaqtrader.SOURCE, symbols, as_of, fetched, parsed.bytes, seconds)
    return Universe(
        symbols, as_of, fetched, change["added"], change["removed"], parsed.bytes, seconds, CacheInfo(False, fetched), warnings
    )


def get(ctx: Context, refresh: bool = False, stale_ok: bool = False) -> Universe:
    """The universe from the cache (younger than 7 days), else from the web.

    `refresh` skips the cache read. With `stale_ok`, a failed refresh falls back to an older stored list
    and says so in a warning.
    """
    stored = ctx.cache.load_universe()
    now = ctx.now()
    if stored is not None and not refresh and now - stored["fetched_at"] < timedelta(seconds=TTL):
        return _from_store(stored, True, [])
    try:
        return fetch(ctx)
    except (ConfigError, UsageError):
        raise
    except DataError as error:
        if stale_ok and stored is not None:
            days = (now - stored["fetched_at"]).days
            return _from_store(
                stored, True, [f"universe refresh failed ({error.reason}); using the list fetched {days} day(s) ago"]
            )
        raise


def run(args, ctx: Context) -> Result:
    universe = get(ctx, refresh=ctx.no_cache)
    data = universe.block()
    if not args.count_only:
        data["symbols"] = universe.symbols
    return Result(data, universe.warnings)
