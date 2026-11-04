"""`news-scan`: headlines with catalyst labels and retail mention counts, for symbols you name.

Raw data only. A catalyst tag is a keyword match on the headline text, a label and not a verdict.
`spike3x` is a plain flag: mentions today / mentions 24 h ago is 3 or more. Nothing is ranked or dropped
by a hidden rule; the only window is --days (shown in `filters`).
News source: Yahoo v1 search. Named backup per symbol when it fails: Yahoo RSS, then Nasdaq RSS.
Mentions: ApeWisdom (one read of all pages per run).
"""

import argparse
import re
from datetime import timedelta
from pathlib import Path

from .. import bardata, mentions, output
from ..core import Context, Result
from ..errors import ConfigError, DataError, DeadlineExceeded, UsageError
from ..sources import rss, yahoo_search
from ..sources._util import attempt, fetch_checked

NAME = "news-scan"
HELP = "Headlines (Yahoo search; RSS backup) with catalyst labels and ApeWisdom mention counts for given symbols or the top mentioned."
DEFAULT_TIMEOUT = 300.0
MAX_SYMBOLS = 300
SPIKE_RATIO = 3.0

# Keyword rules. A headline gets every label whose pattern matches. See docs/woden-data-news-scan.md.
CATALYSTS = {
    "upgrade": r"\bupgrad(?:e|es|ed|ing)\b",
    "downgrade": r"\bdowngrad(?:e|es|ed|ing)\b",
    "guidance": r"\bguidance\b|\boutlook\b|\braises? (?:its )?(?:full[- ]year|fy|annual)|\blowers? (?:its )?(?:full[- ]year|fy|annual)|\bpreannounce",
    "contract": r"\bcontracts?\b|\bawarded\b|\bwins? (?:a )?(?:\$?[\d.,]+\s?(?:m|b|million|billion)?\s)?(?:deal|agreement)|\bsupply agreement\b|\bpartnership\b",
    "fda": r"\bFDA\b|\bPDUFA\b|\bphase (?:1|2|3|I{1,3})\b|\bclinical trial\b|\bregulatory approval\b",
    "merger_acquisition": r"\bacqui(?:re|res|red|sition|sitions)\b|\bmerger\b|\bmerges?\b|\btakeover\b|\bbuyout\b|\btender offer\b|\bgo(?:ing)? private\b",
    "buyback": r"\bbuybacks?\b|\brepurchases?\b",
}
_RULES = {name: re.compile(pattern, re.I) for name, pattern in CATALYSTS.items()}


def tag(title: str) -> list[str]:
    return [name for name, rx in _RULES.items() if rx.search(title or "")]


def _bounded(low: int, high: int):
    def parse(text: str) -> int:
        try:
            value = int(text)
        except ValueError:
            raise argparse.ArgumentTypeError("use a whole number") from None
        if not low <= value <= high:
            raise argparse.ArgumentTypeError(f"use a number from {low} to {high}")
        return value

    return parse


def add_arguments(parser) -> None:
    parser.add_argument("--symbols", help="comma list of symbols")
    parser.add_argument("--symbols-file", metavar="PATH", help="text file, one symbol per line; # comments skipped")
    parser.add_argument("--market-top", type=_bounded(1, MAX_SYMBOLS), metavar="N",
                        help="use the N most mentioned symbols on ApeWisdom (by rank) as the symbol set")
    parser.add_argument("--days", type=_bounded(1, 90), default=7, help="keep headlines from the last N days (default 7)")
    parser.add_argument("--news-count", type=_bounded(1, yahoo_search.MAX_NEWS), default=10,
                        help=f"headlines asked per symbol, 1-{yahoo_search.MAX_NEWS} (default 10)")
    parser.add_argument("--no-mentions", action="store_true", help="skip ApeWisdom")


def _symbols(args) -> list[str]:
    out: list[str] = []
    if args.symbols:
        out.extend(p.strip() for p in args.symbols.split(",") if p.strip())
    if args.symbols_file:
        try:
            text = Path(args.symbols_file).read_text(encoding="utf-8-sig")
        except OSError:
            raise UsageError("cannot read the symbols file") from None
        for line in text.splitlines():
            line = line.split("#", 1)[0].strip()
            if line:
                out.append(line.split()[0])
    return list(dict.fromkeys(bardata.check_symbol(s) for s in out))


def mention_block(row: dict | None, board_as_of: str) -> dict:
    if row is None:
        return {"onList": False, "source": mentions.SOURCE, "asOf": board_as_of}
    now, before = row.get("mentions"), row.get("mentions24hAgo")
    ratio = round(now / before, 2) if now is not None and before else None
    return {
        "onList": True,
        "rank": row.get("rank"),
        "rank24hAgo": row.get("rank24hAgo"),
        "mentions": now,
        "mentions24hAgo": before,
        "mentionsChangePct": row.get("mentionsChangePct"),
        "mentionsRatio": ratio,
        "spike3x": ratio is not None and ratio >= SPIKE_RATIO,
        "upvotes": row.get("upvotes"),
        "source": mentions.SOURCE,
        "asOf": board_as_of,
    }


