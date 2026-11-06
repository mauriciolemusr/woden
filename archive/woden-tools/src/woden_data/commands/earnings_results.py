"""`earnings-results SYM[,SYM]`: the earnings result of a company after it reports.

Only for names you pass in (or `--held`: held and plan names). There is no blanket pull of all reporters.
Per symbol:
- SEC: the newest 8-K with item 2.02 in the last `--days` days, with the link to exhibit 99.1 (the press release).
  A foreign filer that files 6-K has no item 2.02: the block says so.
- Results: revenue (net sales) and gross margin read from the exhibit 99.1 text (the income statement table, then the prose).
  A company that states no gross profit gets `grossMargin: null` and a note.
- Nasdaq earnings surprise: EPS reported against the consensus forecast. Backup (`--force-fallback` or on failure):
  the Nasdaq earnings calendar day, which has the consensus forecast only (`epsActual` null).
- E*TRADE: the last trade and the `ahFlag` (after-hours flag) of a read-only quote, when the token is ACTIVE.
  `afterHoursPct` is the last trade against the regular close of the report date (from daily bars), only when `ahFlag` is true.
Times are Central Time.
"""

from datetime import date, timedelta, timezone, datetime

from .. import bardata, etrade_bridge, output
from ..core import Context, Result
from ..errors import ConfigError, DataError, DeadlineExceeded, UsageError
from ..sources import earnings_release, nasdaq, nasdaq_surprise, sec_filings
from ..sources._cal import to_ct
from ..sources._util import attempt
from . import _calendar
from . import calendar as cal
from .company_news import _bounded

NAME = "earnings-results"
HELP = "Earnings result of named companies: SEC 8-K item 2.02 + exhibit 99.1 link, Nasdaq EPS vs consensus, E*TRADE after-hours quote."
DEFAULT_TIMEOUT = 90.0
MAX_SYMBOLS = 12


def add_arguments(parser) -> None:
    parser.add_argument("symbols", nargs="*", metavar="SYM", help="symbols (space or comma separated); only names you pass in")
    parser.add_argument("--held", action="store_true", help="add held and plan names from the Woden workspace")
    parser.add_argument("--workspace", metavar="DIR", default=None, help="the Woden workspace folder (default: the live one)")
    parser.add_argument("--days", type=_bounded(1, 60), default=10, help="look for a 2.02 8-K in the last N days (default 10)")
    parser.add_argument("--no-etrade", action="store_true", help="skip the E*TRADE after-hours read")
    parser.add_argument("--force-fallback", action="store_true", help="use the backups: EDGAR atom for SEC, the Nasdaq calendar for the consensus")


def pick_symbols(args, warnings: list[str]) -> list[str]:
    names = [p.strip().upper() for token in args.symbols for p in token.split(",") if p.strip()]
    if args.held:
        names += cal.earnings_symbols(_calendar.paths(args.workspace)["state"], None, warnings)
    names = list(dict.fromkeys(names))
    if not names:
        raise UsageError("give symbols, for example: earnings-results MNST (or --held). No blanket pull.")
    if len(names) > MAX_SYMBOLS:
        raise UsageError(f"at most {MAX_SYMBOLS} symbols per run")
    return [bardata.check_symbol(n) for n in names]


# ---- blocks ------------------------------------------------------------------------------------


def sec_block(ctx: Context, symbol: str, cik: int, days: int, today: date, force: bool) -> dict:
    loaded = sec_filings.load(ctx, cik, force)
    cutoff = (today - timedelta(days=days)).isoformat()
    hits = [r for r in loaded["rows"] if r["form"] in sec_filings.EIGHT_K and "2.02" in r["items"] and r["filed"] >= cutoff]
    block = {"source": loaded["source"], "asOf": to_ct(loaded["fetched_at"]).isoformat(timespec="seconds"),
             "company": loaded["company"], "cik": cik, "filing": None, "fallback": loaded["fallback"]}
    if not hits:
        foreign = [r for r in loaded["rows"] if r["form"] in sec_filings.FOREIGN_CURRENT and r["filed"] >= cutoff]
        block["note"] = (
            f"no 8-K with item 2.02 since {cutoff}"
            + ("; the company files 6-K (foreign issuer): its results are in a 6-K, see company-news" if foreign else "")
        )
        return block
    hit = max(hits, key=lambda r: r.get("accepted_at") or r["filed"])
    accepted = sec_filings._utc(hit.get("accepted_at"))
    exhibit = None
    index_url = sec_filings.archive_url(cik, hit["accn"])
    page, error = attempt(lambda: ctx.http.get(index_url, expect="text", accept="text/html, */*"))
    if error is None:
        exhibit = sec_filings.exhibit_99_link(page, cik, hit["accn"])
    block["filing"] = {
        "form": hit["form"], "items": hit["items"], "filed": hit["filed"], "accn": hit["accn"], "url": hit["url"],
        "indexUrl": index_url, "exhibit99_1": exhibit,
        "accepted_at": to_ct(accepted).isoformat(timespec="seconds") if accepted else None,
        **({"exhibitNote": f"filing index not read ({error.reason})"} if error is not None else {}),
    }
    return block


