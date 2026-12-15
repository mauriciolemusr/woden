"""Command line: `woden-etrade <command>`.

Success: one JSON object on stdout, exit 0. Failure: nothing on stdout, one
JSON line on stderr, a non-zero exit code. Two exceptions print the envelope on
stdout with a non-zero code: `quotes` with missing symbols, and a `work-order`
run that failed after it started (the report holds the order ids). Every command
ends by itself; there is no daemon.
"""

import argparse
import contextlib
import os
import sys
from datetime import date, datetime

from . import (
    api,
    browser,
    clock,
    config,
    login,
    orders,
    output,
    portfolio_state,
    procs,
    secret_pipe,
    sessions,
    snapshots,
    straddle,
    tokens,
    work_order,
)
from .deadline import Deadline, Watchdog
from .errors import ETradeError, PartialData, UsageError
from .http import Client


class Parser(argparse.ArgumentParser):
    def error(self, message):  # JSON on stderr, usage exit code
        output.write_error("usage", message)
        raise SystemExit(config.EXIT_USAGE)


def _date(text: str) -> date:
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        raise argparse.ArgumentTypeError("use the date form YYYY-MM-DD") from None


def _positive_int(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError("use a whole number") from None
    if value <= 0:
        raise argparse.ArgumentTypeError("use a number above 0")
    return value


def _positive_float(text: str) -> float:
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError("use a number") from None
    if value <= 0:
        raise argparse.ArgumentTypeError("use a number above 0")
    return value


def _earnings_time(text: str) -> str:
    value = straddle.normalize_time(text)
    if value == "unknown" and text.strip().lower() != "unknown":
        raise argparse.ArgumentTypeError("use BMO, AMC or unknown")
    return value


def build_parser() -> argparse.ArgumentParser:
    parser = Parser(prog="woden-etrade", description="E*TRADE tool. JSON output. Reads, plus limit orders via preview then place.")
    sub = parser.add_subparsers(dest="command", required=True, parser_class=Parser)

    def add(
        name: str, help_text: str, account: bool = False, deadline: float = config.DEFAULT_DEADLINE
    ) -> argparse.ArgumentParser:
        p = sub.add_parser(name, help=help_text, description=help_text)
        p.add_argument(
            "--timeout",
            type=_positive_float,
            default=deadline,
            help="hard deadline for the whole command, in seconds"
            + (" (default %(default)s)" if deadline is not None else ""),
        )
        if account:
            p.add_argument("--account", required=True, help="last 4 digits of the account number")
        return p

    add("accounts", "List accounts.")
    add("balance", "Account balance, buying power and option level.", account=True)
    add("portfolio", "Positions with greeks and IV (all pages).", account=True)
    p = add(
        "portfolio-state",
        "80/20 tracker: options share, stock share, cash vs cushion, slots vs plan, options headroom. Read only; writes the state file.",
        account=True,
    )
    p.add_argument("--plan", metavar="PATH", help=f"slot plan JSON (default {portfolio_state.DEFAULT_PLAN}; sample: docs/portfolio-plan.sample.json)")
    p.add_argument("--out", metavar="PATH", help=f"state file to write (default {portfolio_state.DEFAULT_OUT})")
    p.add_argument("--no-write", action="store_true", help="do not write the state file")
    p.add_argument("--text", action="store_true", help="print 5 text lines instead of the JSON (warnings go to stderr)")
    p = add("quotes", f"Quotes for one or more symbols ({config.QUOTE_BATCH} per call). Each row has asOf, ageSec, session, live.")
    p.add_argument("symbols", nargs="+", metavar="SYM")
    p.add_argument(
        "--detail",
        choices=config.QUOTE_DETAILS,
        default="ALL",
        help="E*TRADE detailFlag (default %(default)s; INTRADAY is about a quarter of the payload)",
    )
    p = add("alerts", "Alerts inbox, newest first. Read only.")
    p.add_argument("--count", type=_positive_int, default=25, help=f"1 to {config.ALERTS_MAX} (default %(default)s)")
    p.add_argument("--unread", action="store_true", help="unread alerts only")
    p.add_argument("--category", choices=["STOCK", "ACCOUNT"])
    p = add("alert", "One alert with its text. Read only.")
    p.add_argument("alert_id", type=_positive_int, metavar="ID")
    p = add("lookup", "Find a symbol by company name.")
    p.add_argument("name", metavar="NAME", help="part of the company name")
    p = add(
        "chain-snapshot",
        "Read the nearest option chains and store one row per contract per day (open interest, volume, IV, greeks).",
        deadline=config.CHAIN_SNAPSHOT_DEADLINE,
    )
    p.add_argument("symbols", nargs="+", metavar="SYM")
    p.add_argument("--expiries", type=_positive_int, default=config.CHAIN_SNAPSHOT_EXPIRIES, help="nearest N expiries (default %(default)s)")
    p.add_argument("--max-dte", type=_positive_int, default=config.CHAIN_SNAPSHOT_MAX_DTE, help="skip expiries further out than this many days (default %(default)s)")
    p.add_argument("--strikes", type=_positive_int, default=config.CHAIN_SNAPSHOT_STRIKES, help="strikes per expiry around the price (default %(default)s)")
    p.add_argument("--all-strikes", action="store_true", help="every strike of each expiry (large)")
    p.add_argument("--no-store", action="store_true", help="read and report only; write nothing")
    p.add_argument("--db", metavar="PATH", help=f"SQLite file (default {config.CHAIN_SNAPSHOT_DB})")
    p = add("expirations", "Option expiration dates, weeklies included.")
    p.add_argument("symbol", metavar="SYM")
    p = add("chains", "Option chain for one expiry.")
    p.add_argument("symbol", metavar="SYM")
    p.add_argument("--expiry", type=_date, required=True, help="YYYY-MM-DD")
    p.add_argument("--strike-near", type=_positive_float, help="centre the strikes on this price")
    p.add_argument("--strikes", type=_positive_int, help="number of strikes to return")
    p.add_argument("--type", choices=["CALL", "PUT", "CALLPUT"], default="CALLPUT")
    p = add("straddle", "ATM straddle at the expiry that brackets an earnings date.")
    p.add_argument("symbol", metavar="SYM")
    p.add_argument("--earnings", type=_date, required=True, help="earnings date, YYYY-MM-DD")
    p.add_argument(
        "--time",
        type=_earnings_time,
        default="unknown",
        help="BMO (before the open), AMC (after the close) or unknown (default %(default)s)",
    )
    p = add(
        "straddles",
        "Straddle snapshots for a list of earnings dates.",
        deadline=config.STRADDLES_DEADLINE,
    )
    p.add_argument(
        "--from-file",
        required=True,
        metavar="PATH",
        help="lines 'SYM YYYY-MM-DD [BMO|AMC]', or the JSON of `woden-data earnings-window`",
    )
    p.add_argument(
        "--days",
        type=_positive_int,
        default=config.STRADDLES_DEFAULT_DAYS,
        help="keep earnings dates within this many days from today (default %(default)s)",
    )
    p.add_argument("--store", action="store_true", help=f"append the snapshots to {config.SNAPSHOT_DB}")
    p.add_argument("--db", metavar="PATH", help="SQLite file for --store (default under var/)")
    p = add("transactions", "Transaction history (all pages).", account=True)
    p.add_argument("--start", type=_date, help="YYYY-MM-DD")
    p.add_argument("--end", type=_date, help="YYYY-MM-DD")
    p.add_argument("--max", type=_positive_int, dest="limit", help="stop after N transactions")
    add("renew", "Reset the 2-hour idle timer of the stored token.")
    p = add(
        "preview",
        "Preview one LIMIT order (EQ or single-leg OPTN). Places nothing.",
        account=True,
    )
    p.add_argument("--symbol", required=True)
    p.add_argument("--type", required=True, choices=orders.TYPES)
    p.add_argument("--right", choices=orders.RIGHTS, help="OPTN only")
    p.add_argument("--strike", help="OPTN only")
    p.add_argument("--expiry", type=_date, help="OPTN only, YYYY-MM-DD")
    p.add_argument(
        "--action",
        required=True,
        choices=sorted({a for actions in orders.ACTIONS.values() for a in actions}),
        help="EQ: BUY or SELL. OPTN: BUY_OPEN or SELL_CLOSE",
    )
    p.add_argument("--qty", required=True, type=_positive_int)
    p.add_argument("--limit", required=True, help="limit price, above 0")
    p.add_argument("--term", required=True, choices=sorted(orders.TERMS))
    p = add(
        "place",
        "Place the order of a stored preview. Refused unless scripts/gate_order.py authorised it: "
        "it takes the preview id and the one-use gate token that gate_order logged.",
    )
    p.add_argument("--preview-id", required=True, help="the id that `preview` returned")
    p.add_argument("--gate-token", help="one-use token from scripts/gate_order.py; without it place is refused")
    p = add("orders", "List orders with status and fills (all pages).", account=True)
    p.add_argument("--status", choices=orders.STATUSES)
    p.add_argument("--from", dest="start", type=_date, help="YYYY-MM-DD, needs --to")
    p.add_argument("--to", dest="end", type=_date, help="YYYY-MM-DD, needs --from")
    p.add_argument("--symbol")
    p = add("cancel", "Cancel one order. Sent once, never retried.", account=True)
    p.add_argument("--order-id", required=True, type=_positive_int)
    p = add(
        "work-order",
        "Read the live quote and place one LIMIT order in one step, then re-price it while it rests "
        "(never past the mid). A live run needs the token from scripts/gate_order.py; --dry-run does not.",
        account=True,
        deadline=None,  # --max-seconds + 90, set in main()
    )
    p.add_argument("--symbol", required=True)
    p.add_argument("--side", required=True, choices=work_order.SIDES)
    p.add_argument("--qty", required=True, type=_positive_int)
    p.add_argument("--type", choices=orders.TYPES, default="EQ")
    p.add_argument("--right", choices=orders.RIGHTS, help="OPTN only")
    p.add_argument("--strike", help="OPTN only")
    p.add_argument("--expiry", type=_date, help="OPTN only, YYYY-MM-DD")
    p.add_argument("--term", choices=sorted(orders.TERMS), default="DAY")
    p.add_argument("--max-price", help="BUY: the most you pay. Required for a BUY")
    p.add_argument("--min-price", help="SELL: the least you take. Required for a SELL")
    p.add_argument(
        "--max-seconds",
        type=_positive_float,
        default=work_order.DEFAULT_SECONDS,
        help="how long to work the order (default %(default)g)",
    )
    p.add_argument("--leave-open", action="store_true", help="at the end, leave the resting order open")
    p.add_argument("--dry-run", action="store_true", help="live quote, limit plan and previews; place nothing")
    p.add_argument("--gate-token", help="one-use token from scripts/gate_order.py; without it a live run is refused")
    p = sub.add_parser(
        "login",
        help="Get a new access token with a browser login (renew first).",
        description="Get a new access token. Tries renew first, then a Playwright login with "
        "the web credential. Run with --headed one time and type the SMS code in the window.",
    )
    p.add_argument(
        "--timeout",
        type=_positive_float,
        default=None,
        help=f"hard deadline in seconds (default {config.LOGIN_DEADLINE:g}, "
        f"{config.LOGIN_DEADLINE_HEADED:g} with --headed)",
    )
    p.add_argument("--headed", action="store_true", help="show the browser window")
    p.add_argument(
        "--assist",
        action="store_true",
        help="show the window and type nothing: you log on by hand, the tool does the rest "
        "(implies --headed)",
    )
    p.add_argument(
        "--mode",
        choices=login.MODE_CHOICES,
        default=login.AUTO,
        help="how the browser runs when it is not --headed: headless (no window), hidden (a window "
        "nobody can see, no focus) or auto = headless, then one try in hidden mode if the first "
        "page does not load (default %(default)s)",
    )
    p.add_argument("--force", action="store_true", help="skip the renew step; always log in")
    p.add_argument(
        "--browser",
        choices=config.LOGIN_BROWSERS,
        default=config.LOGIN_DEFAULT_BROWSER,
        help="installed browser to use (default %(default)s)",
    )
    p.add_argument(
        "--debug",
        action="store_true",
        help=f"on failure, save a screenshot and the page title to {config.LOGIN_DEBUG_DIR}/",
    )
    add("status", "Token state. No network call.")
    secret_pipe.add_parser(sub, Parser)
    return parser


# ---- handlers: (args, deadline) -> api.Result --------------------------


def _with_client(deadline: Deadline, work):
    with Client(deadline) as client:
        return work(client)


def _status(args, deadline) -> api.Result:
    token = tokens.load()
    state = tokens.state_of(token)
    data: dict = {"tokenPresent": token is not None, "state": state}
    if token is not None:
        moment = clock.now()
        guard = config.DEAD_GUARD_MINUTES * 60
        to_expiry = int((token.expires_at - moment).total_seconds())
        data.update(
            obtainedAt=token.obtained_at.astimezone(tokens.NY).isoformat(timespec="seconds"),
            expiresAt=token.expires_at.astimezone(tokens.NY).isoformat(timespec="seconds"),
            lastRenewAt=token.last_renew_at.astimezone(tokens.NY).isoformat(timespec="seconds"),
            secondsToHardExpiry=max(0, to_expiry),
            secondsToDeadGuard=max(0, to_expiry - guard),
            minutesSinceRenew=int((moment - token.last_renew_at).total_seconds() // 60),
        )
    return api.Result(data)


def _renew(args, deadline) -> api.Result:
    def work(client):
        token = client.renew()
        return api.Result(
            {
                "renewed": True,
                "lastRenewAt": token.last_renew_at.isoformat(timespec="seconds"),
                "expiresAt": token.expires_at.isoformat(timespec="seconds"),
            }
        )

    return _with_client(deadline, work)


def _on_account(args, deadline, call) -> api.Result:
    def work(client):
        return call(client, api.resolve_account(client, args.account))

    return _with_client(deadline, work)


def _login(args, deadline) -> api.Result:
    return login.run(
        mode=login.HEADED if args.headed else args.mode,
        assist=args.assist,
        force=args.force,
        browser=args.browser,
        debug=args.debug,
        deadline=deadline,
        driver_factory=browser.make_driver,
    )


def _kill_children_and_exit(code: int) -> None:
    """Watchdog exit for `login`: end the browser processes first, then this process."""
    try:
        procs.kill_descendants()
    finally:
        os._exit(code)


def _watchdog(args) -> Watchdog:
    if args.command == "login":
        return Watchdog(
            args.timeout + config.LOGIN_WATCHDOG_GRACE,
            exit_fn=_kill_children_and_exit,
            error="login_failed",
            reason=f"timeout after {args.timeout:g} s",
            exit_code=config.EXIT_LOGIN_FAILURE,
        )
    if args.command in ("place", "cancel", "work-order"):  # a hard stop mid-call leaves the state unknown
        what = "order" if args.command == "work-order" else args.command
        return Watchdog(
            args.timeout + config.WATCHDOG_GRACE,
            reason=f"timeout after {args.timeout:g} s; {what} state unknown: "
            "run `woden-etrade orders` before any new preview",
        )
    return Watchdog(args.timeout + config.WATCHDOG_GRACE)


def _straddles(args, deadline) -> api.Result:
    try:
        with open(args.from_file, encoding="utf-8-sig") as handle:
            text = handle.read()
    except OSError:
        raise UsageError("cannot read the --from-file file") from None
    save = (lambda snaps: snapshots.store(snaps, args.db)) if args.store else None
    return _with_client(
        deadline, lambda c: straddle.straddles(c, text, args.days, deadline, save)
    )


def _chain_snapshot(args, deadline) -> api.Result:
    save = None if args.no_store else (lambda rows: snapshots.store_chain(rows, args.db))
    strikes = None if args.all_strikes else args.strikes
    return _with_client(
        deadline, lambda c: api.chain_snapshot(c, args.symbols, args.expiries, args.max_dte, strikes, save)
    )


def _preview(args, deadline) -> api.Result:
    spec = orders.make_spec(  # every order rule is checked here, before any network call
        symbol=args.symbol,
        type=args.type,
        action=args.action,
        qty=args.qty,
        limit=args.limit,
        term=args.term,
        right=args.right,
        strike=args.strike,
        expiry=args.expiry,
    )
    return _on_account(args, deadline, lambda c, acct: orders.preview(c, acct, spec))


def _place(args, deadline, client=None, authorize=None) -> api.Result:
    """The one caller of the place function. work-order sends each of its steps through here."""

    with contextlib.nullcontext(client) if client is not None else Client(deadline) as c:
        return orders.place_stored_preview(c, args.preview_id, args.gate_token, authorize)


def _work_order(args, deadline) -> api.Result:
    job = work_order.make_job(  # every order rule is checked here, before any network call
        symbol=args.symbol,
        type=args.type,
        side=args.side,
        qty=args.qty,
        max_price=args.max_price,
        min_price=args.min_price,
        term=args.term,
        right=args.right,
        strike=args.strike,
        expiry=args.expiry,
        max_seconds=args.max_seconds,
        leave_open=args.leave_open,
    )
    if not args.dry_run:  # all local: a refusal sends nothing
        work_order.verify_authorization(job, args.account, args.gate_token)
        if sessions.session_of(clock.now()) != sessions.REGULAR:
            raise UsageError("the market is not in its regular session: nothing placed (use --dry-run)")

    def work(client, account):
        if args.dry_run:
            return work_order.dry_run(client, account, job)
        work_order.claim_token(args.gate_token)

        def send(preview_id, authorize):
            step = argparse.Namespace(preview_id=preview_id, gate_token=args.gate_token)
            return _place(step, deadline, client, authorize)

        return work_order.run(client, account, job, send)

    return _on_account(args, deadline, work)


NL = chr(10)

HANDLERS = {
    "login": _login,
    "status": _status,
    "renew": _renew,
    "accounts": lambda a, d: _with_client(d, api.accounts),
    "balance": lambda a, d: _on_account(a, d, api.balance),
    "portfolio": lambda a, d: _on_account(a, d, api.portfolio),
    "portfolio-state": lambda a, d: _on_account(
        a, d, lambda c, acct: portfolio_state.run(c, acct, a.plan, a.out, not a.no_write, clock.now())
    ),
    "quotes": lambda a, d: _with_client(d, lambda c: api.quotes(c, a.symbols, a.detail)),
    "alerts": lambda a, d: _with_client(d, lambda c: api.alerts(c, a.count, a.unread, a.category)),
    "alert": lambda a, d: _with_client(d, lambda c: api.alert(c, a.alert_id)),
    "lookup": lambda a, d: _with_client(d, lambda c: api.lookup(c, a.name)),
    "chain-snapshot": _chain_snapshot,
    "expirations": lambda a, d: _with_client(d, lambda c: api.expirations(c, a.symbol)),
    "chains": lambda a, d: _with_client(
        d, lambda c: api.chains(c, a.symbol, a.expiry, a.strike_near, a.strikes, a.type)
    ),
    "straddle": lambda a, d: _with_client(
        d, lambda c: straddle.snapshot(c, a.symbol, a.earnings, a.time)
    ),
    "straddles": _straddles,
    "transactions": lambda a, d: _on_account(
        a, d, lambda c, acct: api.transactions(c, acct, a.start, a.end, a.limit)
    ),
    "preview": _preview,
    "place": _place,
    "work-order": _work_order,
    "orders": lambda a, d: _on_account(
        a, d, lambda c, acct: orders.list_orders(c, acct, a.status, a.start, a.end, a.symbol)
    ),
    "cancel": lambda a, d: _on_account(
        a, d, lambda c, acct: orders.cancel_order(c, acct, a.order_id)
    ),
}


def _validate(args) -> None:
    if args.command == "login" and args.headed and args.mode != login.AUTO:
        raise UsageError("--mode is for an unattended run: do not use it with --headed or --assist")
    if args.command == "chain-snapshot" and args.db and args.no_store:
        raise UsageError("--db does not go with --no-store")
    if args.command == "straddles" and args.db and not args.store:
        raise UsageError("--db needs --store")
    if args.command == "transactions" and args.start and args.end and args.start > args.end:
        raise UsageError("--start is after --end")
    if args.command == "orders":
        if bool(args.start) != bool(args.end):
            raise UsageError("--from and --to go together")
        if args.start and args.start > args.end:
            raise UsageError("--from is after --to")


def _secrets(args) -> int:
    try:
        return secret_pipe.run_command(args)
    except ETradeError as error:
        output.write_error(error.name, error.reason)
        return error.exit_code
    except Exception as error:  # never print the message: it may hold a secret
        output.write_error("internal_error", f"unexpected {type(error).__name__}")
        return config.EXIT_API_ERROR


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as stop:  # --help (0) or a usage error (2)
        return int(stop.code or 0)

    if args.command == "secrets":  # plain text lines and its own time limits, no JSON envelope
        return _secrets(args)
    if args.command == "login" and args.assist:
        args.headed = True
    if args.command == "login" and args.timeout is None:
        args.timeout = config.LOGIN_DEADLINE_HEADED if args.headed else config.LOGIN_DEADLINE
    if args.command == "work-order" and args.timeout is None:
        args.timeout = args.max_seconds + work_order.EXTRA_SECONDS
    watchdog = _watchdog(args)
    watchdog.start()
    try:
        _validate(args)
        deadline = Deadline(args.timeout)
        result = HANDLERS[args.command](args, deadline)
        if result.missing:
            raise PartialData(f"no data for: {', '.join(result.missing)}")
        if getattr(args, "text", False):  # portfolio-state --text: 5 plain lines, warnings on stderr
            watchdog.disarm()
            sys.stdout.write(NL.join(result.data["lines"]) + NL)
            for text in result.warnings:
                sys.stderr.write(f"WARN: {text}" + NL)
            return config.EXIT_OK
        body = output.envelope(args.command, result.data, result.warnings, **result.extra)
        watchdog.disarm()
        output.write_ok(body)
        return config.EXIT_OK
    except PartialData as partial:
        body = output.envelope(
            args.command,
            result.data,
            result.warnings,
            complete=False,
            missing=result.missing,
            error=partial.name,
            reason=partial.reason,
        )
        body["ok"] = False
        watchdog.disarm()
        output.write_ok(body)
        return partial.exit_code
    except ETradeError as error:
        watchdog.disarm()
        report = error.extra.pop("report", None)
        if report is not None:  # work-order: the caller needs the order ids and steps also on a failure
            body = output.envelope(args.command, report, error=error.name, reason=error.reason)
            body["ok"] = False
            output.write_ok(body)
            return error.exit_code
        output.write_error(error.name, error.reason, **error.extra)
        return error.exit_code
    except Exception as error:  # never print the message: it may hold a secret
        watchdog.disarm()
        output.write_error("internal_error", f"unexpected {type(error).__name__}")
        return config.EXIT_API_ERROR
    finally:
        watchdog.stop()


if __name__ == "__main__":
    sys.exit(main())
