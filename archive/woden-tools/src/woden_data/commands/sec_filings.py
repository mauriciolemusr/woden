"""`sec-filings`: recent SEC filings of held and watch names, filtered to the forms the bot acts on.

Symbols: `--symbols A,B`, else held names (`state/portfolio_state.json`) plus watch names (`state/portfolio_plan.json`)
plus IPO-watch companies that have a CIK (`state/ipo_watch.json`). Cash-like symbols are skipped.
Source: `data.sec.gov/submissions` per CIK (primary), EDGAR company atom feed (named backup, `--force-fallback`).
Kept: 8-K with item 1.01, 2.02, 5.02, 7.01 or 8.01 (other 8-Ks are counted, not listed); 6-K of foreign issuers;
Form 4 with a transaction code in `--form4-codes` (default P,S); 13D/13G; S-1, F-1, S-3 and 424B prospectus forms; 10-Q, 10-K, 20-F, 40-F.
`--store-db PATH` writes the kept rows to table `filings` (key accn, created if missing); `new` tells which rows were not stored before.
SEC pace: 5 requests a second at most (host policy in `http.py`).
"""

import argparse
from datetime import timedelta
from pathlib import Path

from .. import output
from ..core import Context, Result
from ..errors import ConfigError, DataError, DeadlineExceeded, UsageError
from ..sources import form4, sec, sec_filings
from ..sources._cal import ET, to_ct
from ..sources._util import attempt
from . import _calendar
from . import calendar as cal

NAME = "sec-filings"
HELP = "Recent SEC filings (8-K items, Form 4 P/S, 13D/G, S-1 family, 10-Q/K) for held + watch names; --store-db writes table filings."
DEFAULT_TIMEOUT = 240.0
MAX_SYMBOLS = 80
MAX_FORM4_PER_SYMBOL = 15
DEADLINE_MARGIN = 3.0


