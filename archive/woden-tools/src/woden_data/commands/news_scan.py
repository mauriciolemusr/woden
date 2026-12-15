"""`news-scan`: headlines with catalyst labels and retail mention counts, for symbols you name.

Raw data only. A catalyst tag is a keyword match on the headline text, a label and not a verdict.
`spike3x` is a plain flag: mentions today / mentions 24 h ago is 3 or more. Nothing is ranked or dropped
by a hidden rule; the only window is --days (shown in `filters`).
News source: Yahoo RSS `headline?s=SYM` (company items by ticker). Named backup per symbol when it fails: Yahoo v1 search,
then Nasdaq RSS. SEC filings of the company (8-K with a watch item, 6-K, S-1 family) are added as rows with `kind: "filing"`,
and Google News items whose title names the company (`"<Company>" stock when:Nd`) as rows with `kind: "name_search"`,
unless `--no-filings` or `--market-top`; a failed filings or name read is a warning, not a missing symbol.
Mentions: ApeWisdom (one read of all pages per run).
"""

import argparse
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .. import bardata, mentions, output
from ..core import Context, Result
from ..errors import ConfigError, DataError, DeadlineExceeded, UsageError
from ..sources import news_feeds, rss, sec_filings, yahoo_search
from ..sources._util import attempt, fetch_checked

NAME = "news-scan"
HELP = "Headlines (Yahoo RSS; Yahoo search backup) + SEC filings with catalyst labels and ApeWisdom mention counts for given symbols or the top mentioned."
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
    parser.add_argument("--symbols", "--symbol", dest="symbols", help="comma list of symbols (--symbol is the same option)")
    parser.add_argument("--symbols-file", metavar="PATH", help="text file, one symbol per line; # comments skipped")
    parser.add_argument("--market-top", type=_bounded(1, MAX_SYMBOLS), metavar="N",
                        help="use the N most mentioned symbols on ApeWisdom (by rank) as the symbol set")
    parser.add_argument("--days", type=_bounded(1, 90), default=7, help="keep headlines from the last N days (default 7)")
    parser.add_argument("--news-count", type=_bounded(1, yahoo_search.MAX_NEWS), default=10,
                        help=f"headlines asked per symbol, 1-{yahoo_search.MAX_NEWS} (default 10)")
    parser.add_argument("--no-mentions", action="store_true", help="skip ApeWisdom")
    parser.add_argument("--no-filings", action="store_true", help="skip the SEC filings rows (they are skipped with --market-top)")
    parser.add_argument("--force-fallback", action="store_true", help="skip Yahoo RSS; use the backups (Yahoo search, then Nasdaq RSS; EDGAR atom for filings)")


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
    data, info = fetch_checked(
        ctx, yahoo_search.URL, yahoo_search.params(symbol, count), source=yahoo_search.SOURCE,
        ttl=yahoo_search.TTL, parse=yahoo_search.check,
    )
    return yahoo_search.items(data), yahoo_search.SOURCE, info.fetched_at


def _feed(ctx: Context, source: str, url: str, params: dict):
    items, info = fetch_checked(
        ctx, url, params, source=source, ttl=rss.TTL, expect="text", parse=lambda text: rss.parse_items(text, source)
    )
    return items, source, info.fetched_at


def _yahoo_rss(ctx: Context, symbol: str, count: int):
    items, source, fetched = _feed(ctx, rss.YAHOO, rss.YAHOO_URL, {"s": symbol, "region": "US", "lang": "en-US"})
    return sorted(items, key=lambda i: i["published"] or datetime.min.replace(tzinfo=timezone.utc), reverse=True)[:count], source, fetched


def _nasdaq_rss(ctx: Context, symbol: str, count: int):
    return _feed(ctx, rss.NASDAQ, rss.NASDAQ_URL, {"symbol": symbol})


# Yahoo RSS is the primary (company items by ticker). Yahoo search is the named backup, then Nasdaq RSS.
SOURCES = (
    (rss.YAHOO, _yahoo_rss),
    (yahoo_search.SOURCE, lambda ctx, symbol, count: _search(ctx, symbol, count)),
    (rss.NASDAQ, _nasdaq_rss),
)


def _read_headlines(ctx: Context, symbol: str, count: int, force: bool, status: dict, warnings: list[str]):
    chain = SOURCES[1:] if force else SOURCES
    if force:
        status["fallbackFrom"] = {"source": rss.YAHOO, "reason": "forced by --force-fallback"}
        status["source"] = chain[0][0]
    first_error = None
    for index, (name, call) in enumerate(chain):
        got, error = attempt(call, ctx, symbol, count)
        if error is None:
            items, source, fetched = got
            status["source"], status["asOf"] = source, output.iso_ny(fetched)
            if index and not force:
                status["fallbackFrom"] = {"source": rss.YAHOO, "reason": first_error.reason}
                warnings.append(f"{symbol}: PRIMARY FAILED ({first_error.reason}); headlines come from backup source {source}")
            elif force:
                warnings.append(f"{symbol}: PRIMARY {rss.YAHOO} skipped (--force-fallback); headlines come from backup source {source}")
            return items, source
        if isinstance(error, DeadlineExceeded):
            raise error
        first_error = first_error or error
    raise first_error


