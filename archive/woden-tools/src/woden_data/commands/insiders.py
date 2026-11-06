"""`insiders --days 7`: raw insider transactions (SEC Form 4), every transaction code, no hidden filters.

Primary source: SEC daily index + current Atom feed + the Form 4 XML of each filing.
Backups, used only when the primary fails and always named in the output: OpenInsider, then Finviz.
`--force-fallback` skips the SEC read and goes straight to those backups (OpenInsider, then Finviz).
Filters are optional flags: --code, --min-value, --symbol. Without a flag, no row is dropped.
Scope: filings whose issuer has no ticker in the SEC ticker file are not parsed unless
--include-unlisted is given. The count of skipped filings is in `coverage`.
"""

import argparse
import re
import sqlite3
from datetime import date, datetime, timedelta

from .. import output
from ..core import Context, Result
from ..errors import (
    ConfigError,
    DataError,
    DeadlineExceeded,
    NetworkError,
    NotFound,
    RateLimited,
    SourceError,
    UsageError,
)
from ..sources import finviz_insiders, form4, openinsider, sec
from ..sources._util import fetch_checked

NAME = "insiders"
HELP = (
    "Insider transactions from SEC Form 4 filings (all transaction codes). "
    "Backups: OpenInsider, Finviz. Optional filters: --code, --min-value, --symbol."
)
DEFAULT_TIMEOUT = 1800.0
MAX_DAYS = 30
ERROR_SAMPLE = 10

_DDL = """
CREATE TABLE IF NOT EXISTS insider_filings(
  accession TEXT NOT NULL, line INTEGER NOT NULL, symbol TEXT, issuer TEXT, issuer_cik TEXT, insider TEXT,
  title TEXT, txn_date TEXT, code TEXT, shares REAL, price REAL, value REAL, owned_after REAL, filed_at TEXT,
  url TEXT, source TEXT NOT NULL, as_of TEXT NOT NULL, fetched_at TEXT NOT NULL, PRIMARY KEY(accession, line));
"""


