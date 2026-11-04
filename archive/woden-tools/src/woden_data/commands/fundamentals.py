"""`fundamentals SYM`: cash, debt, shares, revenue, net income, operating cash flow, capex and free cash flow (TTM) from SEC filings."""

from .. import bardata, output
from ..core import Context, Result
from ..sources import sec

NAME = "fundamentals"
HELP = "Latest cash, total debt, shares outstanding, revenue / net income / operating cash flow / capex / free cash flow (TTM) from SEC company facts."

VALUE_FIELDS = (
    "cash", "debt", "sharesOutstanding", "revenueTtm", "netIncomeTtm", "operatingCashFlowTtm", "capexTtm", "freeCashFlowTtm",
)


def add_arguments(parser) -> None:
    parser.add_argument("symbol", metavar="SYM")


def _result(symbol, cik, applicable, reason, values, name, as_of, caches, warnings) -> Result:
    data = {
        "symbol": symbol,
        "cik": cik,
        "entityName": name,
        "source": sec.SOURCE,
        "asOf": as_of,
        "applicable": applicable,
        "reason": reason,
        **{field: (values or {}).get(field) for field in VALUE_FIELDS},
        "cache": caches,
    }
    return Result(data, warnings)


def run(args, ctx: Context) -> Result:
    symbol = bardata.check_symbol(args.symbol)
    sec.config_check()
    today = ctx.now().astimezone(output.NY).date()
    cik, tickers_info = sec.load_cik(ctx, symbol)
    caches = {"tickers": tickers_info.to_dict(), "facts": None}
    day = today.isoformat()
    if cik is None:
        reason = "symbol is not in the SEC ticker file (unknown symbol, or a fund or other non-registrant)"
        return _result(symbol, None, False, reason, None, None, day, caches, [])
    slim, facts_info = sec.load_facts(ctx, cik)
    reason = sec.not_applicable_reason(slim)
    if reason is not None:
        name = slim.get("entityName") if slim else None
        return _result(symbol, cik, False, reason, None, name, day, caches, [])
    caches["facts"] = facts_info.to_dict()
    values, warnings = sec.extract(slim, today)
    filed = [v["filed"] for v in values.values() if v is not None]
    as_of = max(filed) if filed else day
    return _result(symbol, cik, True, None, values, slim.get("entityName"), as_of, caches, warnings)
