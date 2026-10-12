"""`card SYM`: one command, one envelope, everything a research card needs.

Blocks: price, technicals, score (v1), earnings (Nasdaq date cross-checked with E*TRADE), news,
sentiment (fast: ApeWisdom + StockTwits, Reddit skipped unless `--reddit`) and, with `--chart`, a PNG.
Every block has `source`, `asOf` and its own `status`. See `docs/woden-data-card.md`.

The work is done by the code that already exists (`bardata`, `techcalc`, `news`, `mentions`, `stocktwits`,
`reddit`, `scoring`, `chart`). The card only joins the results and adds the Nasdaq per-symbol earnings lookup.
The hosts run side by side, one thread each. The card never writes the mention store: only `screen` does.
"""

import argparse
from datetime import datetime, timedelta

from .. import bardata, cardparts, clock, etrade_bridge, mentions, output, scoring, techcalc
from ..core import Context, Result
from ..errors import DataError
from ..sources import reddit, rss, stocktwits
from . import news, screen

NAME = "card"
HELP = "One research card for a symbol: price, technicals, score, earnings (Nasdaq + E*TRADE), news, sentiment."
DEFAULT_TIMEOUT = 120.0

NEWS_DAYS, NEWS_LIMIT = 7, 10
SCORE_NEWS_DAYS = screen.NEWS_DAYS  # the score counts the news of the last 3 days
DEADLINE_MARGIN = 4.0  # seconds kept free for the E*TRADE call


def add_arguments(parser) -> None:
    parser.add_argument("symbol", metavar="SYM")
    parser.add_argument(
        "--news-days", type=news._bounded(news.MAX_DAYS), default=NEWS_DAYS, metavar="N",
        help=f"headlines of the last N days (default {NEWS_DAYS})",
    )
    parser.add_argument(
        "--news-limit", type=news._bounded(news.MAX_LIMIT), default=NEWS_LIMIT, metavar="N",
        help=f"at most N headlines (default {NEWS_LIMIT})",
    )
    parser.add_argument(
        "--reddit", action="store_true",
        help="also read Reddit: cached feeds, and a fetch only if the limit allows one now. Never waits",
    )
    parser.add_argument("--chart", action="store_true", help="also write the PNG chart (loads matplotlib)")
    parser.add_argument("--no-etrade", action="store_true", help="do not ask E*TRADE for its earnings date")


def _missing(block: str, source: str, reason: str) -> dict:
    return {"block": block, "source": source, "reason": reason}


def _first(*values):
    return next((v for v in values if v is not None), None)


# ---- blocks ----------------------------------------------------------------------------------


def _technical_blocks(outcome, tally, missing):
    """Return (price, technicals, loaded data, warnings)."""
    if not outcome.ok:
        for name in ("price", "technicals"):
            missing.append(_missing(name, "yahoo_chart", outcome.reason))
        failed = {"status": "error", "source": "yahoo_chart", "asOf": None, "reason": outcome.reason}
        return dict(failed), dict(failed), None, []
    loaded, data, notes = outcome.value
    tally.add(loaded.cache.hit)
    return cardparts.price_block(loaded, data), {"status": "ok", **data}, data, notes


def _score_block(tech: dict | None, mentions_today, baseline, news3d: int | None, news3d_scored: int | None) -> dict:
    """Score v1 with the inputs `screen` uses. `baseline` is the unrounded mean; `news3d_scored` follows the floor rule."""
    base = {"source": "scoring", "version": scoring.VERSION, "asOf": output.as_of()}
    if tech is None:
        return {**base, "status": "error", "reason": "technicals unavailable: the score needs the bars"}
    inputs = {
        "breakout": tech["breakout"]["flag"],
        "rsi14": tech["rsi14"],
        "volumeRatio": tech["volume"]["ratio"],
        "mentions": mentions_today,
        "mentionsBaseline": baseline,
        "news3d": news3d_scored,
    }
    result = scoring.score(inputs)
    return {
        **base,
        "status": "ok",
        "total": result["total"],
        "maxAvailable": result["maxAvailable"],
        "scoredComponents": result["scoredComponents"],
        "components": result["components"],
        "inputs": {**inputs, "mentionsBaseline": None if baseline is None else round(baseline, 2), "news3d": news3d},
    }