def _search(ctx: Context, symbol: str, count: int):
    return fetch_checked(
        ctx, yahoo_search.URL, yahoo_search.params(symbol, count), source=yahoo_search.SOURCE,
        ttl=yahoo_search.TTL, parse=yahoo_search.check,
    )


def _rss(ctx: Context, symbol: str):
    """Backup: Yahoo RSS then Nasdaq RSS. Return (items, source name, fetched_at) or raise the last error."""
    last = None
    for source, url, params in (
        (rss.YAHOO, rss.YAHOO_URL, {"s": symbol, "region": "US", "lang": "en-US"}),
        (rss.NASDAQ, rss.NASDAQ_URL, {"symbol": symbol}),
    ):
        got, error = attempt(
            fetch_checked, ctx, url, params, source=source, ttl=rss.TTL, expect="text",
            parse=lambda text, s=source: rss.parse_items(text, s),
        )
        if error is None:
            items, info = got
            return items, source, info.fetched_at
        last = error
    raise last


def news_for(ctx: Context, symbol: str, count: int, cutoff, warnings: list[str]) -> tuple[list[dict], dict]:
    """Return (rows, status). status: source, asOf, fallbackFrom (reason or None), found, kept."""
    status = {"source": yahoo_search.SOURCE, "asOf": None, "fallbackFrom": None}
    try:
        data, info = _search(ctx, symbol, count)
        items = yahoo_search.items(data)
        status["asOf"] = output.iso_ny(info.fetched_at)
        source = yahoo_search.SOURCE
    except (ConfigError, UsageError, DeadlineExceeded):
        raise
    except DataError as primary:
        status["fallbackFrom"] = {"source": yahoo_search.SOURCE, "reason": primary.reason}
        items, source, fetched = _rss(ctx, symbol)  # raises if the backups fail too
        status["source"], status["asOf"] = source, output.iso_ny(fetched)
        warnings.append(f"{symbol}: PRIMARY FAILED ({primary.reason}); headlines come from backup source {source}")
    status["found"] = len(items)
    rows = []
    for it in items:
        if it["published"] is None or it["published"] < cutoff:
            continue
        related = it.get("relatedTickers") or []
        rows.append(
            {
                "title": it["title"],
                "link": it.get("link"),
                "publisher": it.get("publisher"),
                "published": output.iso_ny(it["published"]),
                "relatedTickers": related,
                "mentionsSymbol": symbol in related if related else None,
                "catalysts": tag(it["title"]),
                "source": source,
                "asOf": status["asOf"],
            }
        )
    rows.sort(key=lambda r: r["published"], reverse=True)
    status["kept"] = len(rows)
    return rows, status


def run(args, ctx: Context) -> Result:
    symbols = _symbols(args)
    if not symbols and not args.market_top:
        raise UsageError("give --symbols, --symbols-file or --market-top")
    warnings: list[str] = []
    missing: list = []
    board = None
    board_as_of = None
    if args.market_top or not args.no_mentions:
        try:
            board = mentions.read_all(ctx)
            board_as_of = output.iso_ny(board.as_of)
            if board.failure:
                warnings.append(f"ApeWisdom: later page failed ({board.failure}); symbols past it may show onList false")
            mentions.record(ctx, board, output.now_ny().date())
        except (ConfigError, UsageError, DeadlineExceeded):
            raise
        except DataError as error:
            if args.market_top:
                raise
            missing.append({"source": mentions.SOURCE, "reason": error.reason})
    if args.market_top:
        ranked = sorted((r.get("rank") or 10**9, t) for t, r in board.rows.items())
        symbols = list(dict.fromkeys(symbols + [t for _, t in ranked[: args.market_top]]))
    if len(symbols) > MAX_SYMBOLS:
        raise UsageError(f"at most {MAX_SYMBOLS} symbols per run")
    cutoff = ctx.now() - timedelta(days=args.days)
    rows = []
    for symbol in symbols:
        try:
            news, status = news_for(ctx, symbol, args.news_count, cutoff, warnings)
        except (ConfigError, UsageError):
            raise
        except DeadlineExceeded as stop:
            missing.append({"symbol": symbol, "reason": f"{stop.reason}; this and later symbols not read"})
            break
        except DataError as error:
            missing.append({"symbol": symbol, "source": "news", "reason": error.reason})
            news, status = [], {"source": None, "asOf": None, "fallbackFrom": None, "found": 0, "kept": 0}
        row = {"symbol": symbol, "newsStatus": status, "news": news}
        if board is not None:
            row["mentions"] = mention_block(board.rows.get(symbol), board_as_of)
        rows.append(row)
    data = {
        "filters": {"days": args.days, "newsCount": args.news_count, "marketTop": args.market_top, "spikeRatio": SPIKE_RATIO},
        "catalystRules": CATALYSTS,
        "asOf": {mentions.SOURCE: board_as_of, "news": "per symbol: rows[].newsStatus.asOf"},
        "counts": {
            "symbols": len(rows),
            "headlines": sum(len(r["news"]) for r in rows),
            "withCatalyst": sum(1 for r in rows for n in r["news"] if n["catalysts"]),
            "mentionSpike3x": sum(1 for r in rows if r.get("mentions", {}).get("spike3x")),
        },
        "rows": rows,
    }
    return Result(data, warnings=warnings, missing=missing)
