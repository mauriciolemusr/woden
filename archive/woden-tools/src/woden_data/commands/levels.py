"""`levels [SYM ...]`: chart engine. Weekly bars, trend, strength rank, stretch, levels and gaps from the stored
daily bars; writes `state/watch_levels.json` and, on request, a daily and a weekly chart image per symbol.

Reads `var/data.sqlite` only (no network). Rank = rank of the 63-session return among every symbol in the store.
With `--asof DATE` the bars end at that date and the live levels file is NOT written (use `--out`).
"""

import re
from pathlib import Path

from .. import bardata, clock, output
from ..chart import analysis, levels_file, store, symbols
from ..core import Context, Result
from ..errors import DataError, DeadlineExceeded, RateLimited, UsageError

NAME = "levels"
HELP = "Chart engine: levels, gaps, trend, strength rank, stretch -> watch_levels.json (+ chart images)."
DEFAULT_TIMEOUT = 300.0
DETAIL_LIMIT = 25  # symbols shown in the printed table
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def add_arguments(parser) -> None:
    parser.add_argument("symbols", nargs="*", metavar="SYM", help="symbols (default: watchlist + held names + hot list)")
    parser.add_argument("--symbols-file", metavar="PATH", help="text file, one symbol per line")
    parser.add_argument("--all", action="store_true", help="every symbol in the store (the universe scan)")
    parser.add_argument("--asof", metavar="YYYY-MM-DD", help="cut the bars at this date; the live file is not written")
    parser.add_argument("--out", metavar="PATH", help="levels file to write (default: the Woden state folder)")
    parser.add_argument(
        "--stale-days",
        type=int,
        default=store.STALE_DAYS,
        metavar="N",
        help="a symbol whose last bar is N days older than the newest bar is skipped (default %(default)s)",
    )
    parser.add_argument(
        "--no-refresh",
        action="store_true",
        help="do not fetch bars for named symbols whose stored bars are stale or too few (the universe scan never fetches)",
    )
    parser.add_argument("--no-write", action="store_true", help="compute and print only")
    parser.add_argument("--charts", metavar="DIR", help="also draw SYM-daily and SYM-weekly PNG files into DIR")


def _pick(args) -> tuple[list[str], list[str]]:
    warnings: list[str] = []
    if args.all:
        return [], warnings  # filled from the store
    names = [s.upper() for s in args.symbols]
    if args.symbols_file:
        try:
            names += symbols.read_list(Path(args.symbols_file))
        except OSError:
            raise UsageError("cannot read the symbols file") from None
    if not names:
        names, warnings = symbols.default_set()
    out, seen = [], set()
    for name in names:
        if name not in seen:
            seen.add(name)
            out.append(name)
    for name in out:
        if not symbols.SYMBOL.fullmatch(name):
            raise UsageError(f"bad symbol {name!r}: use 1 to 12 characters of letters, digits and . ^ = -")
    return out, warnings


def _entry(result: dict, rank: int, rs63) -> dict:
    return {
        "support": result["support"],
        "resistance": result["resistance"],
        "gaps": [{"lo": round(g["lo"], 4), "hi": round(g["hi"], 4)} for g in result["gaps"]],
        "trend": result["trend"],
        "stretch": result["stretch"],
        "strength_rank": rank,
        "cut": None,
        "target": None,
        "asOf": result["asOf"],
        "weekly_trend": result["weekly_trend"],
        "atr": result["atr"],
        "ret63": round(result["ret63"], 2),
        "rs63": rs63,
        "ref": result["ref"],
    }