def _news_block(ctx: Context, outcome, days: int, limit: int, tally, missing: list) -> tuple[dict, int | None, int | None]:
    """Return (block, news3d, news3d for the score). Both are None when the news could not be read."""
    sources = "+".join((rss.YAHOO, rss.NASDAQ))
    if not outcome.ok:
        missing.append(_missing("news", sources, outcome.reason))
        return {"source": sources, "status": "error", "asOf": None, "reason": outcome.reason}, None, None
    result = outcome.value
    data = result.data
    now = ctx.now()
    stamped = [(datetime.fromisoformat(i["published"]), i) for i in data["items"]]
    in_range = [i for t, i in stamped if t >= now - timedelta(days=days)]
    news3d = sum(1 for t, _ in stamped if t >= now - timedelta(days=SCORE_NEWS_DAYS))
    failed = len(result.missing)
    for gap in result.missing:
        missing.append(_missing("news", gap["source"], gap["reason"]))
    caches = [c for c in data["cache"].values() if c is not None]
    for c in caches:
        tally.add(c["hit"])
    as_of = [v for v in data["asOf"].values() if v is not None]
    block = {
        "source": sources,
        "status": "partial" if failed else "ok",
        "asOf": min(as_of, default=None),
        "days": days,
        "limit": limit,
        "counts": {
            rss.YAHOO: sum(1 for i in in_range if rss.YAHOO in i["sources"]),
            rss.NASDAQ: sum(1 for i in in_range if rss.NASDAQ in i["sources"]),
            "merged": len(in_range),
            "returned": min(limit, len(in_range)),
            "news3d": news3d,
        },
        "cache": {"hit": bool(caches) and all(c["hit"] for c in caches), "fetchedAt": min((c["fetchedAt"] for c in caches), default=None)},
        "items": [
            {"title": i["title"], "publisher": i["publisher"], "published": i["published"], "link": cardparts.clean_link(i["link"])}
            for i in in_range[:limit]
        ],
    }
    # a feed that failed can hide stories: the count is a floor, scored only when the floor meets the rule
    scored = news3d if not failed or news3d >= scoring.NEWS_MIN else None
    return block, news3d, scored


def _reddit_failed(reason: str) -> tuple[dict, list, list]:
    block = {"source": reddit.SOURCE, "status": "error", "reason": reason, "counts": {"ok": 0, "skipped": 0, "rateLimited": 0, "error": 3}, "subs": {}}
    return block, [], [{"sub": "all", "reason": reason}]


def _sentiment_block(ctx: Context, done: dict, reddit_pack, symbol: str, today, tally, missing: list, warnings: list):
    """Return (block, mentions today, unrounded baseline) for the sentiment block and the score."""
    board_out = done["apewisdom"]
    board = board_out.value if board_out.ok else None
    baseline_info = mentions.baseline_for(mentions.baselines(ctx, today), symbol)
    full, notes = screen._mentions_block(board, symbol, baseline_info, board_out.reason)
    warnings.extend(notes)
    if board is None:
        ape = {"source": mentions.SOURCE, "status": "error", "asOf": None, "reason": board_out.reason}
        missing.append(_missing("sentiment", mentions.SOURCE, board_out.reason))
    else:
        tally.add(True, board.cache_hits)
        tally.add(False, board.pages_read - board.cache_hits)
        ape = {"status": "ok", **full}
        if board.failure:
            ape["status"] = "partial"
            missing.append(_missing("sentiment", mentions.SOURCE, board.failure))

    st_out = done["stocktwits"]
    if st_out.ok:
        st, notes = st_out.value
        warnings.extend(notes)
        tally.add(st["cache"]["hit"])
        stocktwits_part = {
            "source": st["source"], "status": "ok", "asOf": st["asOf"], "messages": st["messages"], "bullish": st["bullish"],
            "bearish": st["bearish"], "untagged": st["untagged"], "messagesPerHour": st["messagesPerHour"], "cache": st["cache"],
        }
    else:
        stocktwits_part = {"source": stocktwits.SOURCE, "status": "error", "asOf": None, "reason": st_out.reason}
        missing.append(_missing("sentiment", stocktwits.SOURCE, st_out.reason))

    red_block, red_notes, red_gaps = reddit_pack
    for feed in red_block["subs"].values():
        if feed["status"] == "ok":
            tally.add(feed["cache"]["hit"])
    if red_block["status"] == "skipped" and all(f["reason"] == "not_requested" for f in red_block["subs"].values()):
        red_block = {"source": reddit.SOURCE, "status": "skipped", "reason": "not_requested", "hint": "add --reddit to read the cached feeds"}
        warnings.append("reddit SKIPPED: not requested (the card default); add --reddit to read the cached feeds")
    else:
        warnings.extend(w.replace("use --reddit-wait to read them", "run `sentiment SYM --reddit-wait` to wait for them") for w in red_notes)
    for gap in red_gaps:
        missing.append(_missing("sentiment", reddit.SOURCE, f"{gap['sub']}: {gap['reason']}"))

    red_status = {"rate_limited": "error"}.get(red_block["status"], red_block["status"])
    block = {
        "source": "+".join((mentions.SOURCE, stocktwits.SOURCE, reddit.SOURCE)),
        "status": cardparts.worst([ape["status"], stocktwits_part["status"], red_status]),
        "asOf": min((p["asOf"] for p in (ape, stocktwits_part) if p.get("asOf")), default=None),
        "apewisdom": ape,
        "stocktwits": stocktwits_part,
        "reddit": red_block,
    }
    return block, full["mentions"], baseline_info[0]