def results_block(ctx: Context, exhibit_url: str) -> dict:
    """Revenue and gross margin from the exhibit 99.1 press release (raises on a fetch error)."""
    page = ctx.http.get(exhibit_url, expect="text", accept="text/html, */*")
    parsed = earnings_release.parse(page)
    asof = output.as_of()
    return {"source": earnings_release.SOURCE, "asOf": asof, "url": exhibit_url, "fallback": None,
            "revenue": parsed["revenue"], "grossMargin": parsed["grossMargin"], "notes": parsed["notes"]}


def surprise_block(ctx: Context, symbol: str, filed: str | None, force: bool, today: date, days: int) -> dict:
    """EPS actual vs consensus. `filed` (ISO date of the 2.02 8-K) picks the row; else the newest row in the window."""
    block = {"source": nasdaq_surprise.SOURCE, "fallback": None, "row": None}
    if not force:
        rows, info = nasdaq_surprise.load(ctx, symbol)
        block["asOf"] = to_ct(info.fetched_at).isoformat(timespec="seconds")
    else:
        rows, info = None, None
    if rows is not None:
        reported = [r for r in rows if r["dateReported"]]
        pick = None
        if filed:
            near = [r for r in reported if abs((date.fromisoformat(r["dateReported"]) - date.fromisoformat(filed)).days) <= 1]
            pick = near[0] if near else None
        if pick is None:
            window = [r for r in reported if r["dateReported"] >= (today - timedelta(days=days)).isoformat()]
            pick = window[0] if window else None
        block["row"] = dict(pick, matchesFiling=bool(filed and pick["dateReported"] == filed)) if pick else None
        if pick is None:
            block["note"] = "no reported quarter in the window"
        return block
    # backup: the Nasdaq earnings calendar of the report day (consensus only)
    day = date.fromisoformat(filed) if filed else today
    for back in range(0, 2):
        found, info = None, None
        got, error = attempt(nasdaq.fetch_day, ctx, day - timedelta(days=back))
        if error is not None:
            raise error
        calendar_rows, info, _warn = got
        found = next((r for r in calendar_rows if r["symbol"] == symbol), None)
        if found:
            break
    block.update(source=nasdaq.SOURCE, fallback={"from": nasdaq_surprise.SOURCE, "reason": "forced by --force-fallback"},
                 asOf=to_ct(info.fetched_at).isoformat(timespec="seconds"))
    block["row"] = (
        {"fiscalQtrEnd": found["fiscalQuarter"], "dateReported": found["date"], "epsActual": None,
         "epsConsensus": found["epsEstimate"], "surprisePct": None, "matchesFiling": None}
        if found else None
    )
    block["note"] = "backup has the consensus forecast only (epsActual is null)" if found else "symbol not in the Nasdaq calendar for the report day"
    return block


