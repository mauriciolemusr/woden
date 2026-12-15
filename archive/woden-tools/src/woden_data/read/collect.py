"""Gather the inputs of the market read from the existing commands (until `market-now` of L2 is merged).

One seam: `gather(ctx)` returns the blocks. When L2 merges, replace the body of each `_block_*` with a read of the
`market-now` block of the same name. A block that fails becomes the word MISSING and one `missing` item. It never becomes 0.
"""

from argparse import Namespace
from datetime import date, datetime, timedelta

from .. import bardata, output, quotecheck
from ..core import Context
from ..errors import ConfigError, DataError, DeadlineExceeded, UsageError
from ..sources import finviz_breadth
from ..sources._cal import CT
from . import calc

MISSING = "MISSING"
NEWS_LIMIT = 5


def _try(missing: list, label: str, call, *args):
    """Run one block. Return its value or None; a data error is recorded in `missing`."""
    try:
        return call(*args)
    except (ConfigError, UsageError, DeadlineExceeded):
        raise
    except DataError as error:
        missing.append({"item": label, "reason": error.reason})
        return None


def _quotes(ctx: Context, symbols: list[str], warnings: list, missing: list) -> dict:
    from ..commands import quote

    got = quote.run(Namespace(symbols=symbols, symbols_file=None, force_fallback=False), ctx)
    warnings.extend(f"quote: {w}" for w in got.warnings)
    missing.extend({"item": f"quote {m['symbol']}", "reason": m["reason"], "source": m.get("source")} for m in got.missing)
    rows = {r["symbol"]: r for r in got.data["rows"]}
    views = {}
    for sym, row in rows.items():
        day = session_day(row)
        views[sym] = {"price": row.get("price"), "prev": row.get("previousClose"), "pct": row.get("changePct"),
                      "day": day.isoformat() if day else None, "basis": "regular"}
    for sym, why in quotecheck.screen(views).items():  # a bad quote is MISSING with the reason
        del rows[sym]
        missing.append({"item": f"quote {sym}", "reason": why})
        warnings.append(f"quote of {sym} not used: {why}")
    return rows


def _bars(ctx: Context, symbol: str, warnings: list) -> list[dict]:
    loaded = bardata.load(ctx, symbol)
    warnings.extend(f"{symbol}: {w}" for w in loaded.warnings)
    return loaded.rows


def quote_block(row: dict | None) -> dict | str:
    if row is None:
        return MISSING
    keep = ("symbol", "price", "previousClose", "changePct", "volume", "avgVolume3m", "relativeVolume3m", "marketState", "priceTime", "delayMinutes", "source", "asOf")
    out = {k: row.get(k) for k in keep}
    out["pctToday"] = calc.pct_change(row.get("price"), row.get("previousClose"))
    return out


def session_day(row: dict) -> date | None:
    stamp = row.get("priceTime")
    if not stamp:
        return None
    return datetime.fromisoformat(stamp).astimezone(output.NY).date()


def prior_session(spy_rows: list[dict], session: date) -> dict | None:
    """The last bar strictly before the session of the quote."""
    earlier = [r for r in spy_rows if r["date"] < session.isoformat()]
    return earlier[-1] if earlier else None


def gather(ctx: Context) -> dict:
    """Return {"blocks": {...}, "spy_rows": [...], "warnings": [...], "missing": [...]}. Blocks hold plain data."""
    warnings: list[str] = []
    missing: list[dict] = []
    symbols = list(calc.INDEXES) + list(calc.SECTORS) + list(calc.DRIVERS)
    quotes = _try(missing, "quotes", _quotes, ctx, symbols, warnings, missing) or {}

    bars: dict[str, list[dict]] = {}
    for sym in ("SPY", "RSP", *calc.SECTORS):
        rows = _try(missing, f"bars {sym}", _bars, ctx, sym, warnings)
        if rows:
            bars[sym] = rows
    closes = {s: [r["close"] for r in rows if r.get("close") is not None] for s, rows in bars.items()}

    breadth = _try(missing, "breadth (Finviz)", lambda: finviz_breadth.read(ctx))
    breadth_data = None
    if breadth:
        breadth_data = dict(breadth[0], source=finviz_breadth.SOURCE, asOf=output.iso_ct(breadth[1].fetched_at), cacheHit=breadth[1].hit)

    risk = _risk(ctx, warnings, missing)
    news = _news(ctx, warnings, missing)
    cal = _calendar(ctx, warnings, missing)

    return {
        "quotes": quotes, "bars": bars, "closes": closes, "breadth": breadth_data, "risk": risk, "news": news, "calendar": cal,
        "warnings": warnings, "missing": missing,
    }


def _risk(ctx: Context, warnings: list, missing: list):
    from ..commands import macro

    got = _try(missing, "risk (macro)", macro.run, Namespace(force_fallback=False), ctx)
    if got is None:
        return None
    warnings.extend(f"macro: {w}" for w in got.warnings)
    missing.extend({"item": f"risk {m.get('item')}", "reason": m.get("reason"), "source": m.get("source")} for m in got.missing)
    return got.data


def _news(ctx: Context, warnings: list, missing: list):
    from ..commands import market_headlines

    got = _try(missing, "news (market-headlines)", market_headlines.run, Namespace(limit=NEWS_LIMIT, days=2, force_fallback=False), ctx)
    if got is None:
        return None
    warnings.extend(f"news: {w}" for w in got.warnings)
    missing.extend({"item": "news", "reason": m.get("reason"), "source": m.get("source")} for m in got.missing)
    return got.data


def _calendar(ctx: Context, warnings: list, missing: list):
    from ..commands import econ_calendar

    today = ctx.now().astimezone(CT).date()
    args = Namespace(start=today.isoformat(), end=(today + timedelta(days=1)).isoformat(), force_fallback=False)
    got = _try(missing, "calendar (econ-calendar)", econ_calendar.run, args, ctx)
    if got is None:
        return None
    warnings.extend(f"calendar: {w}" for w in got.warnings)
    missing.extend({"item": "calendar", "reason": m.get("reason"), "source": m.get("source")} for m in got.missing)
    return got.data
