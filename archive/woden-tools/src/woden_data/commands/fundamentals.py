"""`fundamentals SYM`: cash, debt, shares, revenue, net income, operating cash flow, capex, free cash flow (TTM) from SEC filings, and forward P/E from Yahoo."""

import json
from datetime import datetime

from .. import bardata, output
from ..core import CacheInfo, Context, Result
from ..errors import ConfigError, DataError, Unavailable
from ..sources import sec, yahoo_quote

NAME = "fundamentals"
HELP = (
    "Latest cash, total debt, shares outstanding, revenue / net income / operating cash flow / capex / free cash flow (TTM) "
    "from SEC company facts (US GAAP, or IFRS for 20-F / 40-F filers), plus forward P/E from Yahoo."
)

VALUE_FIELDS = (
    "cash", "debt", "sharesOutstanding", "revenueTtm", "netIncomeTtm", "operatingCashFlowTtm", "capexTtm", "freeCashFlowTtm",
)
FORWARD_PE_STALE_DAYS = 5
ANY_AGE = 1e10  # seconds: a stored SEC entry of any age is good enough under --force-fallback


def add_arguments(parser) -> None:
    parser.add_argument("symbol", metavar="SYM")
    parser.add_argument("--force-fallback", action="store_true",
                        help="no network: use the stored SEC facts of any age (labelled stale); skip the Yahoo forward P/E")


def _result(symbol, cik, applicable, reason, values, name, as_of, caches, warnings, forward_pe=None, extra=None) -> Result:
    data = {
        "symbol": symbol,
        "cik": cik,
        "entityName": name,
        "source": sec.SOURCE,
        "asOf": as_of,
        "applicable": applicable,
        "reason": reason,
        **{field: (values or {}).get(field) for field in VALUE_FIELDS},
        "forwardPe": forward_pe,
        **(extra or {}),
        "cache": caches,
    }
    return Result(data, warnings)


def forward_pe(ctx: Context, symbol: str, today, warnings: list[str]) -> dict | None:
    """Forward P/E from the Yahoo quote (the crumb path of `quote`). Null with a warning when Yahoo gives none."""
    ysym = symbol.replace(".", "-")  # Yahoo writes BRK-B
    try:
        rows = yahoo_quote.check(ctx.http.get_crumbed(yahoo_quote.URL, yahoo_quote.params([ysym])))
    except ConfigError:
        raise
    except DataError as error:
        warnings.append(f"forwardPe: Yahoo quote failed ({error.reason}); set to null")
        return None
    row = next((yahoo_quote.row(r) for r in rows if str(r["symbol"]).upper() == ysym), None)
    value = row.get("forwardPE") if row else None
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        warnings.append(f"forwardPe: Yahoo has no forward P/E for {symbol} (no analyst estimate?); set to null")
        return None
    stamp = row.get("priceTime")
    as_of = datetime.fromisoformat(stamp).astimezone(output.NY).date() if stamp else today
    stale = (today - as_of).days > FORWARD_PE_STALE_DAYS
    if stale:
        warnings.append(f"stale data: forwardPe comes from a quote of {as_of.isoformat()}")
    return {"value": value, "unit": "ratio", "source": yahoo_quote.SOURCE, "asOf": as_of.isoformat(), "stale": stale}


def _stored(ctx: Context, key: str, what: str) -> tuple[object, CacheInfo]:
    hit = ctx.cache.get_response(key, ANY_AGE, ctx.now())
    if hit is None:
        raise Unavailable(f"no backup source: no stored {what} (run the command once without --force-fallback)")
    return json.loads(hit[0]), CacheInfo(True, hit[1])


