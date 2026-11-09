"""`short-interest [--symbols A,B] [--min-si-pct 15] [--limit 50] [--force-fallback]`: short data per symbol (scouting angle `squeeze`).

Sources, free, ranked:
1. FINRA Reg SHO daily short-volume file: `short_volume_ratio` = short volume / total volume of the last session.
2. FINRA bi-monthly equity short interest: shares short, `days_to_cover`, change since the last cycle. No float.
3. Finviz screener: `si_pct_float` (short interest as % of float), float, and its short ratio (used as `days_to_cover`
   only when FINRA has none for the symbol). It is also the list of names when no `--symbols` is given.

With `--symbols`: one row per symbol (all three sources joined). Without: the Finviz screen `sh_short_o<N>` sorted by short
float, high to low, at most `--limit` rows (default 50), then joined to the two FINRA files. `--min-si-pct` keeps rows at or above
the value; its default is 15 without `--symbols` and none with them. A row with no `si_pct_float` is dropped when a minimum is active.
When Finviz fails and no symbols were given, the names come from the FINRA short interest file instead (highest `days_to_cover`
with an average volume of at least 200,000 shares and 1,000,000 shares short); `--min-si-pct` cannot be applied then and a warning says so.
`--force-fallback` skips both FINRA files and reads Finviz only (`short_volume_ratio` is null then).

Row: `symbol, name, short_volume_ratio, short_volume, total_volume, si_pct_float, short_interest_shares, days_to_cover,
days_to_cover_source, si_change_pct, float_shares, price, sector, source, asOf, asOfParts, stale, staleReasons`.
`asOf` is the newest data date used. `stale` is true when the short-volume day is more than 4 days old or the FINRA
settlement date is more than 31 days old (one cycle missed). The mid-cycle gap (a file posts about 7 business days after
its settlement date) is normal and is not stale.
"""

import argparse
import re
from datetime import date, datetime

from .. import output
from ..core import Context, Result
from ..errors import ConfigError, DataError, DeadlineExceeded, SourceError, UsageError
from ..sources import finra, finviz_short
from ..sources._cal import CT
from ..sources._util import attempt, fetch_checked

NAME = "short-interest"
HELP = "Short data: FINRA daily short-volume ratio, FINRA short interest (days to cover), Finviz short float %% (squeeze candidates)."
DEFAULT_TIMEOUT = 180.0
DEFAULT_MIN_SI_PCT = 15.0
DEFAULT_LIMIT = 50
STALE_SHORT_VOLUME_DAYS = 4
STALE_SHORT_INTEREST_DAYS = 31
FALLBACK_MIN_ADV = 200_000
FALLBACK_MIN_SHARES_SHORT = 1_000_000
MAX_SYMBOLS = 200
FINVIZ_MAX_PAGES = 15


def _nonneg(text: str) -> float:
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError("use a number") from None
    if value < 0:
        raise argparse.ArgumentTypeError("use a number of 0 or more")
    return value


