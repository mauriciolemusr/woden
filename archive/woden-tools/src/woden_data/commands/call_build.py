"""`call-build SYM --direction buy|call|put --horizon-days N ...`: the call of design 3.1, with code numbers.

Woden gives the judgment (direction, horizon, reason, kill facts, confidence; optionally entry, targets, cut level, strike).
Code gives the numbers: live quote, chart levels, size math from the live balance, option contract data, event dates,
the 2-year line. A missing input does not stop the call: it prints as "not checked: <what>".

READ ONLY. This command has no trade endpoint: `--dry-run` prints the ticket and sends nothing.
- default: build, store the call (made, taken or not), print the lines.
- `--dry-run`: build, print the ticket, store nothing.
- `--placed CALL_ID --fill-price P --qty N`: Woden reports a fill; code writes the position plan (needs no network).
"""

import os

from .. import bardata, output
from ..call import build, plan, render
from ..core import Context, Result
from ..errors import UsageError

NAME = "call-build"
HELP = "Build a call (buy, call or put) with code numbers: levels, size, option contract, events, 2-year line. Read only; --dry-run sends nothing."
DEFAULT_TIMEOUT = 90.0
LEVELS_FILE = "C:/Users/you/AppData/Local/hermes/profiles/woden/workspace/state/watch_levels.json"


def add_arguments(parser) -> None:
    parser.add_argument("symbol", nargs="?", metavar="SYM")
    parser.add_argument("--direction", choices=build.DIRECTIONS, help="buy = shares; call or put = a long option")
    parser.add_argument("--horizon-days", type=int, metavar="N", help="calendar days Woden expects the thesis to need")
    parser.add_argument("--reason", default="", help="why now, in one plain line")
    parser.add_argument("--kill", action="append", default=[], metavar="FACT", help="a fact that breaks the thesis (1 or 2; repeat the flag)")
    parser.add_argument("--confidence", choices=build.CONFIDENCE, default="medium")
    parser.add_argument("--confidence-reason", default="")
    parser.add_argument("--bucket", choices=("safe", "growth", "options"), help="default: growth for buy, options for call and put")
    parser.add_argument("--account", metavar="LAST4", help="last 4 digits of the account, for the live balance")
    parser.add_argument("--entry-lo", type=float)
    parser.add_argument("--entry-hi", type=float)
    parser.add_argument("--entry-wait", type=float, metavar="LEVEL", help="wait for this stock price instead of a range")
    parser.add_argument("--target", type=float, action="append", default=[], help="target stock price (1 or 2; repeat the flag)")
    parser.add_argument("--cut", type=float, help="cut level: a STOCK price, also for options")
    parser.add_argument("--strike", type=float)
    parser.add_argument("--expiry", metavar="YYYY-MM-DD")
    parser.add_argument("--events-plan", default="", help="Woden's plan for each event inside the hold")
    parser.add_argument("--levels-file", default=LEVELS_FILE, help="L7 levels file; used only when it holds a cut or target for the name")
    parser.add_argument("--dry-run", action="store_true", help="print the ticket; store nothing; send nothing")
    parser.add_argument("--no-store", action="store_true", help="do not store the call")
    parser.add_argument("--placed", metavar="CALL_ID", help="Woden reports a fill: write the position plan")
    parser.add_argument("--fill-price", type=float)
    parser.add_argument("--qty", type=float, help="shares or contracts filled")


def _positive(value, flag):
    if value is None or value <= 0:
        raise UsageError(f"{flag} must be a number above 0")
    return value


def run_placed(args, ctx: Context) -> Result:
    price, qty = _positive(args.fill_price, "--fill-price"), _positive(args.qty, "--qty")
    try:
        path, body = plan.mark_placed(args.placed, price, qty, output.iso_ct(ctx.now()))
    except KeyError:
        raise UsageError("no stored call with that id") from None
    except ValueError as error:
        raise UsageError(str(error)) from None
    return Result({"placed": "plan written", "planPath": str(path), "plan": body, "sentToBroker": 0})


def run(args, ctx: Context) -> Result:
    if args.placed:
        return run_placed(args, ctx)
    if not args.symbol or not args.direction or not args.horizon_days:
        raise UsageError("give SYM, --direction and --horizon-days (or --placed CALL_ID)")
    if args.horizon_days < 1 or args.horizon_days > 730:
        raise UsageError("--horizon-days must be from 1 to 730")
    if args.bucket == "options" and args.direction == "buy":
        raise UsageError("the options bucket needs --direction call or put")
    if args.bucket in ("safe", "growth") and args.direction != "buy":
        raise UsageError("the safe and growth buckets hold shares: use --direction buy")
    spec = build.Spec(
        symbol=bardata.check_symbol(args.symbol), direction=args.direction, horizon_days=args.horizon_days, reason=args.reason.strip(),
        kill_facts=[k.strip() for k in args.kill if k.strip()], confidence=args.confidence, confidence_reason=args.confidence_reason.strip(),
        bucket=args.bucket, account=args.account, entry_lo=args.entry_lo, entry_hi=args.entry_hi, entry_wait=args.entry_wait,
        targets=args.target, cut=args.cut, strike=args.strike, expiry=args.expiry, events_plan=args.events_plan.strip(),
        levels_file=args.levels_file if args.levels_file and os.path.isfile(args.levels_file) else None,
        seconds=max(10.0, min(30.0, ctx.deadline.remaining() / 3)),
    )
    call = build.build_call(ctx, spec, ctx.now())
    data = {"call": call, "lines": render.lines(call), "sentToBroker": 0}
    if args.dry_run:
        data["dryRun"] = True
        data["ticket"] = build.dry_run_ticket(call)
    elif not args.no_store:
        plan.save_call(call)
        data["stored"] = str(plan.db_path())
    return Result(data, warnings=[f"not checked: {x}" for x in call["notChecked"]])