def filing_rows(ctx: Context, symbol: str, cutoff, force: bool, warnings: list[str]) -> tuple[list[dict], str | None]:
    """SEC filings of the company as news rows: 8-K with a watch item, 6-K, and S-1 family. A failure is a warning.

    Return (rows, cleaned company name or None). The name feeds the Google News name search.
    """
    try:
        cik = sec_filings.find_cik(ctx, symbol)
        if cik is None:
            return [], None
        loaded = sec_filings.load(ctx, cik, force)
    except (ConfigError, UsageError, DeadlineExceeded):
        raise
    except DataError as error:
        warnings.append(f"{symbol}: SEC filings not read ({error.reason})")
        return [], None
    asof = output.iso_ny(loaded["fetched_at"])
    out = []
    for row in loaded["rows"]:
        if sec_filings.category(row["form"]) not in ("8-K", "6-K", "offering") or not sec_filings.wanted_by_form(row):
            continue
        when = datetime.fromisoformat(row["accepted_at"]) if row.get("accepted_at") else None
        if when is None or when < cutoff:
            continue
        title = sec_filings.describe(row)
        out.append(
            {
                "title": title, "link": row["url"], "publisher": "SEC EDGAR", "published": output.iso_ny(when),
                "relatedTickers": [symbol], "mentionsSymbol": True, "catalysts": tag(title), "kind": "filing",
                "source": loaded["source"], "asOf": asof, "form": row["form"], "items": row["items"],
            }
        )
    return out, news_feeds.clean_name(loaded["company"])


def name_rows(ctx: Context, symbol: str, company: str, days: int, count: int, cutoff, have: list[dict], warnings: list[str]) -> list[dict]:
    """Google News `"<Company>" stock when:Nd`: items whose title names the company and that no other row has (by link or title)."""
    got, error = attempt(
        fetch_checked, ctx, news_feeds.GOOGLE_URL, news_feeds.google_params(news_feeds.company_query(company, days)),
        source=news_feeds.GOOGLE, ttl=news_feeds.TTL, expect="text", parse=lambda text: rss.parse_items(text, news_feeds.GOOGLE),
    )
    if isinstance(error, DeadlineExceeded):
        raise error
    if error is not None:
        warnings.append(f"{symbol}: Google News name search failed ({error.reason})")
        return []
    items, info = got
    seen_links = {rss.link_key(r["link"]) for r in have}
    seen_titles = {rss.title_key(r["title"]) for r in have}
    out = []
    for item in (news_feeds.tidy_title(i) for i in items):
        if item["published"] is None or item["published"] < cutoff or not news_feeds.mentions_name(item, company):
            continue
        if rss.link_key(item["link"]) in seen_links or rss.title_key(item["title"]) in seen_titles:
            continue
        out.append(
            {
                "title": item["title"], "link": item["link"], "publisher": item.get("publisher"),
                "published": output.iso_ny(item["published"]), "relatedTickers": [], "mentionsSymbol": None,
                "catalysts": tag(item["title"]), "kind": "name_search", "source": news_feeds.GOOGLE, "asOf": output.iso_ny(info.fetched_at),
            }
        )
    out.sort(key=lambda r: r["published"], reverse=True)
    return out[:count]


def news_for(
    ctx: Context, symbol: str, count: int, cutoff, warnings: list[str], force: bool = False, filings: bool = True, days: int = 7
) -> tuple[list[dict], dict]:
    """Return (rows, status). status: source, asOf, fallbackFrom (reason or None), found, kept, filings."""
    status = {"source": rss.YAHOO, "asOf": None, "fallbackFrom": None}
    items, source = _read_headlines(ctx, symbol, count, force, status, warnings)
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
    status["filings"] = status["nameSearch"] = None
    if filings:
        extra, company = filing_rows(ctx, symbol, cutoff, force, warnings)
        status["filings"] = len(extra)
        rows.extend(extra)
        if company:
            named = name_rows(ctx, symbol, company, days, count, cutoff, rows, warnings)
            status["nameSearch"] = {"company": company, "added": len(named)}
            rows.extend(named)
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
            news, status = news_for(
                ctx, symbol, args.news_count, cutoff, warnings, force=args.force_fallback,
                filings=not (args.no_filings or args.market_top), days=args.days,
            )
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
