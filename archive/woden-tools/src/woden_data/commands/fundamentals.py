"""`fundamentals SYM`: cash, debt, shares, revenue, net income, operating cash flow, capex, free cash flow (TTM) from SEC filings, and forward P/E from Yahoo.

`--force-fallback` makes no network call. It reads the cached SEC facts of any age (named backup), marks the result `stale`,
and sets forwardPe to null (Yahoo has no backup). With no cached facts it fails with "no backup source".
"""

from datetime import datetime

from .. import bardata, output
from ..core import Context, Result
from ..errors import ConfigError, DataError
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


def add_arguments(parser) -> None:
    parser.add_argument("symbol", metavar="SYM")
    parser.add_argument("--force-fallback", action="store_true", help="skip the live SEC / Yahoo reads; use the cached SEC facts of any age (labelled stale)")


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


def _forced(forced: bool, caches: dict) -> dict:
    if not forced:
        return {}
    facts = caches.get("facts") or caches["tickers"]
    return {
        "stale": True,
        "fallback": {"from": f"{sec.SOURCE} (live)", "reason": "forced by --force-fallback", "to": f"{sec.SOURCE} (cache)", "cachedAt": facts["fetchedAt"]},
    }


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


def run(args, ctx: Context) -> Result:
    symbol = bardata.check_symbol(args.symbol)
    forced = bool(getattr(args, "force_fallback", False))
    if not forced:
        sec.config_check()
    today = ctx.now().astimezone(output.NY).date()
    cik, tickers_info = sec.cached_cik(ctx, symbol) if forced else sec.load_cik(ctx, symbol)
    caches = {"tickers": tickers_info.to_dict(), "facts": None}
    day = today.isoformat()
    note = []  # forced-fallback warning, put first in every result below
    if forced:
        note = [f"PRIMARY {sec.SOURCE} (live) skipped (--force-fallback); values come from backup source local cache of {sec.SOURCE}, STALE"]
    if cik is None:
        reason = "symbol is not in the SEC ticker file (unknown symbol, or a fund or other non-registrant)"
        return _result(symbol, None, False, reason, None, None, day, caches, note, extra=_forced(forced, caches))
    slim, facts_info, merged = sec.cached_company(ctx, cik) if forced else sec.load_company(ctx, cik)
    reason = sec.not_applicable_reason(slim)
    if reason is not None:
        name = slim.get("entityName") if slim else None
        return _result(symbol, cik, False, reason, None, name, day, caches, note, extra=_forced(forced, caches))
    caches["facts"] = facts_info.to_dict()
    values, warnings = sec.extract(slim, today)
    warnings = note + warnings
    reason = sec.foreign_without_values_reason(slim, values)
    if reason is not None:
        return _result(symbol, cik, False, reason, None, slim.get("entityName"), day, caches, warnings, extra=_forced(forced, caches))
    if merged:
        warnings.append(f"facts of the predecessor CIK {', '.join(str(c) for c in merged)} are joined with CIK {cik}")
    if forced:
        pe = None
        warnings.append("forwardPe: Yahoo has no backup source; set to null under --force-fallback")
    else:
        pe = forward_pe(ctx, symbol, today, warnings)
    filed = [v["filed"] for v in values.values() if v is not None]
    as_of = max(filed) if filed else day
    extra = {
        "taxonomy": "ifrs-full" if sec.is_foreign(slim) else "us-gaap",
        "predecessorCiks": merged,
        **_forced(forced, caches),
    }
    return _result(symbol, cik, True, None, values, slim.get("entityName"), as_of, caches, warnings, pe, extra)