def _days(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError("use a whole number") from None
    if not 1 <= value <= MAX_DAYS:
        raise argparse.ArgumentTypeError(f"use a number from 1 to {MAX_DAYS}")
    return value


def _money(text: str) -> float:
    try:
        value = float(text.replace(",", "").replace("$", ""))
    except ValueError:
        raise argparse.ArgumentTypeError("use a number") from None
    if value < 0:
        raise argparse.ArgumentTypeError("use a number of 0 or more")
    return value


def _split(values: list[str] | None) -> list[str]:
    out = []
    for v in values or []:
        out.extend(p.strip() for p in v.split(",") if p.strip())
    return out


def add_arguments(parser) -> None:
    parser.add_argument("--days", type=_days, default=7, help=f"filing window in calendar days, 1-{MAX_DAYS} (default 7)")
    parser.add_argument("--code", action="append", help="keep only these SEC transaction codes, e.g. P or P,S (repeat or comma list)")
    parser.add_argument("--min-value", type=_money, help="keep only rows with a value of at least this many dollars (rows without a value are dropped)")
    parser.add_argument("--symbol", action="append", help="keep only these issuer symbols (repeat or comma list); also narrows the SEC fetch")
    parser.add_argument("--include-unlisted", action="store_true", help="also parse filings whose issuer has no ticker in the SEC ticker file")
    parser.add_argument("--force-fallback", action="store_true", help="skip SEC Form 4; use the backups (OpenInsider, then Finviz)")
    parser.add_argument("--store-db", metavar="PATH", help="also write the SEC rows (unfiltered) to table insider_filings in this SQLite file")


# ---- primary: SEC ------------------------------------------------------------------------------


def _weekdays(today: date, days: int) -> list[date]:
    return [d for d in (today - timedelta(days=i) for i in range(days)) if d.weekday() < 5]


def collect_sec(ctx: Context, today: date, days: int, symbols: list[str], include_unlisted: bool, warnings: list[str]) -> dict:
    """Return rows plus coverage. Raise DataError when no accession list could be loaded at all."""
    ticker_map, _ = sec.load_ticker_map(ctx)
    listed = set(ticker_map.values())
    wanted_ciks: set[int] = set()
    for sym in symbols:
        cik = ticker_map.get(sym.replace(".", "-"))
        if cik is None:
            warnings.append(f"symbol {sym} is not in the SEC ticker file")
        else:
            wanted_ciks.add(cik)

    accessions: dict[str, dict] = {}
    index_ok, index_missing, errors = [], [], []
    for day in _weekdays(today, days):
        try:
            items, _ = form4.fetch_index(ctx, day)
        except (NotFound, SourceError) as error:
            index_missing.append({"day": day.isoformat(), "reason": error.reason})
            errors.append(error)
            continue
        index_ok.append(day.isoformat())
        for it in items:
            slot = accessions.setdefault(it["accession"], {"ciks": set(), "path": it["path"]})
            slot["ciks"].add(it["cik"])

    recent = [m for m in index_missing if m["day"] >= (today - timedelta(days=2)).isoformat()]
    feed_used = False
    if recent:
        stop_before = date.fromisoformat(min(m["day"] for m in recent))
        try:
            feed_items, _ = form4.fetch_feed(ctx, stop_before)
            feed_used = True
            for it in feed_items:
                slot = accessions.setdefault(it["accession"], {"ciks": set(), "path": None})
                slot["ciks"].add(it["cik"])
            index_missing = [m for m in index_missing if m not in recent]
        except DataError as error:
            if isinstance(error, (DeadlineExceeded, ConfigError, UsageError)):
                raise
            errors.append(error)
            warnings.append(f"sec current feed failed: {error.reason}")
    if not index_ok and not feed_used:
        raise errors[0] if errors else SourceError("SEC returned no Form 4 list")

    todo, skipped = [], 0
    for acc, slot in accessions.items():
        if wanted_ciks and not (slot["ciks"] & wanted_ciks):
            skipped += 1
            continue
        if not wanted_ciks and not include_unlisted and not (slot["ciks"] & listed):
            skipped += 1
            continue
        todo.append((acc, min(slot["ciks"]) if not (slot["ciks"] & listed) else min(slot["ciks"] & listed), slot["path"]))

    rows, parsed, cached, failures, stopped = [], 0, 0, [], None
    for acc, cik, path in todo:
        try:
            got, from_cache = form4.load_filing(ctx, acc, cik, path)
        except (DeadlineExceeded, RateLimited, NetworkError) as error:
            stopped = error
            break
        except (NotFound, SourceError) as error:
            failures.append({"accession": acc, "reason": error.reason})
            continue
        parsed += 1
        cached += 1 if from_cache else 0
        rows.extend(got)
    return {
        "rows": rows,
        "stopped": stopped,
        "coverage": {
            "indexDays": index_ok,
            "indexDaysMissing": index_missing,
            "currentFeedUsed": feed_used,
            "filingsListed": len(accessions),
            "filingsSkippedNotInScope": skipped,
            "filingsToParse": len(todo),
            "filingsParsed": parsed,
            "filingsFromCache": cached,
            "filingsFailed": len(failures),
            "filingsFailedSample": failures[:ERROR_SAMPLE],
            "filingsNotParsed": len(todo) - parsed - len(failures),
        },
    }


# ---- backups ----------------------------------------------------------------------------------


def collect_openinsider(ctx: Context, days: int) -> tuple[list[dict], str]:
    rows, info = fetch_checked(
        ctx, openinsider.URL, openinsider.params(days), source=openinsider.SOURCE, ttl=openinsider.TTL,
        expect="text", parse=openinsider.parse,
    )
    return rows, output.iso_ny(info.fetched_at)


def collect_finviz(ctx: Context) -> tuple[list[dict], str]:
    rows, stamp = [], None
    for tc in finviz_insiders.VIEWS:
        got, info = fetch_checked(
            ctx, finviz_insiders.URL, {"tc": tc}, source=finviz_insiders.SOURCE, ttl=finviz_insiders.TTL,
            expect="text", parse=finviz_insiders.parse,
        )
        rows.extend(got)
        stamp = output.iso_ny(info.fetched_at)
    return rows, stamp


# ---- filters, store ---------------------------------------------------------------------------


def apply_filters(rows: list[dict], codes: list[str], min_value: float | None, symbols: list[str]) -> list[dict]:
    wanted_codes = {c.upper() for c in codes}
    wanted_symbols = {s.upper() for s in symbols}
    out = []
    for r in rows:
        if wanted_codes and (r.get("code") or "").upper() not in wanted_codes:
            continue
        if wanted_symbols and (r.get("symbol") or "").upper() not in wanted_symbols:
            continue
        if min_value is not None and (r.get("value") is None or abs(r["value"]) < min_value):
            continue
        out.append(r)
    return out


def sort_rows(rows: list[dict]) -> list[dict]:
    return sorted(rows, key=lambda r: (r.get("filedAt") or "", r.get("accession") or "", r.get("line") or 0), reverse=True)


def store_rows(path: str, rows: list[dict], fetched_at: str) -> dict:
    """INSERT OR REPLACE the SEC rows into insider_filings. Return counts."""
    try:
        con = sqlite3.connect(path, timeout=10)
    except sqlite3.Error:
        raise SourceError("cannot open the --store-db file") from None
    try:
        con.executescript(_DDL)
        data = [
            (
                r["accession"], r["line"], r["symbol"], r["issuer"], r["issuerCik"], r["insider"],
                r["title"] or ", ".join(r.get("roles") or []) or None, r["txnDate"], r["code"], r["shares"],
                r["price"], r["value"], r["ownedAfter"], r["filedAt"], r["url"], r["source"],
                r["asOf"] or fetched_at, fetched_at,
            )
            for r in rows
            if r.get("accession") is not None and r.get("line") is not None
        ]
        con.executemany(
            "INSERT OR REPLACE INTO insider_filings(accession,line,symbol,issuer,issuer_cik,insider,title,txn_date,"
            "code,shares,price,value,owned_after,filed_at,url,source,as_of,fetched_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            data,
        )
        con.commit()
        return {"db": path.replace("\\", "/").rsplit("/", 1)[-1], "table": "insider_filings", "rowsWritten": len(data)}
    except sqlite3.Error:
        raise SourceError("writing --store-db failed") from None
    finally:
        con.close()


# ---- run --------------------------------------------------------------------------------------


def run(args, ctx: Context) -> Result:
    codes, symbols = [c.upper() for c in _split(args.code)], [s.upper() for s in _split(args.symbol)]
    for c in codes:
        if not re.fullmatch(r"[A-Za-z]", c):
            raise UsageError("a --code is one letter, for example P")
    for s in symbols:
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9.\-]{0,9}", s):
            raise UsageError(f"bad symbol {s!r}")
    today = output.now_ny().date()
    start = today - timedelta(days=args.days - 1)
    warnings: list[str] = []
    missing: list = []
    fallback = None
    coverage = None
    source = form4.SOURCE
    as_of_by_source: dict[str, str | None] = {}
    store = None
    forced = bool(getattr(args, "force_fallback", False))

    try:
        if forced:
            raise SourceError("forced by --force-fallback")
        got = collect_sec(ctx, today, args.days, symbols, args.include_unlisted, warnings)
        rows = got["rows"]
        coverage = got["coverage"]
        stamp = max((r["filedAt"] for r in rows if r.get("filedAt")), default=None)
        as_of_by_source[form4.SOURCE] = stamp
        if got["stopped"] is not None:
            missing.append(
                {
                    "source": form4.SOURCE,
                    "reason": f"{got['stopped'].reason}; {coverage['filingsNotParsed']} filing(s) not parsed. "
                    "Run again: parsed filings are cached",
                }
            )
        if coverage["filingsFailed"]:
            missing.append(
                {
                    "source": form4.SOURCE,
                    "reason": f"{coverage['filingsFailed']} filing(s) could not be read; see coverage.filingsFailedSample",
                }
            )
        if args.store_db and rows:
            store = store_rows(args.store_db, rows, output.as_of())
    except (ConfigError, UsageError, DeadlineExceeded):
        raise
    except DataError as primary:
        fallback = {"from": form4.SOURCE, "reason": primary.reason, "tried": []}
        rows = None
        for name, call in (
            (openinsider.SOURCE, lambda: collect_openinsider(ctx, args.days)),
            (finviz_insiders.SOURCE, lambda: collect_finviz(ctx)),
        ):
            try:
                rows, stamp = call()
            except (ConfigError, UsageError, DeadlineExceeded):
                raise
            except DataError as error:
                fallback["tried"].append({"source": name, "ok": False, "reason": error.reason})
                continue
            fallback["tried"].append({"source": name, "ok": True})
            source = name
            as_of_by_source[name] = stamp
            break
        if rows is None:
            if forced:
                raise SourceError("--force-fallback: both backups failed: " + "; ".join(f"{t['source']}: {t['reason']}" for t in fallback["tried"]))
            raise primary
        cutoff = start.isoformat()
        rows = [r for r in rows if not r.get("filedAt") or r["filedAt"][:10] >= cutoff]
        why = f"PRIMARY {form4.SOURCE} skipped (--force-fallback)" if forced else f"PRIMARY FAILED ({primary.reason})"
        warnings.append(
            f"{why}; data comes from backup source {source}. "
            + ("It lists purchases and sales only (codes P and S), not grants or exercises." if source == openinsider.SOURCE
               else "It lists buys and sales only (P and S) with no SEC transaction code, no accession line numbers.")
        )
        if source == openinsider.SOURCE and len(rows) >= openinsider.COUNT:
            warnings.append(f"OpenInsider returned its maximum of {openinsider.COUNT} rows; older rows may be cut")
        if args.store_db:
            warnings.append("--store-db skipped: backup rows are not stored")

    total = len(rows)
    kept = sort_rows(apply_filters(rows, codes, args.min_value, symbols))
    by_code: dict[str, int] = {}
    for r in kept:
        by_code[r.get("code") or "?"] = by_code.get(r.get("code") or "?", 0) + 1
    data = {
        "window": {"days": args.days, "from": start.isoformat(), "to": today.isoformat()},
        "source": source,
        "fallback": fallback,
        "filters": {"code": [c.upper() for c in codes] or None, "minValue": args.min_value, "symbol": [s.upper() for s in symbols] or None},
        "counts": {"rowsBeforeFilters": total, "rows": len(kept), "byCode": dict(sorted(by_code.items()))},
        "asOf": as_of_by_source,
        "coverage": coverage,
        "stored": store,
        "rows": kept,
    }
    return Result(data, warnings=warnings, missing=missing)
