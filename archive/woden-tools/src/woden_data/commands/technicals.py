"""`technicals SYM`: indicators computed locally from the daily bars."""

from .. import bardata, techcalc
from ..core import Context, Result

NAME = "technicals"
HELP = "SMA, EMA, RSI, MACD, ATR, Bollinger, volume, 52-week range, levels, trend, breakout."


def add_arguments(parser) -> None:
    parser.add_argument("symbol", metavar="SYM")


def run(args, ctx: Context) -> Result:
    symbol = bardata.check_symbol(args.symbol)
    data, warnings = techcalc.compute(bardata.load(ctx, symbol))
    return Result(data, warnings)