def _positive_int(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError("use a whole number") from None
    if value < 1:
        raise argparse.ArgumentTypeError("use a number above 0")
    return value


def add_arguments(parser) -> None:
    parser.add_argument("--symbols", help="comma list; one row per symbol. Without it the Finviz short-float screen gives the names")
    parser.add_argument("--min-si-pct", type=_nonneg, help=f"keep rows with short interest at or above this %% of float (default {DEFAULT_MIN_SI_PCT:g} without --symbols, none with)")
    parser.add_argument("--limit", type=_positive_int, default=DEFAULT_LIMIT, help=f"screen mode: at most N rows (default {DEFAULT_LIMIT})")
    parser.add_argument("--force-fallback", action="store_true", help="skip the FINRA files; read Finviz only")


def _symbols(text: str | None) -> list[str]:
    out: list[str] = []
    for s in (text or "").split(","):
        s = s.strip().upper()
        if s:
            if not re.fullmatch(r"[A-Z][A-Z0-9.\-]{0,9}", s):
                raise UsageError(f"bad symbol {s!r}")
            out.append(s)
    out = list(dict.fromkeys(out))
    if len(out) > MAX_SYMBOLS:
        raise UsageError(f"at most {MAX_SYMBOLS} symbols per run")
    return out


# ---- Finviz ------------------------------------------------------------------------------------


def finviz_screen(ctx: Context, min_si_pct: float | None, limit: int) -> tuple[list[dict], int | None, str]:
    """Page through the short-float screen, sorted high to low. Return (rows, total matches, fetch time)."""
    rows: list[dict] = []
    total, stamp, start = None, None, 1
    flt = finviz_short.screen_filter(min_si_pct)
    for _ in range(FINVIZ_MAX_PAGES):
        params = {"v": "152", "o": "-shortinterestshare", "c": finviz_short.COLUMNS}
        if flt:
            params["f"] = flt
        else:
            params["f"] = "sh_short_o5"  # never list the whole market: short float below 5 % is not a squeeze input
        if start > 1:
            params["r"] = str(start)
        (page, n), info = fetch_checked(ctx, finviz_short.URL, params, source=finviz_short.SOURCE, ttl=finviz_short.TTL, expect="text", parse=finviz_short.parse)
        stamp = output.iso_ny(info.fetched_at)
        total = n if n is not None else total
        rows.extend(page)
        if len(rows) >= limit or not page or len(page) < finviz_short.PAGE_SIZE or (total is not None and len(rows) >= total):
            break
        start += finviz_short.PAGE_SIZE
    return rows[:limit], total, stamp


def finviz_tickers(ctx: Context, symbols: list[str]) -> tuple[list[dict], str]:
    """Finviz rows for named tickers, 20 per page request."""
    rows: list[dict] = []
    stamp = None
    for i in range(0, len(symbols), finviz_short.MAX_TICKERS_PER_PAGE):
        chunk = symbols[i : i + finviz_short.MAX_TICKERS_PER_PAGE]
        params = {"v": "152", "t": ",".join(chunk), "c": finviz_short.COLUMNS}
        (page, _n), info = fetch_checked(ctx, finviz_short.URL, params, source=finviz_short.SOURCE, ttl=finviz_short.TTL, expect="text", parse=finviz_short.parse)
        stamp = output.iso_ny(info.fetched_at)
        rows.extend(page)
    return rows, stamp


# ---- join --------------------------------------------------------------------------------------


def _age(day: str | None, today: date) -> int | None:
    try:
        return (today - date.fromisoformat(day[:10])).days if day else None
    except ValueError:
        return None


def build_row(symbol: str, today: date, vol: dict | None, si: dict | None, fv: dict | None, vol_day: str | None, si_day: str | None, fv_stamp: str | None) -> dict:
    v = finra.lookup(vol, symbol)
    s = finra.lookup(si, symbol)
    f = fv
    sources: list[str] = []
    parts: dict[str, str | None] = {}
    if v:
        sources.append(finra.SOURCE_SHORT_VOLUME)
        parts["short_volume"] = v["date"]
    if s:
        sources.append(finra.SOURCE_SHORT_INTEREST)
        parts["short_interest"] = s["settlement_date"] or si_day
    if f:
        sources.append(finviz_short.SOURCE)
        parts["finviz"] = fv_stamp
    dtc, dtc_source = (s or {}).get("days_to_cover"), finra.SOURCE_SHORT_INTEREST
    if dtc is None and f and f.get("short_ratio") is not None:
        dtc, dtc_source = f["short_ratio"], finviz_short.SOURCE
    if dtc is None:
        dtc_source = None
    reasons: list[str] = []
    vol_age = _age(parts.get("short_volume"), today)
    if vol_age is not None and vol_age > STALE_SHORT_VOLUME_DAYS:
        reasons.append(f"short volume is dated {parts['short_volume']} ({vol_age} days old)")
    si_age = _age(parts.get("short_interest"), today)
    if si_age is not None and si_age > STALE_SHORT_INTEREST_DAYS:
        reasons.append(f"short interest settled {parts['short_interest']} ({si_age} days ago)")
    dates = [d[:10] for d in parts.values() if d]
    return {
        "symbol": symbol,
        "name": (f or {}).get("company") or (s or {}).get("name"),
        "short_volume_ratio": (v or {}).get("short_volume_ratio"),
        "short_volume": (v or {}).get("short_volume"),
        "total_volume": (v or {}).get("total_volume"),
        "si_pct_float": (f or {}).get("si_pct_float"),
        "short_interest_shares": (s or {}).get("short_interest_shares"),
        "days_to_cover": dtc,
        "days_to_cover_source": dtc_source,
        "si_change_pct": (s or {}).get("change_pct"),
        "float_shares": (f or {}).get("float_shares"),
        "price": (f or {}).get("price"),
        "sector": (f or {}).get("sector"),
        "industry": (f or {}).get("industry"),
        "source": "+".join(sources) if sources else None,
        "asOf": max(dates) if dates else None,
        "asOfParts": parts,
        "stale": bool(reasons),
        "staleReasons": reasons,
    }


def fallback_names(si: dict[str, dict], limit: int) -> list[str]:
    """Names from the FINRA file when Finviz is down: highest days to cover, with some volume and a real short position."""
    ranked = [
        (row["days_to_cover"], sym) for sym, row in si.items()
        if row.get("days_to_cover") is not None and (row.get("avg_daily_volume") or 0) >= FALLBACK_MIN_ADV
        and row["short_interest_shares"] >= FALLBACK_MIN_SHARES_SHORT
    ]
    ranked.sort(reverse=True)
    return [sym for _dtc, sym in ranked[:limit]]


def run(args, ctx: Context) -> Result:
    symbols = _symbols(args.symbols)
    forced = bool(args.force_fallback)
    today = ctx.now().astimezone(CT).date()
    min_si = args.min_si_pct if args.min_si_pct is not None else (DEFAULT_MIN_SI_PCT if not symbols else None)
    warnings: list[str] = []
    missing: list[dict] = []
    errors: list[DataError] = []
    as_of: dict[str, str | None] = {}
    fallback = None

    vol = si = None
    vol_day = si_day = None
    if not forced:
        got, error = attempt(finra.latest_regsho, ctx, today)
        if error is None:
            vol, day, info = got
            vol_day, as_of[finra.SOURCE_SHORT_VOLUME] = day.isoformat(), output.iso_ny(info.fetched_at)
        else:
            errors.append(error)
            missing.append({"source": finra.SOURCE_SHORT_VOLUME, "reason": error.reason})
        got, error = attempt(finra.latest_short_interest, ctx, today)
        if error is None:
            si, day, info = got
            si_day, as_of[finra.SOURCE_SHORT_INTEREST] = day.isoformat(), output.iso_ny(info.fetched_at)
        else:
            errors.append(error)
            missing.append({"source": finra.SOURCE_SHORT_INTEREST, "reason": error.reason})
    else:
        warnings.append(f"FORCED FALLBACK: {finra.SOURCE_SHORT_VOLUME} and {finra.SOURCE_SHORT_INTEREST} skipped; data comes from backup source {finviz_short.SOURCE} (short_volume_ratio is null)")

    fv_rows: list[dict] = []
    fv_stamp = None
    total = None
    finviz_failed = False
    try:
        if symbols:
            fv_rows, fv_stamp = finviz_tickers(ctx, symbols)
        else:
            fv_rows, total, fv_stamp = finviz_screen(ctx, min_si, args.limit)
        as_of[finviz_short.SOURCE] = fv_stamp
    except (ConfigError, UsageError, DeadlineExceeded):
        raise
    except DataError as error:
        finviz_failed = True
        errors.append(error)
        missing.append({"source": finviz_short.SOURCE, "reason": error.reason})

    if vol is None and si is None and finviz_failed:
        raise errors[0]
    if finviz_failed and not forced:
        warnings.append(f"{finviz_short.SOURCE} failed ({errors[-1].reason}): si_pct_float is null for every row")
    if (vol is None or si is None) and not forced and not finviz_failed:
        warnings.append("PRIMARY FAILED (FINRA file missing); " + "; ".join(m["reason"] for m in missing if m["source"].startswith("finra")) + f"; data comes from backup source {finviz_short.SOURCE} for the fields it has")
    if forced and finviz_failed:
        raise errors[-1]

    by_fv = {finra.key(r["symbol"]): r for r in fv_rows}
    if symbols:
        names = symbols
    elif fv_rows:
        names = [r["symbol"] for r in fv_rows]
    elif si:
        names = fallback_names(si, args.limit)
        fallback = {"from": finviz_short.SOURCE, "to": finra.SOURCE_SHORT_INTEREST, "reason": errors[-1].reason if errors else None}
        warnings.append(f"PRIMARY FAILED (Finviz screen); names come from backup source {finra.SOURCE_SHORT_INTEREST} ranked by days_to_cover (average volume >= {FALLBACK_MIN_ADV:,}, shares short >= {FALLBACK_MIN_SHARES_SHORT:,}); --min-si-pct cannot be applied")
        min_si = None
    else:
        names = []

    rows = [build_row(s, today, vol, si, by_fv.get(finra.key(s)), vol_day, si_day, fv_stamp) for s in names]
    before = len(rows)
    dropped_no_si = 0
    if min_si is not None:
        kept = []
        for r in rows:
            if r["si_pct_float"] is None:
                dropped_no_si += 1
            elif r["si_pct_float"] >= min_si:
                kept.append(r)
        rows = kept
    for r in rows:
        if r["source"] is None:
            r["source"] = "none"
    if symbols:
        silent = [r["symbol"] for r in rows if r["source"] == "none"]
        if silent:
            warnings.append(f"no short data found for: {', '.join(silent)}")
    stale_n = sum(1 for r in rows if r["stale"])
    if stale_n:
        warnings.append(f"{stale_n} row(s) are stale; see staleReasons")
    data = {
        "filters": {"symbols": symbols or None, "minSiPct": min_si, "limit": args.limit if not symbols else None},
        "sources": [s for s in (finra.SOURCE_SHORT_VOLUME if vol else None, finra.SOURCE_SHORT_INTEREST if si else None, finviz_short.SOURCE if fv_rows or (symbols and not finviz_failed) else None) if s],
        "fallback": fallback,
        "counts": {"candidates": before, "rows": len(rows), "droppedNoSiPct": dropped_no_si, "finvizTotal": total, "stale": stale_n},
        "asOf": {**as_of, "short_volume_date": vol_day, "short_interest_settlement": si_day},
        "rows": rows,
    }
    return Result(data, warnings=warnings, missing=missing)