def _days(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError("use a whole number") from None
    if not 1 <= value <= 90:
        raise argparse.ArgumentTypeError("use a number from 1 to 90")
    return value


def add_arguments(parser) -> None:
    parser.add_argument("--symbols", metavar="A,B,...", help="symbols to read (default: held + watch names from the workspace)")
    parser.add_argument("--cik", action="append", default=[], metavar="N", help="extra CIK for a company with no ticker yet (repeatable)")
    parser.add_argument("--workspace", metavar="DIR", default=None, help="the Woden workspace folder (default: the live one)")
    parser.add_argument("--days", type=_days, default=7, help="filings from the last N days (default 7)")
    parser.add_argument("--form4-codes", default="P,S", metavar="P,S", help="Form 4 transaction codes to keep (default P,S)")
    parser.add_argument("--store-db", metavar="PATH", help="SQLite file; kept rows go to table filings (created if missing)")
    parser.add_argument("--force-fallback", action="store_true", help="use the EDGAR atom feed instead of data.sec.gov submissions")


def pick_symbols(args, warnings: list[str]) -> tuple[list[str], list[int]]:
    paths = _calendar.paths(args.workspace)
    if args.symbols:
        names = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
        ciks: list[int] = []
    else:
        names = cal.earnings_symbols(paths["state"], None, warnings)
        ciks = []
        try:
            watch, _created = _calendar.load_watch(paths["state"], create=False)
        except (UsageError, OSError):
            watch = []
        for entry in watch:
            if entry.get("cik"):
                ciks.append(int(entry["cik"]))
    for text in args.cik:
        try:
            ciks.append(int(text))
        except ValueError:
            raise UsageError("--cik must be a number") from None
    if not names and not ciks:
        raise UsageError("no symbols: give --symbols or point --workspace at a folder with state/portfolio_state.json")
    return list(dict.fromkeys(names)), list(dict.fromkeys(ciks))


def form4_detail(ctx: Context, symbol: str | None, cik: int, row: dict, codes: set[str]):
    """(kept?, detail) for one Form 4. Kept when the company is the issuer and a non-derivative line has a wanted code."""
    lines, _cached = form4.load_filing(ctx, row["accn"], cik, None)
    lines = [ln for ln in lines if ln.get("table") == "nonDerivative"]
    if lines and symbol and lines[0].get("symbol") and lines[0]["symbol"] != symbol:
        return False, None
    hit = [ln for ln in lines if ln.get("code") in codes]
    if not hit:
        return False, None
    shares = sum(ln["shares"] for ln in hit if ln.get("shares"))
    value = sum(ln["value"] for ln in hit if ln.get("value"))
    return True, {
        "codes": ",".join(sorted({ln["code"] for ln in hit})),
        "insider": hit[0].get("insider"), "title": hit[0].get("title"),
        "shares": shares or None, "value": round(value, 2) if value else None,
    }


def read_company(ctx: Context, symbol: str | None, cik: int, args, cutoff, codes: set[str], warnings: list[str]):
    loaded = sec_filings.load(ctx, cik, args.force_fallback)
    out = []
    skipped_8k = form4_checked = form4_skipped = 0
    for raw in loaded["rows"]:
        if raw["filed"] < cutoff.isoformat():
            continue
        if not sec_filings.wanted_by_form(raw):
            if sec_filings.category(raw["form"]) == "8-K":
                skipped_8k += 1
            continue
        row = dict(raw, symbol=symbol, cik=cik, company=loaded["company"], source=loaded["source"])
        if sec_filings.category(raw["form"]) == "form4":
            if form4_checked >= MAX_FORM4_PER_SYMBOL:
                form4_skipped += 1
                continue
            form4_checked += 1
            got, error = attempt(form4_detail, ctx, symbol, cik, raw, codes)
            if error is not None:
                warnings.append(f"{symbol or cik}: Form 4 {raw['accn']} not read ({error.reason})")
                continue
            kept, detail = got
            if not kept:
                continue
            row.update(detail)
        out.append(row)
    if form4_skipped:
        warnings.append(f"{symbol or cik}: {form4_skipped} Form 4 filing(s) not read (limit {MAX_FORM4_PER_SYMBOL} per company)")
    return out, loaded, skipped_8k


def run(args, ctx: Context) -> Result:
    warnings: list[str] = []
    missing: list[dict] = []
    codes = {c.strip().upper() for c in args.form4_codes.split(",") if c.strip()}
    if not codes:
        raise UsageError("--form4-codes needs at least one code")
    names, extra_ciks = pick_symbols(args, warnings)
    if len(names) > MAX_SYMBOLS:
        raise UsageError(f"at most {MAX_SYMBOLS} symbols per run")
    today = output.now_ny().date()
    cutoff = today - timedelta(days=args.days)
    ticker_map, _info = sec.load_ticker_map(ctx)

    targets: list[tuple[str | None, int]] = []
    for symbol in names:
        cik = ticker_map.get(symbol.replace(".", "-"))
        if cik is None:
            warnings.append(f"{symbol}: not in the SEC ticker file (no ticker yet, fund or foreign line); give --cik for a company with a CIK")
        else:
            targets.append((symbol, cik))
    known_ciks = {c for _s, c in targets}
    targets.extend((None, c) for c in extra_ciks if c not in known_ciks)

    rows: list[dict] = []
    coverage: list[dict] = []
    fallbacks = []
    for index, (symbol, cik) in enumerate(targets):
        label = symbol or f"CIK{cik}"
        if ctx.deadline.remaining() < DEADLINE_MARGIN:
            for later in targets[index:]:
                missing.append({"symbol": later[0] or f"CIK{later[1]}", "source": sec_filings.SOURCE, "reason": "not read: the command deadline was near"})
            break
        got, error = attempt(read_company, ctx, symbol, cik, args, cutoff, codes, warnings)
        if isinstance(error, DeadlineExceeded):
            missing.append({"symbol": label, "source": sec_filings.SOURCE, "reason": f"{error.reason}; this and later companies not read"})
            break
        if error is not None:
            missing.append({"symbol": label, "source": sec_filings.SOURCE, "reason": error.reason})
            continue
        company_rows, loaded, skipped_8k = got
        if symbol is None and not loaded["company"]:
            label = f"CIK{cik}"
        if loaded["fallback"]:
            fallbacks.append({"symbol": label, **loaded["fallback"]})
        rows.extend(r if r.get("symbol") else dict(r, symbol=None) for r in company_rows)
        coverage.append({"symbol": label, "cik": cik, "company": loaded["company"], "source": loaded["source"],
                         "asOf": to_ct(loaded["fetched_at"]).isoformat(timespec="seconds"), "kept": len(company_rows),
                         "other8kNotListed": skipped_8k})
    if fallbacks:
        warnings.append(f"PRIMARY {sec_filings.SOURCE} not used for {len(fallbacks)} company(ies); filings come from {sec_filings.SOURCE_ATOM} (see data.fallbacks)")

    stored = None
    new_accn: set[str] | None = None
    if args.store_db:
        stored = sec_filings.store(args.store_db, rows, ctx.now())
        new_accn = set(stored["newAccn"])
        stored = {k: v for k, v in stored.items() if k != "newAccn"}

    out_rows = []
    for r in sorted(rows, key=lambda x: x.get("accepted_at") or x["filed"], reverse=True):
        accepted = sec_filings._utc(r.get("accepted_at"))
        out = {
            "symbol": r.get("symbol"), "cik": r["cik"], "company": r["company"], "form": r["form"],
            "items": r["items"], "description": sec_filings.describe(r), "filed": r["filed"],
            "accepted_at": to_ct(accepted).isoformat(timespec="seconds") if accepted else None,
            "accn": r["accn"], "url": r["url"], "source": r["source"],
            "new": (r["accn"] in new_accn) if new_accn is not None else None,
        }
        for key in ("codes", "insider", "title", "shares", "value"):
            if key in r:
                out[key] = r[key]
        out_rows.append(out)
    by_form: dict[str, int] = {}
    for r in out_rows:
        by_form[r["form"]] = by_form.get(r["form"], 0) + 1
    data = {
        "days": args.days, "since": cutoff.isoformat(), "timezone": "America/Chicago",
        "filters": {"8-K items": list(sec_filings.WATCH_8K_ITEMS), "form4Codes": sorted(codes)},
        "symbols": [s or f"CIK{c}" for s, c in targets],
        "counts": {"rows": len(out_rows), "byForm": by_form, "companies": len(coverage)},
        "coverage": coverage, "fallbacks": fallbacks, "stored": stored, "rows": out_rows,
    }
    if not out_rows and not missing:
        warnings.append(f"no matching filings in the last {args.days} days for {len(targets)} company(ies)")
    return Result(data, warnings, missing)