def etrade_block(symbol: str, report_day: str | None, ctx: Context) -> dict | None:
    if etrade_bridge.token_state() != etrade_bridge.ACTIVE:
        return {"source": "etrade_quotes", "available": False, "reason": "E*TRADE token is not active"}
    reply = etrade_bridge.stock_quotes([symbol], max(5.0, min(20.0, ctx.deadline.remaining() - 2)))
    if reply.status != "ok" or not reply.quotes:
        return {"source": "etrade_quotes", "available": False, "reason": reply.reason or "E*TRADE returned no quote"}
    q = reply.quotes[0]
    d = q.get("All") if isinstance(q.get("All"), dict) else {}
    last, ah = d.get("lastTrade"), str(q.get("ahFlag")).lower() == "true"
    block = {
        "source": "etrade_quotes", "available": True, "asOf": output.as_of(), "lastTrade": last, "previousClose": d.get("previousClose"),
        "ahFlag": ah, "quoteStatus": q.get("quoteStatus"), "delayed": bool(q.get("delayed")),
        "priceTime": to_ct(datetime.fromtimestamp(q["dateTimeUTC"], tz=timezone.utc)).isoformat(timespec="seconds")
        if isinstance(q.get("dateTimeUTC"), (int, float)) else None,
        "regularClose": None, "afterHoursPct": None,
    }
    if ah and isinstance(last, (int, float)):
        bars, error = attempt(bardata.load, ctx, symbol)
        if error is None:
            closes = {r["date"]: r["close"] for r in bars.rows}
            day = report_day if report_day in closes else bars.rows[-1]["date"]
            block["regularClose"] = {"date": day, "close": closes[day]}
            block["afterHoursPct"] = round(100.0 * (last / closes[day] - 1.0), 2)
        else:
            block["note"] = f"regular close not read ({error.reason})"
    elif not ah:
        block["note"] = "ahFlag is false: the quote is not an after-hours price"
    return block


# ---- run ---------------------------------------------------------------------------------------


def run(args, ctx: Context) -> Result:
    warnings: list[str] = []
    missing: list[dict] = []
    symbols = pick_symbols(args, warnings)
    today = output.now_ny().date()
    ticker_map = None
    rows = []
    for index, symbol in enumerate(symbols):
        if ctx.deadline.remaining() < 4:
            missing.extend({"symbol": s, "source": "all", "reason": "not read: the command deadline was near"} for s in symbols[index:])
            break
        row = {"symbol": symbol, "sec": None, "results": None, "surprise": None, "afterHours": None}
        if ticker_map is None:
            from ..sources import sec
            ticker_map, _i = sec.load_ticker_map(ctx)
        cik = ticker_map.get(symbol.replace(".", "-"))
        if cik is None:
            warnings.append(f"{symbol}: not in the SEC ticker file; no SEC block")
        else:
            got, error = attempt(sec_block, ctx, symbol, cik, args.days, today, args.force_fallback)
            if error is not None:
                missing.append({"symbol": symbol, "source": sec_filings.SOURCE, "reason": error.reason})
            else:
                row["sec"] = got
                if got.get("fallback"):
                    warnings.append(f"{symbol}: SEC PRIMARY {sec_filings.SOURCE} not used ({got['fallback']['reason']}); data from {got['source']}")
        filed = (row["sec"] or {}).get("filing", {}) and row["sec"]["filing"]["filed"]
        exhibit = ((row["sec"] or {}).get("filing") or {}).get("exhibit99_1")
        if exhibit:
            got, error = attempt(results_block, ctx, exhibit)
            if error is not None:
                missing.append({"symbol": symbol, "source": earnings_release.SOURCE, "reason": error.reason})
            else:
                row["results"] = got
                if not got["revenue"]:
                    warnings.append(f"{symbol}: no revenue found in {exhibit}")
                if not got["grossMargin"]:
                    warnings.append(f"{symbol}: no gross margin in the release ({'; '.join(got['notes'])})")
        elif row["sec"] and row["sec"].get("filing"):
            warnings.append(f"{symbol}: no exhibit 99.1 link on the 8-K index; revenue and gross margin not read")
        got, error = attempt(surprise_block, ctx, symbol, filed or None, args.force_fallback, today, args.days)
        if error is not None:
            missing.append({"symbol": symbol, "source": nasdaq_surprise.SOURCE, "reason": error.reason})
        else:
            row["surprise"] = got
            if got.get("fallback"):
                warnings.append(f"{symbol}: surprise PRIMARY {nasdaq_surprise.SOURCE} not used ({got['fallback']['reason']}); data from {got['source']}")
        if not args.no_etrade and not args.force_fallback:
            row["afterHours"] = etrade_block(symbol, filed or None, ctx)
            if not row["afterHours"].get("available"):
                warnings.append(f"{symbol}: no E*TRADE after-hours read ({row['afterHours']['reason']})")
        rows.append(row)
    data = {"days": args.days, "timezone": "America/Chicago", "asOf": output.as_of(), "rows": rows}
    return Result(data, warnings, missing)
