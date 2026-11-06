"""`quote A,B,C`: current quote fields for up to 100 symbols, as the source sends them.

Primary: Yahoo v7 quote (cookie + crumb handled by the client). Named backup when it fails: E*TRADE quotes
(read only, needs an ACTIVE token), with fewer fields. `relativeVolume3m` = volume / avgVolume3m is the only
computed value. No ranking, no filter.

`--force-fallback` skips Yahoo and reads E*TRADE only. If E*TRADE gives no row, the command fails (exit non-zero);
it never falls back to Yahoo under this flag.
"""

from pathlib import Path

from .. import bardata, etrade_bridge, output
from ..core import Context, Result
from ..errors import ConfigError, DataError, DeadlineExceeded, Unavailable, UsageError
from ..sources import yahoo_quote

NAME = "quote"
HELP = "Current quote fields (price, volume, avg volume, 52-week range, market cap, P/E ...) for given symbols. Yahoo; backup E*TRADE."
DEFAULT_TIMEOUT = 60.0
ETRADE_SOURCE = "etrade_quotes"
ETRADE_BATCH = 25


def add_arguments(parser) -> None:
    parser.add_argument("symbols", nargs="*", metavar="A,B,C", help="symbols, space or comma separated (at most %d)" % yahoo_quote.MAX_SYMBOLS)
    parser.add_argument("--symbols-file", metavar="PATH", help="text file, one symbol per line; # comments skipped")
    parser.add_argument("--force-fallback", action="store_true", help="skip Yahoo; use the E*TRADE quotes backup (read only; fewer fields)")


def _symbols(args) -> list[str]:
    out: list[str] = []
    for token in args.symbols or []:
        out.extend(p.strip() for p in token.split(",") if p.strip())
    if args.symbols_file:
        try:
            text = Path(args.symbols_file).read_text(encoding="utf-8-sig")
        except OSError:
            raise UsageError("cannot read the symbols file") from None
        for line in text.splitlines():
            line = line.split("#", 1)[0].strip()
            if line:
                out.append(line.split()[0])
    symbols = list(dict.fromkeys(bardata.check_symbol(s) for s in out))
    if not symbols:
        raise UsageError("give symbols, for example: quote AMD,GME")
    if len(symbols) > yahoo_quote.MAX_SYMBOLS:
        raise UsageError(f"at most {yahoo_quote.MAX_SYMBOLS} symbols per run")
    return symbols


def _with_ratio(row: dict) -> dict:
    vol, avg = row.get("volume"), row.get("avgVolume3m")
    row["relativeVolume3m"] = round(vol / avg, 2) if isinstance(vol, (int, float)) and avg else None
    return row


def _etrade_row(item: dict) -> dict:
    d = item.get("All") if isinstance(item.get("All"), dict) else {}
    return {
        "symbol": str(item.get("symbol", "")).upper(),
        "name": d.get("companyName"), "exchange": d.get("primaryExchange"), "marketState": item.get("quoteStatus"),
        "price": d.get("lastTrade"), "change": d.get("changeClose"), "changePct": d.get("changeClosePercentage"),
        "open": d.get("open"), "dayHigh": d.get("high"), "dayLow": d.get("low"), "previousClose": d.get("previousClose"),
        "volume": d.get("totalVolume"), "avgVolume3m": d.get("averageVolume"), "avgVolume10d": None,
        "bid": d.get("bid"), "ask": d.get("ask"), "bidSize": d.get("bidSize"), "askSize": d.get("askSize"),
        "marketCap": d.get("marketCap"), "sharesOutstanding": d.get("sharesOutstanding"),
        "fiftyTwoWeekHigh": d.get("high52"), "fiftyTwoWeekLow": d.get("low52"), "fiftyDayAverage": None,
        "twoHundredDayAverage": None, "trailingPE": d.get("pe"), "forwardPE": None, "epsTtm": d.get("eps"),
        "epsForward": None, "priceToBook": None, "dividendYield": d.get("yield"),
        "preMarketPrice": None, "postMarketPrice": None, "delayMinutes": 15 if item.get("delayed") else 0,
        "quoteSource": "E*TRADE", "priceTime": yahoo_quote.iso(item.get("dateTimeUTC")),
        "postMarketTime": None, "preMarketTime": None,
    }


def _etrade_backup(symbols: list[str], seconds: float) -> tuple[list[dict], str]:
    if etrade_bridge.token_state() != etrade_bridge.ACTIVE:
        return [], "E*TRADE token is not active"
    rows: list[dict] = []
    for i in range(0, len(symbols), ETRADE_BATCH):
        reply = etrade_bridge.stock_quotes(symbols[i : i + ETRADE_BATCH], seconds)
        if reply.status != "ok":
            return rows, reply.reason or "E*TRADE quote failed"
        rows.extend(_etrade_row(q) for q in reply.quotes)
    return rows, ""


def run(args, ctx: Context) -> Result:
    symbols = _symbols(args)
    warnings: list[str] = []
    fallback = None
    forced = bool(getattr(args, "force_fallback", False))
    try:
        if forced:
            raise Unavailable("forced by --force-fallback")
        raw = yahoo_quote.check(ctx.http.get_crumbed(yahoo_quote.URL, yahoo_quote.params(symbols)))
        source = yahoo_quote.SOURCE
        rows = [yahoo_quote.row(r) for r in raw]
    except (ConfigError, UsageError, DeadlineExceeded):
        raise
    except DataError as primary:
        rows, why = _etrade_backup(symbols, max(5.0, ctx.deadline.remaining() - 2))
        if not rows:
            if forced:
                raise Unavailable(f"--force-fallback: backup source {ETRADE_SOURCE} gave no rows ({why or 'empty reply'})") from None
            raise
        fallback = {"from": yahoo_quote.SOURCE, "reason": primary.reason, "to": ETRADE_SOURCE, "backupReason": why or None}
        source = ETRADE_SOURCE
        if forced:
            warnings.append(
                f"PRIMARY {yahoo_quote.SOURCE} skipped (--force-fallback); data comes from backup source {ETRADE_SOURCE} (fewer fields; null = not provided)"
            )
        else:
            warnings.append(
                f"PRIMARY FAILED ({primary.reason}); data comes from backup source {ETRADE_SOURCE} (fewer fields; null = not provided)"
            )
    as_of = output.as_of()
    for r in rows:
        _with_ratio(r)
        r["source"], r["asOf"] = source, as_of
    got = {r["symbol"] for r in rows}
    missing = [{"symbol": s, "source": source, "reason": "symbol not in the reply"} for s in symbols if s not in got]
    position = {s: i for i, s in enumerate(symbols)}
    rows.sort(key=lambda r: position.get(r["symbol"], 10**6))
    if any((r.get("delayMinutes") or 0) > 0 for r in rows):
        warnings.append("some quotes are delayed; see delayMinutes per row")
    if source == yahoo_quote.SOURCE:
        warnings.append("Yahoo quotes can be delayed 15-20 minutes: check priceTime and delayMinutes before you trade on a price")
    data = {"source": source, "fallback": fallback, "asOf": {source: as_of}, "counts": {"asked": len(symbols), "rows": len(rows)}, "rows": rows}
    return Result(data, warnings=warnings, missing=missing)
