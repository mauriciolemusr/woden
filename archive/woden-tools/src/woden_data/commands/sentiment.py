"""`sentiment SYM [--reddit-wait | --no-reddit]`: three separate retail blocks (ApeWisdom, StockTwits, Reddit).

There is no blended score. Each block has its own `source`, `asOf` and `cache`.

`--force-fallback` skips ApeWisdom (the first source) and reads the other two, StockTwits and Reddit. The `apewisdom`
block is null, `fallback` names the two sources used, and a warning says so. Under `--no-reddit` only StockTwits is read.
"""

import argparse

from .. import bardata
from ..core import Context, Result
from ..errors import UsageError
from ..sources import apewisdom, reddit, stocktwits
from ..sources._util import attempt, raise_if_all_failed

NAME = "sentiment"
HELP = "Retail sentiment for one symbol: ApeWisdom, StockTwits, Reddit. Three blocks, no blended score."


class _RedditWait(argparse.Action):
    """`--reddit-wait` waits for the Reddit limit, so it raises the deadline (watchdog included)."""

    def __init__(self, option_strings, dest, **kwargs):
        super().__init__(option_strings, dest, nargs=0, default=False, **kwargs)

    def __call__(self, parser, namespace, values, option_string=None):
        namespace.reddit_wait = True
        namespace.timeout = max(namespace.timeout, reddit.WAIT_TIMEOUT)


def add_arguments(parser) -> None:
    parser.add_argument("symbol", metavar="SYM")
    parser.add_argument(
        "--reddit-wait",
        action=_RedditWait,
        help=f"wait for the Reddit limit (one request per 65 s) and read all 3 feeds; deadline {reddit.WAIT_TIMEOUT:g} s",
    )
    parser.add_argument(
        "--force-fallback",
        action="store_true",
        help="skip ApeWisdom; read the other two sources (StockTwits, Reddit)",
    )
    parser.add_argument(
        "--no-reddit",
        action="store_true",
        help="do not read Reddit: all 3 feeds are SKIPPED (not_requested); no request, no cache read",
    )


def run(args, ctx: Context) -> Result:
    symbol = bardata.check_symbol(args.symbol)
    wait = bool(getattr(args, "reddit_wait", False))
    skip = bool(getattr(args, "no_reddit", False))
    if wait and skip:
        raise UsageError("--no-reddit and --reddit-wait cannot be used together")
    warnings: list[str] = []
    missing: list[dict] = []
    errors = []
    data = {"symbol": symbol, "apewisdom": None, "stocktwits": None, "reddit": None}

    forced = bool(getattr(args, "force_fallback", False))
    if forced:
        used = [stocktwits.SOURCE] + ([] if skip else [reddit.SOURCE])
        data["fallback"] = {"from": apewisdom.SOURCE, "reason": "forced by --force-fallback", "to": used}
        warnings.append(f"PRIMARY {apewisdom.SOURCE} skipped (--force-fallback); sentiment comes from backup sources {', '.join(used)}")
    else:
        got, error = attempt(apewisdom.read, ctx, symbol)
        if error is not None:
            errors.append(error)
            missing.append({"source": apewisdom.SOURCE, "reason": error.reason})
        else:
            data["apewisdom"] = got[0]
            warnings.extend(got[1])
            missing.extend(got[2])

    got, error = attempt(stocktwits.read, ctx, symbol)
    if error is not None:
        errors.append(error)
        missing.append({"source": stocktwits.SOURCE, "reason": error.reason})
    else:
        data["stocktwits"], extra = got
        warnings.extend(extra)

    block, extra, gaps = reddit.read(ctx, symbol, wait, skip)
    data["reddit"] = block
    warnings.extend(extra)
    missing.extend(gaps)

    raise_if_all_failed(
        sum(1 for k in ("apewisdom", "stocktwits") if data[k] is not None)
        + block["counts"]["ok"],
        errors,
    )
    return Result(data, warnings, missing)