def run(args, ctx: Context) -> Result:
    started = clock.monotonic()
    if args.asof and not DATE.fullmatch(args.asof):
        raise UsageError("--asof must be YYYY-MM-DD")
    conn = ctx.cache.conn
    wanted, warnings = _pick(args)
    refreshed: list[str] = []
    refresh_errors: dict[str, str] = {}
    if wanted and not args.asof and not args.no_refresh:
        refreshed, refresh_errors = _refresh(ctx, conn, wanted, args.stale_days)
    metas = store.fetched_at(conn)

    # 1. strength rank: one query for the recent closes of every symbol
    closes = store.universe_closes(conn, args.asof, metas)
    newest = max((series[-1][0] for series in closes.values()), default=None)
    if newest is None:
        raise UsageError("the bar store holds no bars" + (f" up to {args.asof}" if args.asof else ""))
    returns: dict[str, float] = {}
    stale = 0
    for symbol, series in closes.items():
        if series[-1][0] < _days_before(newest, args.stale_days):
            stale += 1
            continue
        value = analysis.ret63([c for _, c in series])
        if value is not None:
            returns[symbol] = value
    ranks = analysis.rank_desc(returns)
    spy = returns.get("SPY")
    if spy is None:
        warnings.append("SPY has no 63-session return: rs63 is MISSING")
    if stale:
        warnings.append(f"{stale} symbol(s) with a last bar older than {args.stale_days} days before {newest} left out of the rank")
    if not wanted:
        warnings.append("universe scan: symbols with stale bars in the store are skipped, see data.skipped")
    ctx.deadline.check()

    # 2. full analysis of the output symbols
    targets = wanted or store.all_symbols(conn)
    entries: dict[str, dict] = {}
    results: dict[str, dict] = {}
    missing: list = []
    skipped: dict[str, int] = {}
    cutoff = _days_before(newest, args.stale_days)

    def skip(symbol: str, reason: str, kind: str) -> None:
        if wanted:  # a name that was asked for and cannot be served is reported by name
            missing.append({"symbol": symbol, "reason": reason})
        else:  # the universe scan counts them
            skipped[kind] = skipped.get(kind, 0) + 1

    for i, symbol in enumerate(targets):
        if i % 100 == 0:
            ctx.deadline.check()
        series = closes.get(symbol)
        if not series or series[-1][0] < cutoff:
            last = series[-1][0] if series else None
            why = refresh_errors.get(symbol)
            skip(symbol, f"stale: last bar {last or 'older than the window'}, newest bar {newest}" + (f"; refresh failed: {why}" if why else ""), "stale")
            continue
        rows = store.load_rows(conn, symbol, args.asof, metas.get(symbol))
        result = analysis.analyze(rows) if rows else None
        if result is None:
            skip(symbol, f"needs {analysis.MIN_BARS} bars, has {len(rows)}", "too_few_bars")
            continue
        if symbol not in ranks:
            skip(symbol, f"needs {analysis.RANK_BARS} bars for the strength rank, has {len(rows)}", "too_few_bars")
            continue
        rs63 = round(returns[symbol] - spy, 2) if spy is not None else analysis.MISSING
        entries[symbol] = _entry(result, ranks[symbol], rs63)
        results[symbol] = result

    # 3. the levels file
    stamp = output.iso_ct(ctx.now())
    doc = levels_file.build(stamp, entries, universe=len(returns))
    doc["barDate"] = newest
    written = None
    if not args.no_write:
        if args.asof and not args.out:
            warnings.append("--asof without --out: the live levels file was not written")
        else:
            path = Path(args.out) if args.out else levels_file.levels_path()
            old = levels_file.read(path)
            levels_file.merge_held(entries, old)
            if (args.symbols or args.symbols_file) and old:  # a named run updates its names and keeps the others
                keep = {k: v for k, v in (old.get("symbols") or {}).items() if k not in entries}
                doc["symbols"] = {**keep, **entries}
            levels_file.write(doc, path)
            written = str(path)
    ctx.deadline.check()

    # 4. chart images
    images = []
    if args.charts:
        from ..commands import chart as chart_command

        chart_command.drop_foreign_pythonpath()
        for symbol in entries:
            rows = store.load_rows(conn, symbol, args.asof, metas.get(symbol))
            images += [
                {"symbol": symbol, **img}
                for img in render_pair(symbol, rows, results[symbol], Path(args.charts), stamp)
            ]
            ctx.deadline.check()

    shown = list(entries)[:DETAIL_LIMIT]
    data = {
        "source": levels_file.SOURCE,
        "asOf": stamp,
        "barDate": newest,
        "written": written,
        "symbols": len(entries),
        "universe": len(returns),
        "scanned": len(targets),
        "rows": [
            {
                "symbol": s,
                "asOf": entries[s]["asOf"],
                "close": results[s]["close"],
                "trend": entries[s]["trend"],
                "weeklyTrend": entries[s]["weekly_trend"],
                "stretch": entries[s]["stretch"],
                "strengthRank": entries[s]["strength_rank"],
                "support": entries[s]["support"],
                "resistance": entries[s]["resistance"],
                "gaps": entries[s]["gaps"],
            }
            for s in shown
        ],
        "skipped": skipped,
        "refreshed": refreshed,
        "images": images,
        "seconds": round(clock.monotonic() - started, 2),
    }
    return Result(data, warnings, missing)


def render_pair(symbol, rows, result, folder, generated):
    from ..chart import render

    return render.draw_pair(symbol, rows, result, folder, levels_file.SOURCE, generated)


def _days_before(day: str, days: int) -> str:
    from datetime import date, timedelta

    return (date.fromisoformat(day) - timedelta(days=days)).isoformat()


def _refresh(ctx: Context, conn, names: list[str], stale_days: int) -> tuple[list[str], dict[str, str]]:
    """Fetch bars (the `technicals` source, through `bardata.load`) for named symbols the store cannot serve.

    A symbol needs a fetch when it has fewer than MIN_BARS bars or its last bar is `stale_days` or more older than
    the newest bar of the store. A failed fetch is kept as a reason and the symbol is reported as missing later.
    """
    newest = conn.execute("SELECT MAX(date) FROM bars").fetchone()[0]
    if newest is None:
        return [], {}
    cutoff = _days_before(newest, stale_days)
    done: list[str] = []
    errors: dict[str, str] = {}
    for name in names:
        count, last = conn.execute("SELECT COUNT(*), MAX(date) FROM bars WHERE symbol = ?", (name,)).fetchone()
        if count >= analysis.RANK_BARS and last >= cutoff:
            continue
        try:
            bardata.load(ctx, name)
            done.append(name)
        except (DeadlineExceeded, RateLimited) as error:
            errors[name] = error.reason
            for rest in names[names.index(name) + 1 :]:  # more calls will not help
                errors.setdefault(rest, f"not fetched: {error.reason}")
            break
        except DataError as error:
            errors[name] = error.reason
    return done, errors