def _etrade_part(ctx: Context, args, state: str, outcome) -> dict:
    source = "etrade_quotes"
    if args.no_etrade:
        return {"status": "skipped", "source": source, "reason": "not_requested"}
    if state != etrade_bridge.ACTIVE:
        return {"status": "skipped", "source": source, "reason": "no_live_token", "tokenState": state}
    reply = outcome.value if outcome.ok else None
    if reply is None or reply.status != "ok":
        reason = outcome.reason if reply is None else reply.reason
        return {"status": "error", "source": source, "asOf": None, "date": None, "reason": reason}
    return {
        "status": "ok", "source": source, "asOf": output.iso_ny(ctx.now()),
        "date": reply.date.isoformat() if reply.date else None, "quoteStatus": reply.quote_status,
        "note": reply.reason or (None if reply.date else "E*TRADE gives no next earnings date for this symbol"),
    }


def _earnings_block(ctx: Context, outcome, etrade: dict, tally, missing: list, warnings: list) -> dict:
    if not outcome.ok:
        reason = outcome.reason
        nasdaq_part = {"status": "error", "source": cardparts.ENDPOINT_SOURCE, "method": None, "asOf": None, "date": None, "reason": reason}
        last = {"status": "skipped", "reason": "the Nasdaq lookup failed"}
    else:
        found, last, last_info = outcome.value
        nasdaq_part = found.part
        warnings.extend(found.warnings)
        for info in found.infos:
            tally.add(info.hit)
        if last_info is not None:
            tally.add(last_info.hit)
    if nasdaq_part["status"] == "error":
        missing.append(_missing("earnings", nasdaq_part["source"], nasdaq_part["reason"]))
    if last["status"] == "error":
        warnings.append(f"earnings: the last report date is unknown ({last['reason']})")
    if etrade["status"] == "error":
        missing.append(_missing("earnings.etrade", etrade["source"], etrade["reason"]))
    elif etrade["status"] == "skipped" and etrade["reason"] == "no_live_token":
        warnings.append(
            f"earnings: E*TRADE cross-check skipped, no live token (state {etrade['tokenState']}); the date is from Nasdaq only"
        )
    if etrade.get("note") and etrade["status"] == "ok" and etrade["date"] is None and etrade["note"].startswith("unreadable"):
        warnings.append(f"earnings: E*TRADE {etrade['note']}")
    agree, disagreement, note = cardparts.compare(nasdaq_part.get("date"), etrade.get("date"), etrade["status"])
    block = {
        "source": "+".join((nasdaq_part["source"], etrade["source"])),
        "status": nasdaq_part["status"],
        "asOf": nasdaq_part["asOf"],
        "nasdaq": nasdaq_part,
        "lastReport": last,
        "etrade": etrade,
        "agree": agree,
    }
    if disagreement is not None:
        block["disagreement"] = disagreement
        warnings.append(
            f"earnings date DISAGREE: Nasdaq {disagreement['nasdaq']} vs E*TRADE {disagreement['etrade']} "
            f"({disagreement['days']} day(s) apart); both are shown, none is chosen"
        )
    elif note is not None:
        block["agreeNote"] = note
    return block


def _chart_block(ctx: Context, symbol: str, missing: list, warnings: list) -> dict:
    from . import chart  # the module loads matplotlib inside its own run, only now

    source = "woden_data.chart"
    outcome = cardparts.guarded(chart.run, argparse.Namespace(symbol=symbol, days=chart.DEFAULT_DAYS, out=None), ctx)
    if not outcome.ok:
        missing.append(_missing("chart", source, outcome.reason))
        return {"source": source, "status": "error", "asOf": None, "reason": outcome.reason}
    result = outcome.value
    warnings.extend(result.warnings)
    data = result.data
    keys = ("path", "bytes", "width", "height", "days", "firstDate", "lastDate", "partialLastBar")
    return {"source": source, "status": "ok", "asOf": data["asOf"], **{k: data[k] for k in keys}, "cache": data["cache"]}