def run_cached(args, ctx: Context) -> Result:
    """`--force-fallback`: the primary (live SEC + Yahoo) is skipped. Backup = the stored SEC entries, any age. No request is sent."""
    symbol = bardata.check_symbol(args.symbol)
    today = ctx.now().astimezone(output.NY).date()
    mapping, tickers_info = _stored(ctx, "sec_tickers_map", "SEC ticker map")
    cik = mapping.get(symbol.replace(".", "-"))
    caches = {"tickers": tickers_info.to_dict(), "facts": None}
    day = today.isoformat()
    if cik is None:
        return _result(symbol, None, False, "symbol is not in the stored SEC ticker file", None, None, day, caches, [], extra=_label(tickers_info, ctx))
    slim, facts_info = _stored(ctx, f"sec_facts_slim4:{cik:010d}", f"SEC facts for {symbol}")
    merged = []
    old_cik = sec.PREDECESSOR_CIKS.get(cik)
    if old_cik is not None:
        try:
            old, _ = _stored(ctx, f"sec_facts_slim4:{old_cik:010d}", "predecessor facts")
            slim, merged = sec.merge_slim(slim, old), [old_cik]
        except Unavailable:
            pass  # the predecessor entry is optional; the TTM sums may then be short
    reason = sec.not_applicable_reason(slim)
    if reason is not None:
        return _result(symbol, cik, False, reason, None, slim.get("entityName") if slim else None, day, caches, [], extra=_label(facts_info, ctx))
    caches["facts"] = facts_info.to_dict()
    values, warnings = sec.extract(slim, today)
    reason = sec.foreign_without_values_reason(slim, values)
    if reason is not None:
        return _result(symbol, cik, False, reason, None, slim.get("entityName"), day, caches, warnings, extra=_label(facts_info, ctx))
    age = _label(facts_info, ctx)
    warnings.insert(0, (
        f"PRIMARY {sec.SOURCE} skipped (--force-fallback); values come from backup source local cache "
        f"(SEC facts fetched {output.iso_ny(facts_info.fetched_at)}, {age['cacheAgeDays']} days old), STALE (not refreshed)"))
    warnings.append("forwardPe: PRIMARY yahoo_quote skipped (--force-fallback); no backup for forward P/E; set to null")
    if merged:
        warnings.append(f"facts of the predecessor CIK {', '.join(str(c) for c in merged)} are joined with CIK {cik}")
    filed = [v["filed"] for v in values.values() if v is not None]
    extra = {
        "taxonomy": "ifrs-full" if sec.is_foreign(slim) else "us-gaap",
        "predecessorCiks": merged,
        **age,
    }
    return _result(symbol, cik, True, None, values, slim.get("entityName"), max(filed) if filed else day, caches, warnings, None, extra)


def _label(info: CacheInfo, ctx: Context) -> dict:
    days = max(0, (ctx.now() - info.fetched_at).days)
    return {"stale": True, "cacheAgeDays": days,
            "fallback": {"from": sec.SOURCE, "reason": "forced by --force-fallback", "to": "local_cache",
                         "cachedAt": output.iso_ny(info.fetched_at)}}


def run(args, ctx: Context) -> Result:
    if getattr(args, "force_fallback", False):
        return run_cached(args, ctx)
    symbol = bardata.check_symbol(args.symbol)
    sec.config_check()
    today = ctx.now().astimezone(output.NY).date()
    cik, tickers_info = sec.load_cik(ctx, symbol)
    caches = {"tickers": tickers_info.to_dict(), "facts": None}
    day = today.isoformat()
    if cik is None:
        reason = "symbol is not in the SEC ticker file (unknown symbol, or a fund or other non-registrant)"
        return _result(symbol, None, False, reason, None, None, day, caches, [])
    slim, facts_info, merged = sec.load_company(ctx, cik)
    reason = sec.not_applicable_reason(slim)
    if reason is not None:
        name = slim.get("entityName") if slim else None
        return _result(symbol, cik, False, reason, None, name, day, caches, [])
    caches["facts"] = facts_info.to_dict()
    values, warnings = sec.extract(slim, today)
    reason = sec.foreign_without_values_reason(slim, values)
    if reason is not None:
        return _result(symbol, cik, False, reason, None, slim.get("entityName"), day, caches, warnings)
    if merged:
        warnings.append(f"facts of the predecessor CIK {', '.join(str(c) for c in merged)} are joined with CIK {cik}")
    pe = forward_pe(ctx, symbol, today, warnings)
    filed = [v["filed"] for v in values.values() if v is not None]
    as_of = max(filed) if filed else day
    extra = {
        "taxonomy": "ifrs-full" if sec.is_foreign(slim) else "us-gaap",
        "predecessorCiks": merged,
    }
    return _result(symbol, cik, True, None, values, slim.get("entityName"), as_of, caches, warnings, pe, extra)
