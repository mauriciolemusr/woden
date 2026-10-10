"""Command line: `woden-data <command>`.

Success: one JSON object on stdout, exit 0. Failure: nothing on stdout, one JSON line
on stderr, a non-zero exit code. Partial data: the envelope on stdout with
`"ok": false, "complete": false, "missing": [...]` and exit 10. Every command ends by
itself; there is no daemon.

Commands are found by themselves: every module in `woden_data.commands` with NAME, HELP,
`add_arguments(parser)` and `run(args, ctx)` is a sub-command. Modules whose name starts
with `_` are helpers and are skipped. A module that fails to load breaks only its own command.
"""

import argparse
import importlib
import pkgutil
import sys

from . import config, output
from .cache import Cache
from .core import Context
from .deadline import Deadline, Watchdog
from .errors import DataError, PartialData
from .http import Client

COMMAND_PACKAGE = "woden_data.commands"
REQUIRED = ("NAME", "HELP", "add_arguments", "run")


class Parser(argparse.ArgumentParser):
    def error(self, message):  # JSON on stderr, usage exit code
        output.write_error("usage", message)
        raise SystemExit(config.EXIT_USAGE)


def discover(package: str = COMMAND_PACKAGE) -> tuple[dict, dict]:
    """Return (commands, broken). commands: name -> module. broken: module name -> reason."""
    commands: dict = {}
    broken: dict[str, str] = {}
    pkg = importlib.import_module(package)
    for info in pkgutil.iter_modules(pkg.__path__):
        if info.name.startswith("_"):
            continue
        try:
            module = importlib.import_module(f"{package}.{info.name}")
        except Exception as error:
            broken[info.name] = f"module {info.name} failed to load ({type(error).__name__})"
            continue
        missing = [name for name in REQUIRED if not hasattr(module, name)]
        if missing:
            broken[info.name] = f"module {info.name} lacks {', '.join(missing)}"
            continue
        commands[module.NAME] = module
    return commands, broken


def _positive_float(text: str) -> float:
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError("use a number") from None
    if value <= 0:
        raise argparse.ArgumentTypeError("use a number above 0")
    return value


def build_parser(commands: dict) -> argparse.ArgumentParser:
    parser = Parser(prog="woden-data", description="Free market data for the Woden bot. JSON output.")
    sub = parser.add_subparsers(dest="command", required=True, parser_class=Parser)
    for name in sorted(commands):
        module = commands[name]
        default = getattr(module, "DEFAULT_TIMEOUT", config.DEFAULT_DEADLINE)
        p = sub.add_parser(name, help=module.HELP, description=module.HELP)
        p.add_argument(
            "--timeout",
            type=_positive_float,
            default=default,
            help="hard deadline for the whole command, in seconds (default %(default)s)",
        )
        p.add_argument("--no-cache", action="store_true", help="fetch fresh data; skip the cache read")
        module.add_arguments(p)
    return parser


def _first_word(argv: list[str]) -> str | None:
    return next((a for a in argv if not a.startswith("-")), None)


def main(argv: list[str] | None = None, package: str = COMMAND_PACKAGE) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    commands, broken = discover(package)
    asked = _first_word(argv)
    if asked in broken and asked not in commands:
        output.write_error("command_unavailable", broken[asked])
        return config.EXIT_SOURCE_ERROR
    parser = build_parser(commands)
    try:
        args = parser.parse_args(argv)
    except SystemExit as stop:  # --help (0) or a usage error (2)
        return int(stop.code or 0)

    watchdog = Watchdog(args.timeout + config.WATCHDOG_GRACE)
    watchdog.start()
    cache = Cache()
    result = None
    try:
        deadline = Deadline(args.timeout)
        with Client(deadline, cache) as http:
            ctx = Context(deadline, http, cache, args.no_cache)
            result = commands[args.command].run(args, ctx)
        if result.missing:
            raise PartialData(f"no data for {len(result.missing)} item(s); see missing")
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
    except DataError as error:
        watchdog.disarm()
        output.write_error(error.name, error.reason, **error.extra)
        return error.exit_code
    except Exception as error:  # never print the message: it may hold a URL
        watchdog.disarm()
        output.write_error("internal_error", f"unexpected {type(error).__name__}")
        return config.EXIT_SOURCE_ERROR
    finally:
        watchdog.stop()
        cache.close()


if __name__ == "__main__":
    sys.exit(main())
