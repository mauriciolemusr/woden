"""`screen --from-list PATH [--top N]`: stage 1 of the scanner. One ranked row per symbol, every input shown.

Per symbol: technicals (Yahoo chart bars), ApeWisdom mentions, StockTwits tags, news count of the last 3 days.
No Reddit. The score is `scoring.score` (v1). See `docs/woden-data-scanner.md`.

Speed: one worker thread per host. The workers run side by side, so the run time is close to the
slowest host and not the sum of all hosts. Each worker goes through the symbols in the sequence of the list.
"""

import argparse
import json
import threading
from collections import Counter
from datetime import timedelta
from pathlib import Path

from .. import bardata, clock, mentions, output, scoring, techcalc
from ..core import Context, Result
from ..errors import DataError, DeadlineExceeded, RateLimited, UsageError
from ..http import host_of
from ..sources import rss, stocktwits
from ..sources._util import fetch_checked
from . import news, scan

NAME = "screen"
HELP = "Rank a symbol list: technicals, mentions, StockTwits, news count, plain score v1 (no model)."
DEFAULT_TIMEOUT = 1200.0

TOP_DEFAULT = 15
NEWS_DAYS = 3
TTL_STOCKTWITS = 30 * 60
TTL_NEWS = 30 * 60
NASDAQ_RSS_WORKERS = 2  # a Nasdaq feed call takes about 2 s; the pacing table still allows one start per second
DEADLINE_MARGIN = 10.0  # seconds: below this, no new symbol is started
SKIPPED_DEADLINE = "not run: deadline near"


