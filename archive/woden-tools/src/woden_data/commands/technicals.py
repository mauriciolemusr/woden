"""`technicals SYM`: indicators computed locally from the daily bars."""

from .. import bardata, techcalc
from ..core import Context, Result
from .bars import load_cached

NAME = "technicals"
HELP = "SMA, EMA, RSI, MACD, ATR, Bollinger, volume, 52-week range, levels, trend, breakout."


def add_arguments(parser) -> None:
    parser.add_argument("symbol", metavar="SYM")
    parser.add_argument("--force-fallback", action="store_true", help="skip Yahoo; compute from the stored bars of any age (labelled stale)")


def run(args, ctx: Context) -> Result:
    symbol = bardata.check_symbol(args.symbol)
    if getattr(args, "force_fallback", False):
        loaded, block = load_cached(ctx, symbol)
        data, warnings = techcalc.compute(loaded)
        data["stale"], data["fallback"] = True, block
        return Result(data, warnings)
    data, warnings = techcalc.compute(bardata.load(ctx, symbol))
    return Result(data, warnings)