# ---- run -------------------------------------------------------------------------------------


def _printed_chars(data: dict, warnings: list, missing: list) -> int:
    """Length of the JSON text the command line prints for this data, without `data.footprint` and the newline."""
    if missing:  # the same extra keys the command line adds for a partial result
        body = output.envelope(
            NAME, data, warnings, complete=False, missing=missing, error="partial_data",
            reason=f"no data for {len(missing)} item(s); see missing",
        )
        body["ok"] = False
    else:
        body = output.envelope(NAME, data, warnings)
    return len(output._dump(body))


def run(args, ctx: Context) -> Result:
    symbol = bardata.check_symbol(args.symbol)
    started = clock.monotonic()
    today = ctx.now().astimezone(output.NY).date()
    state = "NO_TOKEN" if args.no_etrade else etrade_bridge.token_state()
    ask_etrade = not args.no_etrade and state == etrade_bridge.ACTIVE
    tally = cardparts.Tally()

    def bars():
        loaded = bardata.load(ctx, symbol)
        data, notes = techcalc.compute(loaded)
        return loaded, data, notes

    def earnings():
        found = cardparts.next_report(ctx, symbol, today)
        if found.error is not None:
            return found, {"status": "skipped", "reason": "the Nasdaq lookup failed"}, None
        last, info = cardparts.last_report(ctx, symbol)
        return found, last, info

    jobs = {
        "bars": bars,
        "earnings": earnings,
        "news": lambda: news.run(argparse.Namespace(symbol=symbol, days=max(args.news_days, SCORE_NEWS_DAYS), limit=news.MAX_LIMIT), ctx),
        "apewisdom": lambda: mentions.read_all(ctx),
        "stocktwits": lambda: stocktwits.read(ctx, symbol),
    }
    if args.reddit:
        jobs["reddit"] = lambda: reddit.read(ctx, symbol, False, False)  # cached feeds, a fetch only if allowed now
    if ask_etrade:
        jobs["etrade"] = lambda: etrade_bridge.next_earning_date(symbol, ctx.deadline.remaining() - DEADLINE_MARGIN)

    counting = cardparts.CountingSession(ctx.http.session)
    ctx.http.session = counting
    try:
        done = cardparts.run_jobs(jobs)
        if not args.reddit:
            reddit_pack = reddit.read(ctx, symbol, False, True)  # skipped: no request, no cache read
        else:
            reddit_pack = done["reddit"].value if done["reddit"].ok else _reddit_failed(done["reddit"].reason)
        missing: list[dict] = []
        warnings: list[str] = []
        price, technicals, tech_data, notes = _technical_blocks(done["bars"], tally, missing)
        warnings.extend(notes)
        news_block, news3d, news3d_scored = _news_block(ctx, done["news"], args.news_days, args.news_limit, tally, missing)
        sentiment, mentions_today, baseline = _sentiment_block(ctx, done, reddit_pack, symbol, today, tally, missing, warnings)
        score = _score_block(tech_data, mentions_today, baseline, news3d, news3d_scored)
        etrade = _etrade_part(ctx, args, state, done.get("etrade"))
        earnings_block = _earnings_block(ctx, done["earnings"], etrade, tally, missing, warnings)
        data = {
            "symbol": symbol,
            "asOf": output.as_of(),
            "price": price,
            "technicals": technicals,
            "score": score,
            "earnings": earnings_block,
            "news": news_block,
            "sentiment": sentiment,
        }
        if args.chart:
            data["chart"] = _chart_block(ctx, symbol, missing, warnings)
    finally:
        ctx.http.session = counting.inner

    blocks = [b for k, b in data.items() if isinstance(b, dict) and "status" in b]
    if not any(b["status"] in ("ok", "partial") for b in blocks):
        first = next((o.error for o in done.values() if o.error is not None), None)
        if first is not None:
            raise first  # nothing worked: the whole command fails, like `sentiment` and `scan`
    warnings = list(dict.fromkeys(warnings))
    requests = dict(counting.counts)
    reply = done["etrade"].value if ask_etrade and done["etrade"].ok else None
    if reply is not None and reply.requests:
        requests[reply.host] = requests.get(reply.host, 0) + reply.requests
    chars = _printed_chars(data, warnings, missing)
    data["footprint"] = {
        "requests": dict(sorted(requests.items())),
        "requestsTotal": sum(requests.values()),
        "cacheHits": tally.hits,
        "cacheMisses": tally.misses,
        "seconds": round(clock.monotonic() - started, 2),
        "chars": chars,
        "charsNote": "length of the printed JSON without data.footprint and the newline",
    }
    return Result(data, warnings, missing)