def _top(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError("use a whole number") from None
    if value < 1:
        raise argparse.ArgumentTypeError("use a number above 0")
    return value


def add_arguments(parser) -> None:
    parser.add_argument(
        "--from-list",
        required=True,
        metavar="PATH",
        help="a symbol list (one per line, # comments) or the JSON file of `earnings-window`",
    )
    parser.add_argument(
        "--top", type=_top, default=TOP_DEFAULT, metavar="N", help=f"mark the first N rows (default {TOP_DEFAULT}); all rows are printed"
    )


# ---- input -----------------------------------------------------------------------------------


def read_input(path: str) -> tuple[list[str], dict[str, dict], str, list[str]]:
    """Return (symbols in file sequence, earnings info per symbol, kind, warnings).

    `kind` is "earnings-window" for the JSON envelope of that command and "list" for a plain list.
    """
    try:
        text = Path(path).read_text(encoding="utf-8-sig")
    except OSError:
        raise UsageError("cannot read the list file") from None
    if not text.lstrip().startswith("{"):
        return scan.read_symbols(path), {}, "list", []
    try:
        body = json.loads(text)
    except ValueError:
        raise UsageError("the list file looks like JSON but is not valid JSON") from None
    rows = body.get("data", {}).get("rows") if isinstance(body, dict) and isinstance(body.get("data"), dict) else None
    if not isinstance(rows, list) or not all(isinstance(r, dict) and r.get("symbol") for r in rows):
        raise UsageError("the JSON file has no data.rows[].symbol (not an earnings-window file)")
    warnings = []
    if body.get("ok") is False:
        warnings.append("the earnings-window file is partial (complete: false); some days are missing")
    earnings = {}
    for row in rows:
        symbol = str(row["symbol"]).upper()
        earnings.setdefault(symbol, {"date": row.get("date"), "time": row.get("time")})
    return [str(r["symbol"]) for r in rows], earnings, "earnings-window", warnings


# ---- workers ---------------------------------------------------------------------------------


class Done:
    def __init__(self, value):
        self.value = value


class Failure:
    def __init__(self, reason: str, error: DataError | None = None):
        self.reason = reason
        self.error = error  # the source error, when there is one (a skip has none)


class _CountingSession:
    """Counts the requests per host. Wraps the session of the HTTP client; safe for threads."""

    def __init__(self, inner):
        self._inner = inner
        self._lock = threading.Lock()
        self.counts: Counter = Counter()

    def get(self, url, **kwargs):
        with self._lock:
            self.counts[host_of(url)] += 1
        return self._inner.get(url, **kwargs)

    def close(self):
        self._inner.close()


def _near_deadline(ctx: Context) -> bool:
    return ctx.deadline.remaining() < DEADLINE_MARGIN


def _work(ctx: Context, symbols: list[str], call, out: dict, stop: threading.Event) -> None:
    """Run `call(symbol)` for each symbol in turn. Write Done or Failure to `out[symbol]`. Never raise."""
    blocked: str | None = None
    for symbol in symbols:
        if blocked is not None:
            out[symbol] = Failure(blocked)
            continue
        if stop.is_set() or _near_deadline(ctx):
            stop.set()  # stop starting new symbols, in every worker
            out[symbol] = Failure(SKIPPED_DEADLINE)
            continue
        try:
            out[symbol] = Done(call(symbol))
        except DeadlineExceeded as error:
            stop.set()
            out[symbol] = Failure(f"{SKIPPED_DEADLINE} ({error.reason})", error)
        except RateLimited as error:  # more calls to this host will not help
            blocked = f"not run: {error.reason}"
            out[symbol] = Failure(error.reason, error)
        except DataError as error:
            out[symbol] = Failure(error.reason, error)
        except Exception as error:  # a worker must not die silently; the message may hold a URL
            out[symbol] = Failure(f"unexpected {type(error).__name__}")


def _split(symbols: list[str], parts: int) -> list[list[str]]:
    """Deal the symbols to `parts` workers in turn, so every worker keeps the priority sequence of the list."""
    return [symbols[i::parts] for i in range(parts) if symbols[i::parts]]


def _run_jobs(jobs: list) -> None:
    """Run the jobs side by side, one thread each, and wait for all of them."""
    threads = [threading.Thread(target=job, name=f"screen-{i}") for i, job in enumerate(jobs)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()


def _feed_call(ctx: Context, source: str, url: str, make_params):
    def call(symbol: str):
        return fetch_checked(
            ctx, url, make_params(symbol), source=source, ttl=TTL_NEWS, expect="text",
            parse=lambda text: rss.parse_items(text, source),
        )

    return call


# ---- one row ---------------------------------------------------------------------------------


def _technicals(result) -> tuple[dict | None, dict, list[str]]:
    """Return (block, scoring inputs, warnings) from the result of the bars worker."""
    if not isinstance(result, Done):
        return None, {}, []
    data, warnings, _ = result.value
    block = {
        "source": data["source"],
        "asOf": data["basisDate"],
        "basisDate": data["basisDate"],
        "close": data["close"],
        "rsi14": data["rsi14"],
        "volumeRatio": data["volume"]["ratio"],
        "breakout": data["breakout"]["flag"],
        "sma20": data["sma"]["20"],
        "sma50": data["sma"]["50"],
        "sma200": data["sma"]["200"],
        "atrPct": data["atrPct"],
        "trendLabel": data["trend"]["label"],
        "cache": data["cache"],
    }
    inputs = {"breakout": block["breakout"], "rsi14": block["rsi14"], "volumeRatio": block["volumeRatio"]}
    return block, inputs, warnings


def _mentions_block(board, symbol: str, baseline_info: tuple, board_error: str | None) -> tuple[dict, list[str]]:
    baseline, days, baseline_warning = baseline_info
    warnings = [baseline_warning] if baseline_warning else []
    block = {
        "source": mentions.SOURCE,
        "asOf": None if board is None else output.iso_ny(board.as_of),
        "found": None,
        "rank": None,
        "mentions": None,
        "mentions24hAgo": None,
        "mentionsChangePct": None,
        "baseline": None if baseline is None else round(baseline, 2),
        "baselineDays": days,
        "note": None,
        "cache": None if board is None else {"hit": board.cache_hits == board.pages_read, "pagesRead": board.pages_read},
    }
    if board is None:
        block["note"] = f"ApeWisdom not read: {board_error}; mentions are unknown, not zero"
        warnings.append(block["note"])
        return block, warnings
    row = board.rows.get(symbol)
    if row is not None:
        block.update(
            found=True, rank=row["rank"], mentions=row["mentions"], mentions24hAgo=row["mentions24hAgo"],
            mentionsChangePct=row["mentionsChangePct"],
        )
    elif board.complete:
        block["found"] = False
        block["note"] = (
            f"not in the {board.pages_read} ApeWisdom page(s): not mentioned on its list. "
            "This is data, not an unknown; mentions stay null and are not scored"
        )
    else:
        block["note"] = f"not found in the {board.pages_read} page(s) read ({board.failure}); mentions are unknown"
        warnings.append(block["note"])
    return block, warnings


def _stocktwits_block(result) -> dict | None:
    if not isinstance(result, Done):
        return None
    block, _ = result.value
    return {
        "source": block["source"],
        "asOf": block["asOf"],
        "messages": block["messages"],
        "bullish": block["bullish"],
        "bearish": block["bearish"],
        "untagged": block["untagged"],
        "messagesPerHour": block["messagesPerHour"],
        "scored": False,
        "cache": block["cache"],
    }


def _news_block(ctx: Context, results: dict) -> tuple[dict, int | None, list[str]]:
    """Return (block, the count for the score or None, warnings). `results`: feed source -> Done or Failure."""
    cutoff = ctx.now() - timedelta(days=NEWS_DAYS)
    collected, counts, as_of, caches, warnings = [], {}, {}, {}, []
    failed = 0
    for source, result in results.items():
        if not isinstance(result, Done):
            failed += 1
            counts[source] = as_of[source] = caches[source] = None
            continue
        items, info = result.value
        undated = sum(1 for i in items if i["published"] is None)
        if undated:
            warnings.append(f"{source}: {undated} item(s) without a readable date were dropped")
        fresh = [dict(i, source=source) for i in items if i["published"] is not None and i["published"] >= cutoff]
        collected.extend(fresh)
        counts[source] = len(fresh)
        as_of[source] = output.iso_ny(info.fetched_at)
        caches[source] = info.to_dict()
    merged, removed = rss.merge(collected)
    complete = failed == 0
    count = len(merged) if failed < len(results) else None
    # A feed that failed can hide stories: the count is then a floor. It is scored only when the floor already meets the rule.
    scored = count if complete or (count is not None and count >= 2) else None
    if not complete:
        warnings.append(f"news count is a floor: {failed} of {len(results)} feed(s) failed")
    block = {
        "sources": list(results),
        "asOf": as_of,
        "days": NEWS_DAYS,
        "news3d": count,
        "complete": complete,
        "counts": counts,
        "duplicatesRemoved": removed,
        "cache": caches,
    }
    return block, scored, warnings


def _rank(row: dict):
    return scoring.rank_key(
        {
            "total": row["total"],
            "maxAvailable": row["maxAvailable"],
            "volumeRatio": row["inputs"]["volumeRatio"],
            "symbol": row["symbol"],
        }
    )


# ---- run -------------------------------------------------------------------------------------


def run(args, ctx: Context) -> Result:
    started = clock.monotonic()
    raw_symbols, earnings, kind, warnings = read_input(args.from_list)
    if not raw_symbols:
        raise UsageError("the list file has no symbol")
    missing: list[dict] = []
    symbols: list[str] = []
    bad: dict[str, str] = {}
    for raw in raw_symbols:
        try:
            symbol = bardata.check_symbol(raw)
        except UsageError as error:
            bad.setdefault(raw, error.reason)
            continue
        if symbol not in symbols:
            symbols.append(symbol)
    if not symbols and not bad:
        raise UsageError("the list file has no symbol")

    today = ctx.now().astimezone(output.NY).date()
    counting = _CountingSession(ctx.http.session)
    ctx.http.session = counting
    bars_out, st_out, yahoo_out, nasdaq_out = {}, {}, {}, {}
    board_box: dict = {}
    stop = threading.Event()

    def bars_call(symbol):
        loaded = bardata.load(ctx, symbol)
        data, notes = techcalc.compute(loaded)
        return data, notes, loaded.cache.hit

    def read_board():
        try:
            board_box["board"] = mentions.read_all(ctx)
        except DataError as error:
            board_box["error"] = error.reason
        except Exception as error:
            board_box["error"] = f"unexpected {type(error).__name__}"

    feeds = {source: (url, make) for source, url, make in news.FEEDS}
    try:
        _run_jobs(
            [
                lambda: _work(ctx, symbols, bars_call, bars_out, stop),
                lambda: _work(ctx, symbols, lambda s: stocktwits.read(ctx, s, TTL_STOCKTWITS), st_out, stop),
                lambda: _work(ctx, symbols, _feed_call(ctx, rss.YAHOO, *feeds[rss.YAHOO]), yahoo_out, stop),
                *[
                    (lambda part=part: _work(ctx, part, _feed_call(ctx, rss.NASDAQ, *feeds[rss.NASDAQ]), nasdaq_out, stop))
                    for part in _split(symbols, NASDAQ_RSS_WORKERS)
                ],
                read_board,
            ]
        )
    finally:
        ctx.http.session = counting._inner
    board = board_box.get("board")
    board_error = board_box.get("error")

    stats = mentions.baselines(ctx, today)
    if board is not None:
        mentions.record(ctx, board, today)
    if board_error:
        missing.append({"source": mentions.SOURCE, "reason": board_error})
    elif board is not None and board.failure:
        missing.append({"source": mentions.SOURCE, "reason": board.failure})

    rows, failed_rows, first_error = [], [], None
    cache_hits = cache_misses = 0
    no_baseline = 0
    if board is not None:
        cache_hits += board.cache_hits
        cache_misses += board.pages_read - board.cache_hits

    def reason_of(result):
        return result.reason if isinstance(result, Failure) else None

    for symbol in symbols:
        row_warnings: list[str] = []
        row_missing: list[str] = []
        bars_result = bars_out.get(symbol, Failure(SKIPPED_DEADLINE))
        tech, inputs, tech_notes = _technicals(bars_result)
        row_warnings += tech_notes
        if tech is None:
            reason = reason_of(bars_result)
            missing.append({"symbol": symbol, "source": "yahoo_chart", "reason": reason})
            row_missing.append(f"yahoo_chart: {reason}")
            if first_error is None and bars_result.error is not None:
                first_error = bars_result.error
        else:
            hit = bars_result.value[2]
            cache_hits += hit
            cache_misses += not hit

        baseline_info = mentions.baseline_for(stats, symbol)
        baseline = baseline_info[0]
        men, men_notes = _mentions_block(board, symbol, baseline_info, board_error)
        row_warnings += men_notes
        if baseline is None:
            no_baseline += 1
        inputs["mentions"] = men["mentions"]
        inputs["mentionsBaseline"] = baseline

        st_result = st_out.get(symbol, Failure(SKIPPED_DEADLINE))
        st = _stocktwits_block(st_result)
        if st is None:
            missing.append({"symbol": symbol, "source": stocktwits.SOURCE, "reason": reason_of(st_result)})
            row_missing.append(f"{stocktwits.SOURCE}: {reason_of(st_result)}")
        else:
            cache_hits += st["cache"]["hit"]
            cache_misses += not st["cache"]["hit"]
            row_warnings += [w for w in st_result.value[1]]

        feed_results = {
            rss.YAHOO: yahoo_out.get(symbol, Failure(SKIPPED_DEADLINE)),
            rss.NASDAQ: nasdaq_out.get(symbol, Failure(SKIPPED_DEADLINE)),
        }
        for source, result in feed_results.items():
            if isinstance(result, Failure):
                missing.append({"symbol": symbol, "source": source, "reason": result.reason})
                row_missing.append(f"{source}: {result.reason}")
            else:
                hit = result.value[1].hit
                cache_hits += hit
                cache_misses += not hit
        news_block, news_scored, news_notes = _news_block(ctx, feed_results)
        row_warnings += news_notes
        inputs["news3d"] = news_scored

        result = scoring.score(inputs)
        row = {
            "rank": None,
            "inTop": False,
            "symbol": symbol,
            "total": result["total"],
            "maxAvailable": result["maxAvailable"],
            "scoredComponents": result["scoredComponents"],
            "components": result["components"],
            "inputs": {
                "breakout": inputs.get("breakout"),
                "rsi14": inputs.get("rsi14"),
                "volumeRatio": inputs.get("volumeRatio"),
                "mentions": inputs["mentions"],
                "mentionsBaseline": None if baseline is None else round(baseline, 2),
                "news3d": news_block["news3d"],
            },
            "earnings": earnings.get(symbol),
            "technicals": tech,
            "mentions": men,
            "stocktwits": st,
            "news": news_block,
            "warnings": row_warnings,
            "missing": row_missing,
        }
        if tech is None:
            row["error"] = reason_of(bars_result)
            failed_rows.append(row)
        else:
            rows.append(row)
    for raw, reason in bad.items():
        missing.append({"symbol": raw, "source": "input", "reason": reason})
        failed_rows.append({"rank": None, "inTop": False, "symbol": raw, "error": reason})

    if not rows and first_error is not None:
        raise first_error  # no symbol has bars: the whole command fails, like `scan`
    rows.sort(key=_rank)
    for position, row in enumerate(rows, 1):
        row["rank"] = position
        row["inTop"] = position <= args.top

    if no_baseline:
        warnings.append(
            f"mention baseline: {no_baseline} of {len(symbols)} symbol(s) have fewer than "
            f"{mentions.BASELINE_MIN_DAYS} stored days; mentions not scored for them"
        )
    if not rows:
        warnings.append("no symbol has bars; nothing is ranked")
    data = {
        "scoreVersion": scoring.VERSION,
        "asOf": output.as_of(),
        "input": {"kind": kind, "symbols": len(symbols) + len(bad)},
        "count": len(rows) + len(failed_rows),
        "ranked": len(rows),
        "top": args.top,
        "rows": rows + failed_rows,
        "apewisdom": None
        if board is None
        else {
            "source": mentions.SOURCE,
            "asOf": output.iso_ny(board.as_of),
            "pagesRead": board.pages_read,
            "totalPages": board.total_pages,
            "tickers": len(board.rows),
            "complete": board.complete,
            "storedForToday": today.isoformat(),
        },
        "requests": dict(sorted(counting.counts.items())),
        "requestsTotal": sum(counting.counts.values()),
        "cacheHits": cache_hits,
        "cacheMisses": cache_misses,
        "seconds": round(clock.monotonic() - started, 2),
    }
    return Result(data, warnings, missing)
