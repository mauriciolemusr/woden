"""`scan --symbols-file PATH`: `technicals` for each symbol of a watchlist, one row each."""

from pathlib import Path

from .. import bardata, clock, output, techcalc
from ..core import Context, Result
from ..errors import DataError, DeadlineExceeded, RateLimited, UsageError

NAME = "scan"
HELP = "Run technicals for every symbol in a file (one per line) and print a table."
DEFAULT_TIMEOUT = 120.0


def add_arguments(parser) -> None:
    parser.add_argument(
        "--symbols-file",
        required=True,
        metavar="PATH",
        help="text file, one symbol per line; blank lines and # comments are skipped",
    )


def read_symbols(path: str) -> list[str]:
    try:
        text = Path(path).read_text(encoding="utf-8-sig")
    except OSError:
        raise UsageError("cannot read the symbols file") from None
    out = []
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            out.append(line.split()[0])
    return out


def _row(data: dict) -> dict:
    return {
        "symbol": data["symbol"],
        "close": data["close"],
        "rsi14": data["rsi14"],
        "sma20": data["sma"]["20"],
        "sma50": data["sma"]["50"],
        "sma200": data["sma"]["200"],
        "atrPct": data["atrPct"],
        "volumeRatio": data["volume"]["ratio"],
        "pctFromHigh52w": data["range52w"]["pctFromHigh"],
        "trendLabel": data["trend"]["label"],
        "breakout": data["breakout"]["flag"],
        "lastCross": data["trend"]["lastCross"],
        "basisDate": data["basisDate"],
    }


def run(args, ctx: Context) -> Result:
    started = clock.monotonic()
    requests_before = ctx.http.requests_made
    symbols = read_symbols(args.symbols_file)
    if not symbols:
        raise UsageError("the symbols file has no symbol")
    rows, missing, warnings = [], [], []
    seen = set()
    hits = 0
    source = None
    first_error: DataError | None = None
    stop_reason: str | None = None
    for raw in symbols:
        if stop_reason:
            missing.append({"symbol": raw.upper(), "reason": stop_reason})
            continue
        try:
            symbol = bardata.check_symbol(raw)
        except UsageError as error:
            missing.append({"symbol": raw, "reason": error.reason})
            first_error = first_error or error
            continue
        if symbol in seen:
            continue
        seen.add(symbol)
        try:
            loaded = bardata.load(ctx, symbol)
            data, symbol_warnings = techcalc.compute(loaded)
        except (DeadlineExceeded, RateLimited) as error:  # stop: more calls will not help
            missing.append({"symbol": symbol, "reason": error.reason})
            first_error = first_error or error
            stop_reason = f"not run: {error.reason}"
            continue
        except DataError as error:
            missing.append({"symbol": symbol, "reason": error.reason})
            first_error = first_error or error
            continue
        hits += loaded.cache.hit
        source = loaded.source
        rows.append(_row(data))
        warnings += [f"{symbol}: {w}" for w in symbol_warnings]
    if not rows and first_error is not None:
        raise first_error
    result = {
        "source": source,
        "asOf": output.as_of(),
        "count": len(rows),
        "rows": rows,
        "requests": ctx.http.requests_made - requests_before,
        "cacheHits": hits,
        "seconds": round(clock.monotonic() - started, 2),
    }
    return Result(result, warnings, missing)

