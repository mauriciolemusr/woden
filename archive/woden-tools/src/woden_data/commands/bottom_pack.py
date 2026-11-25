"""`bottom-pack [--json]`: raw data for the bottom-signal rows (blueprint T6, rows B1-B11). No verdict, no state call.

Rows (each has `source`, `asOf`, `age_sec`, `stale`):
- `indexes`: SPY QQQ SMH IWM RSP. Price, % today, distance to SMA50 and SMA200, distance to the levels in
  `<workspace>/state/watch-levels.json` (read only; missing file gives `levels: "none"`).
- `drivers`: NVDA MSFT AAPL AMZN GOOGL META AVGO. Price, % today, distance to SMA200 and to the computed support.
- `breadth`: RSP/SPY ratio against its 20 day average; share of a fixed basket above SMA50 and SMA200 (cached daily bars).
- `volumePace`: SPY and QQQ. Pace = cumulative volume / (avg20 daily volume x session fraction). `recheck` when pace > 5.
- `vix`: VIX, VIX9D, VIX3M with ratios (the `macro` live path; CBOE history under --force-fallback, prior close).
- `putCall`: SPY and QQQ put/call (volume and open interest) on the 2 nearest expiries, and the 3 biggest put OI strikes below price.
- `crossAsset`: HYG, LQD, ^TNX, DX-Y.NYB % today.
- `breadth.market`: advancing / declining, new high / new low, above / below SMA50 and SMA200 for all US listed issues (Finviz home page).
- `partial_signal_set` and `missing_signals`: the rows with no free source (see `docs/woden-data-bottom-pack.md`).

Definitions (shown in `data.rules`):
- A completed session is a daily bar dated before today, or dated today after 16:00 New York.
- SMA50, SMA200, avg20 volume and the 20 session low use completed sessions only. The price is the live quote.
- Session fraction = minutes from 09:30 New York to the volume time / 390 (half days are not modelled). After the close it is 1.

`--record` writes one row per day to table `bottom_history` of `--db` (default: the live Woden `data/woden.db`) after 14:55 CT.
`--force-record` writes at any time (test db). A second run on the same day updates the row and never adds a second one.
"""

import json
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path

from .. import bardata, etrade_bridge, market, output, quotecheck
from ..core import Context, Result
from ..errors import ConfigError, DataError, DeadlineExceeded, UsageError
from ..sources import cboe, finviz_breadth, vix_live, yahoo_quote
from ..sources._cal import CT
from ..sources._util import attempt
from . import unusual_options
from ._calendar import DEFAULT_WORKSPACE

NAME = "bottom-pack"
HELP = "Raw bottom-signal data: indexes and drivers vs SMA/support, RSP/SPY, breadth, volume pace, VIX term, SPY/QQQ put/call, cross-asset. No verdict."
DEFAULT_TIMEOUT = 120.0

INDEXES = ["SPY", "QQQ", "SMH", "IWM", "RSP"]
DRIVERS = ["NVDA", "MSFT", "AAPL", "AMZN", "GOOGL", "META", "AVGO"]
CROSS = ["HYG", "LQD", "^TNX", "DX-Y.NYB"]
PACE_SYMBOLS = ["SPY", "QQQ"]
PUTCALL_SYMBOLS = ["SPY", "QQQ"]
PUTCALL_EXPIRIES = 2
RECHECK_ABOVE = 5.0
QUOTE_STALE_SECONDS = 30 * 60  # the Yahoo feed is up to 15 minutes late; 15 more minutes of slack
CROSS_STALE_SECONDS = 90 * 60  # ^TNX and the dollar index do not print every minute
CHAIN_STALE_SECONDS = 30 * 60
RECORD_AFTER = (14, 55)  # CT
SESSION_MINUTES = 390
MIN_BARS_SMA200 = 200
MIN_BARS_SMA50 = 50

MISSING_SIGNALS = [
    "B1/B3 NYSE up/down volume (90% days): no free source (WSJ Markets Diary and Barchart need a browser)",
    "B5 Zweig breadth thrust: needs 10 daily rows in bottom_history; Finviz counts all US issues, not NYSE only",
]
ZWEIG_DAYS = 10

RULES = {
    "completedSession": "a daily bar dated before today, or dated today after 16:00 New York",
    "sma": "SMA50 and SMA200 of completed closes; distance = live price / SMA - 1",
    "support": "computed support = lowest close of the last 20 completed sessions, and the SMA50; distance = live price / support - 1",
    "volumePace": "cumulative volume / (avg20 daily volume x session fraction); avg20 = mean volume of the last 20 completed sessions",
    "sessionFraction": "minutes from 09:30 New York to the volume time / 390; 1 after the close (basis last_session); half days not modelled",
    "rspSpy": "RSP price / SPY price now, against the mean of the daily close ratios of the last 20 completed sessions",
    "breadth": "share of the basket whose last cached daily close is above its SMA50 (50 closes) and SMA200 (200 closes); symbols with too few bars are left out",
    "putCall": "put / call ratio of the summed volume and of the summed open interest per expiry (the 2 nearest expiries on or after today)",
    "putWalls": "the 3 strikes below the near price with the most put open interest, summed over the expiries read",
}


def add_arguments(parser) -> None:
    parser.add_argument("--json", action="store_true", help="accepted for symmetry; the output is always JSON")
    parser.add_argument("--workspace", metavar="DIR", default=None, help="the Woden workspace folder (default: the live one)")
    parser.add_argument("--levels-file", metavar="FILE", default=None, help="watch levels JSON (default <workspace>/state/watch-levels.json)")
    parser.add_argument("--basket-file", metavar="FILE", default=None, help="basket JSON with a `symbols` map (default <workspace>/regime/spdr-sector-map.json)")
    parser.add_argument("--refresh-breadth", type=int, default=0, metavar="N",
                        help="first fetch daily bars for up to N stale or missing basket symbols (about 2 per second; default 0 = cache only)")
    parser.add_argument("--record", action="store_true", help="write the daily row to bottom_history (only after 14:55 CT on a weekday)")
    parser.add_argument("--force-record", action="store_true", help="write the daily row now, at any time (use a test db)")
    parser.add_argument("--db", metavar="FILE", default=None, help="SQLite file for bottom_history (default <workspace>/data/woden.db)")
    parser.add_argument("--no-etrade", action="store_true", help="skip E*TRADE (no option chains, no volume cross-check)")
    parser.add_argument("--force-fallback", action="store_true", help="VIX from CBOE history (prior close); skip the E*TRADE chains with a named error")


# ---- small helpers --------------------------------------------------------------------------------------------------


def _r(value, places=2):
    return round(value, places) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _pct(now_value, base):
    if isinstance(now_value, (int, float)) and isinstance(base, (int, float)) and base:
        return now_value / base * 100 - 100
    return None


def _age(moment: datetime | None, now: datetime) -> int | None:
    return max(0, int((now - moment).total_seconds())) if moment else None


def _iso_ct(moment: datetime | None) -> str | None:
    return moment.astimezone(CT).isoformat(timespec="seconds") if moment else None


def _parse_time(text) -> datetime | None:
    try:
        return datetime.fromisoformat(text) if text else None
    except ValueError:
        return None


def completed(rows: list[dict], now: datetime) -> list[dict]:
    """Bars of finished sessions only."""
    local = now.astimezone(output.NY)
    today = local.date().isoformat()
    after_close = local.weekday() < 5 and local.time() >= market.CLOSE
    return [r for r in rows if r["date"] < today or (r["date"] == today and after_close)]


def _mean(values):
    return sum(values) / len(values) if values else None


def _sma_last(closes: list[float], n: int) -> float | None:
    return _mean(closes[-n:]) if len(closes) >= n else None


def _stale(moment: datetime | None, now: datetime, limit: int) -> bool:
    if moment is None:
        return True
    if market.is_open(now):
        return (now - moment).total_seconds() > limit
    return moment < market.last_close_before(now) - timedelta(minutes=30)


def session_fraction(moment: datetime, now: datetime) -> tuple[float, str]:
    """(fraction, basis). `moment` is the time of the cumulative volume."""
    if not market.is_open(now):
        return 1.0, "last_session"
    local = moment.astimezone(output.NY)
    opened = datetime.combine(local.date(), market.OPEN, tzinfo=output.NY)
    minutes = (local - opened).total_seconds() / 60
    return min(max(minutes, 1.0), SESSION_MINUTES) / SESSION_MINUTES, "live"


# ---- levels ---------------------------------------------------------------------------------------------------------


def read_levels(path: Path) -> tuple[dict, str | None]:
    """The A3 file (W owns it). Accepted shapes: {SYM: {name: number}} or {"levels": {SYM: {name: number}}}.
    Return ({SYM: [(name, level)]}, problem)."""
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return {}, "file missing"
    except (OSError, ValueError):
        return {}, "file unreadable"
    block = data.get("levels") if isinstance(data, dict) and isinstance(data.get("levels"), dict) else data
    out: dict[str, list] = {}
    if isinstance(block, dict):
        for symbol, entry in block.items():
            if not isinstance(entry, dict):
                continue
            pairs = [(str(k), float(v)) for k, v in entry.items() if isinstance(v, (int, float)) and not isinstance(v, bool)]
            if pairs:
                out[str(symbol).upper()] = pairs
    return out, None if out else "file has no levels"


# ---- rows -----------------------------------------------------------------------------------------------------------


def quote_base(row: dict, now: datetime, limit: int) -> dict:
    moment = _parse_time(row.get("priceTime"))
    price, prev = row.get("price"), row.get("previousClose")
    return {
        "symbol": row["symbol"],
        "source": yahoo_quote.SOURCE,
        "asOf": _iso_ct(moment),
        "age_sec": _age(moment, now),
        "stale": _stale(moment, now, limit),
        "price": _r(price, 4),
        "previousClose": _r(prev, 4),
        "pctToday": _r(row.get("changePct") if isinstance(row.get("changePct"), (int, float)) else _pct(price, prev)),
    }


def screen_quotes(ctx: Context, quotes: dict) -> dict[str, str]:
    """{symbol: reason} for the Yahoo rows that fail the shared sanity check (`quotecheck`)."""
    views, refs = {}, {}
    for name, row in quotes.items():
        moment = _parse_time(row.get("priceTime"))
        day = moment.astimezone(output.NY).date().isoformat() if moment else None
        views[name] = {"price": row.get("price"), "prev": row.get("previousClose"), "pct": row.get("changePct"),
                       "day": day, "basis": "regular"}
        if name in quotecheck.BANDED:
            stored = ctx.cache.load_bars(name)
            if stored is not None:
                refs[name] = quotecheck.ref_close(stored.rows, day)
    return quotecheck.screen(views, refs)


def bar_stats(loaded, now: datetime) -> dict:
    rows = completed(loaded.rows, now)
    closes = [r["close"] for r in rows]
    vols = [r["volume"] for r in rows]
    last20 = closes[-20:]
    return {
        "completedBars": len(rows),
        "lastCompletedBar": rows[-1]["date"] if rows else None,
        "sma50": _sma_last(closes, MIN_BARS_SMA50),
        "sma200": _sma_last(closes, MIN_BARS_SMA200),
        "low20Close": min(last20) if len(last20) == 20 else None,
        "avg20Volume": _mean(vols[-20:]) if len(vols) >= 20 and all(v is not None for v in vols[-20:]) else None,
        "closesByDate": {r["date"]: r["close"] for r in rows},
    }


def index_row(base: dict, stats: dict | None, levels: dict | None) -> dict:
    row = dict(base)
    price = base["price"]
    row["barSource"] = "yahoo_chart" if stats else None
    row["sma50"] = _r(stats["sma50"]) if stats else None
    row["sma200"] = _r(stats["sma200"]) if stats else None
    row["vsSma50Pct"] = _r(_pct(price, stats["sma50"])) if stats else None
    row["vsSma200Pct"] = _r(_pct(price, stats["sma200"])) if stats else None
    if levels is None:
        row["levels"] = "none"
    elif base["symbol"] not in levels:
        row["levels"] = "none"
    else:
        row["levels"] = [{"name": n, "level": v, "vsPct": _r(_pct(price, v))} for n, v in levels[base["symbol"]]]
    return row


def driver_row(base: dict, stats: dict | None) -> dict:
    row = dict(base)
    price = base["price"]
    low20 = stats["low20Close"] if stats else None
    sma50 = stats["sma50"] if stats else None
    row["barSource"] = "yahoo_chart" if stats else None
    row["sma200"] = _r(stats["sma200"]) if stats else None
    row["vsSma200Pct"] = _r(_pct(price, stats["sma200"])) if stats else None
    row["support"] = {
        "rule": RULES["support"],
        "low20Close": _r(low20),
        "sma50": _r(sma50),
        "vsLow20ClosePct": _r(_pct(price, low20)),
        "vsSma50Pct": _r(_pct(price, sma50)),
        "belowLow20Close": (price < low20) if isinstance(price, (int, float)) and low20 else None,
        "belowSma50": (price < sma50) if isinstance(price, (int, float)) and sma50 else None,
    }
    return row


def rsp_spy(quotes: dict, stats: dict, now: datetime) -> dict:
    rsp, spy = quotes.get("RSP"), quotes.get("SPY")
    block = {"source": yahoo_quote.SOURCE, "asOf": None, "age_sec": None, "stale": True, "ratioToday": None,
             "avg20Ratio": None, "vsAvg20Pct": None, "sessionsInAverage": 0, "rule": RULES["rspSpy"]}
    if not rsp or not spy or "RSP" not in stats or "SPY" not in stats:
        return block
    a, b = quote_base(rsp, now, QUOTE_STALE_SECONDS), quote_base(spy, now, QUOTE_STALE_SECONDS)
    ratios = []
    spy_closes = stats["SPY"]["closesByDate"]
    for day, close in sorted(stats["RSP"]["closesByDate"].items())[-20:]:
        if day in spy_closes and spy_closes[day]:
            ratios.append(close / spy_closes[day])
    ratio = a["price"] / b["price"] if a["price"] and b["price"] else None
    avg = _mean(ratios) if len(ratios) == 20 else None
    older = min((x for x in (a["asOf"], b["asOf"]) if x), default=None)
    block.update(
        asOf=older,
        age_sec=max((x for x in (a["age_sec"], b["age_sec"]) if x is not None), default=None),
        stale=a["stale"] or b["stale"],
        ratioToday=_r(ratio, 5), avg20Ratio=_r(avg, 5), vsAvg20Pct=_r(_pct(ratio, avg), 3), sessionsInAverage=len(ratios),
        rspPrice=a["price"], spyPrice=b["price"],
    )
    return block


def _prev_weekday(day: date) -> date:
    day -= timedelta(days=1)
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return day


def _cached(ctx: Context, symbol: str):
    for name in (symbol, symbol.replace(".", "-")):  # Yahoo writes BRK-B for BRK.B
        stored = ctx.cache.load_bars(name)
        if stored is not None and stored.rows:
            return name, stored
    return None, None


def basket_breadth(ctx: Context, path: Path, now: datetime, refresh: int = 0) -> tuple[dict, str | None]:
    """Share of the basket above SMA50 and SMA200 from cached daily bars.

    A symbol counts when its last cached bar is the newest session or the one before it. Older symbols are listed as
    `stale` and left out. With `refresh` > 0 the command first fetches up to that many stale or missing symbols
    (the only requests this function sends)."""
    try:
        symbols = list(json.loads(path.read_text(encoding="utf-8-sig"))["symbols"])
    except (OSError, ValueError, KeyError, TypeError):
        return {"source": "bars_cache", "basket": str(path.name), "size": 0}, f"basket file {path.name} unreadable"
    size = len(symbols)
    # the newest bar date a healthy cache holds: today during the session, else the date of the last close
    newest_day = now.astimezone(output.NY).date() if market.is_open(now) else market.last_close_before(now).astimezone(output.NY).date()
    oldest_ok = _prev_weekday(newest_day).isoformat()

    def classify():
        fresh, old, none = {}, [], []
        for symbol in symbols:
            _, stored = _cached(ctx, symbol)
            if stored is None:
                none.append(symbol)
            elif stored.rows[-1]["date"] >= oldest_ok:
                fresh[symbol] = stored
            else:
                old.append(symbol)
        return fresh, old, none

    fresh, old, none = classify()
    refreshed = refresh_failed = 0
    if refresh > 0:
        for symbol in (old + none)[:refresh]:
            if ctx.deadline.remaining() < 10:
                break
            try:
                bardata.load(ctx, symbol.replace(".", "-"))
                refreshed += 1
            except DeadlineExceeded:
                break
            except (DataError, UsageError):  # a symbol the source does not know
                refresh_failed += 1
        fresh, old, none = classify()

    above50 = above200 = n50 = n200 = 0
    dates: dict[str, int] = {}
    fetched: list[datetime] = []
    for stored in fresh.values():
        dates[stored.rows[-1]["date"]] = dates.get(stored.rows[-1]["date"], 0) + 1
        fetched.append(stored.fetched_at)
        closes = [r["close"] for r in stored.rows]  # the last cached close is the price (it may be today's partial bar)
        if len(closes) >= MIN_BARS_SMA50:
            n50 += 1
            above50 += closes[-1] > _sma_last(closes, MIN_BARS_SMA50)
        if len(closes) >= MIN_BARS_SMA200:
            n200 += 1
            above200 += closes[-1] > _sma_last(closes, MIN_BARS_SMA200)
    newest = max(fetched) if fetched else None
    oldest = min(fetched) if fetched else None
    block = {
        "source": "bars_cache",
        "barSource": "yahoo_chart (cached daily bars)",
        "basket": path.name,
        "size": size,
        "withBars": len(fresh) + len(old),
        "used": len(fresh),
        "staleExcluded": len(old),
        "noBars": len(none),
        "coveragePct": _r(len(fresh) / size * 100, 1) if size else None,
        "freshRule": f"last cached bar dated {oldest_ok} or later",
        "noBarsSample": none[:10],
        "lastBarDates": dict(sorted(dates.items(), reverse=True)),
        "barsFetchedNewest": _iso_ct(newest),
        "barsFetchedOldest": _iso_ct(oldest),
        "refresh": {"asked": refresh, "fetched": refreshed, "failed": refresh_failed},
        "asOf": _iso_ct(newest),
        "age_sec": _age(newest, now),
        "stale": not fresh or len(fresh) < size * 0.8,
        "above50": above50, "of50": n50, "pctAbove50": _r(above50 / n50 * 100, 1) if n50 else None,
        "above200": above200, "of200": n200, "pctAbove200": _r(above200 / n200 * 100, 1) if n200 else None,
        "rule": RULES["breadth"],
    }
    return block, None if fresh else "no basket symbol has fresh cached bars"


def volume_pace(symbol: str, quote: dict | None, stats: dict | None, etrade: dict | None, now: datetime) -> dict:
    block = {"symbol": symbol, "source": yahoo_quote.SOURCE, "asOf": None, "age_sec": None, "stale": True,
             "cumVolume": None, "avg20Volume": None, "sessionFraction": None, "basis": None, "pace": None, "recheck": None,
             "formula": RULES["volumePace"]}
    if not quote or not stats:
        return block
    moment = _parse_time(quote.get("priceTime"))
    vol = quote.get("volume")
    avg = stats["avg20Volume"]
    block.update(asOf=_iso_ct(moment), age_sec=_age(moment, now), stale=_stale(moment, now, QUOTE_STALE_SECONDS),
                 cumVolume=vol, avg20Volume=_r(avg, 0))
    if moment and isinstance(vol, (int, float)) and avg:
        frac, basis = session_fraction(moment, now)
        pace = vol / (avg * frac)
        block.update(sessionFraction=_r(frac, 4), basis=basis, pace=_r(pace, 3), recheck=pace > RECHECK_ABOVE)
    if etrade:
        total = etrade.get("volume")
        block["etradeCheck"] = {
            "source": "etrade_quotes", "asOf": _iso_ct(etrade.get("time")), "cumVolume": total,
            "diffVsMainPct": _r(_pct(total, vol), 3), "quoteStatus": etrade.get("status"),
        }
    return block


# ---- VIX ------------------------------------------------------------------------------------------------------------


def vix_block(ctx: Context, force_fallback: bool, now: datetime, warnings: list[str], missing: list) -> dict:
    out = {"vix": None, "vix9d": None, "vix3m": None, "vixVix3m": None, "vix9dVix": None, "ratioBasis": None, "fallback": None}
    blocks: dict = {}
    if not force_fallback:
        try:
            blocks, problems = vix_live.read(ctx, warnings)
            for text in problems:
                missing.append({"source": vix_live.SOURCE, "item": "VIX", "reason": text})
        except (ConfigError, UsageError, DeadlineExceeded):
            raise
        except DataError as error:
            force_fallback = True
            out["fallback"] = {"from": vix_live.SOURCE, "reason": error.reason, "to": cboe.SOURCE}
            warnings.append(f"PRIMARY FAILED ({error.reason}); VIX values come from {cboe.SOURCE} (prior close, not live)")
    else:
        out["fallback"] = {"from": vix_live.SOURCE, "reason": "--force-fallback", "to": cboe.SOURCE}
    if force_fallback:
        for key, (url, label) in {"vix": (cboe.VIX_URL, "VIX"), "vix9d": (cboe.VIX9D_URL, "VIX9D"), "vix3m": (cboe.VIX3M_URL, "VIX3M")}.items():
            got, error = attempt(cboe.read, ctx, url, label)
            if error is not None:
                missing.append({"source": cboe.SOURCE, "item": label, "reason": error.reason})
            else:
                blocks[key] = got
        if market.is_open(now) and blocks:
            missing.append({"source": cboe.SOURCE, "item": "VIX",
                            "reason": "live VIX is not used (fallback); only prior-close history is available in an open session"})
    for key in ("vix", "vix9d", "vix3m"):
        b = blocks.get(key)
        if not b:
            continue
        moment = _parse_time(b["asOf"]) if b.get("basis") == "live" or "T" in str(b.get("asOf")) else None
        out[key] = {
            "source": b["source"], "close": b["close"], "basis": b["basis"], "asOf": _iso_ct(moment) if moment else b["asOf"],
            "age_sec": _age(moment, now) if moment else None,
            "stale": (b["basis"] != "live" and market.is_open(now)),
            "previousClose": b.get("previousClose"),
        }
    v, v3, v9 = (blocks.get(k) for k in ("vix", "vix3m", "vix9d"))
    same = lambda a, b: a and b and a["basis"] == b["basis"] and a["date"] == b["date"]  # noqa: E731
    if same(v, v3):
        out["vixVix3m"] = _r(v["close"] / v3["close"], 3)
        out["ratioBasis"] = v["basis"]
    if same(v, v9):
        out["vix9dVix"] = _r(v9["close"] / v["close"], 3)
        out["ratioBasis"] = out["ratioBasis"] or v["basis"]
    return out


# ---- put / call -----------------------------------------------------------------------------------------------------


def chain_summary(symbol: str, reply, now: datetime) -> dict:
    today = now.astimezone(output.NY).date()
    expiries, walls = [], {}
    near = next((c.get("nearPrice") for c in reply.expiries if c.get("nearPrice") is not None), None)
    newest = None
    for chain in reply.expiries:
        summary, rows = unusual_options.expiry_block(chain, today)
        puts_below = {}
        for r in rows:
            if r["type"] == "PUT" and near and r["strike"] is not None and r["strike"] < near and r["openInterest"]:
                puts_below[r["strike"]] = puts_below.get(r["strike"], 0) + r["openInterest"]
                walls[r["strike"]] = walls.get(r["strike"], 0) + r["openInterest"]
        top = sorted(puts_below.items(), key=lambda kv: (-kv[1], -kv[0]))[:3]
        moment = _parse_time(summary["chainTime"])
        newest = max(newest, moment) if newest and moment else (moment or newest)
        expiries.append({
            "expiry": summary["expiry"], "dte": summary["dte"], "expiryType": summary["expiryType"],
            "callVolume": summary["callVolume"], "putVolume": summary["putVolume"],
            "callOpenInterest": summary["callOpenInterest"], "putOpenInterest": summary["putOpenInterest"],
            "putCallVolume": summary["putCallVolumeRatio"],
            "putCallOpenInterest": _r(summary["putOpenInterest"] / summary["callOpenInterest"]) if summary["callOpenInterest"] else None,
            "quoteType": summary["quoteType"], "chainTime": summary["chainTime"],
            "topPutOiBelowPrice": [{"strike": k, "openInterest": v} for k, v in top],
        })
    top_all = sorted(walls.items(), key=lambda kv: (-kv[1], -kv[0]))[:3]
    return {
        "symbol": symbol, "source": unusual_options.SOURCE, "status": reply.status, "reason": reply.reason,
        "asOf": _iso_ct(newest), "age_sec": _age(newest, now),
        "stale": _stale(newest, now, CHAIN_STALE_SECONDS) if newest else True,
        "nearPrice": near, "expiries": expiries,
        "putWalls": [{"strike": k, "openInterest": v} for k, v in top_all],
        "rule": RULES["putCall"],
    }


# ---- history --------------------------------------------------------------------------------------------------------

COLUMNS = [
    ("recorded_at", "TEXT"), ("source", "TEXT"),
    ("spy_price", "REAL"), ("qqq_price", "REAL"),
    ("spy_exp1", "TEXT"), ("spy_pc_vol_1", "REAL"), ("spy_pc_oi_1", "REAL"),
    ("spy_exp2", "TEXT"), ("spy_pc_vol_2", "REAL"), ("spy_pc_oi_2", "REAL"),
    ("qqq_exp1", "TEXT"), ("qqq_pc_vol_1", "REAL"), ("qqq_pc_oi_1", "REAL"),
    ("qqq_exp2", "TEXT"), ("qqq_pc_vol_2", "REAL"), ("qqq_pc_oi_2", "REAL"),
    ("vix", "REAL"), ("vix9d", "REAL"), ("vix3m", "REAL"), ("vix_basis", "TEXT"),
    ("vix_vix3m", "REAL"), ("vix9d_vix", "REAL"),
    ("rsp_spy", "REAL"), ("rsp_spy_avg20", "REAL"),
    ("pct_above_sma50", "REAL"), ("pct_above_sma200", "REAL"), ("basket_used", "INTEGER"),
    ("spy_vol_ratio", "REAL"), ("qqq_vol_ratio", "REAL"),
    ("advancing", "INTEGER"), ("declining", "INTEGER"), ("adv_ratio", "REAL"), ("new_high", "INTEGER"), ("new_low", "INTEGER"),
    ("us_above_sma50_pct", "REAL"), ("us_above_sma200_pct", "REAL"),
]
SCHEMA = "CREATE TABLE IF NOT EXISTS bottom_history (date TEXT PRIMARY KEY, " + ", ".join(f"{n} {t}" for n, t in COLUMNS) + ")"


def history_row(data: dict, day: str, now: datetime) -> dict:
    row: dict = {"date": day, "recorded_at": _iso_ct(now), "source": "woden-data bottom-pack"}
    for sym in ("SPY", "QQQ"):
        k = sym.lower()
        pc = next((p for p in data["putCall"] if p["symbol"] == sym), None)
        row[f"{k}_price"] = next((r["price"] for r in data["indexes"] if r["symbol"] == sym), None)
        for i in (1, 2):
            e = pc["expiries"][i - 1] if pc and len(pc["expiries"]) >= i else None
            row[f"{k}_exp{i}"] = e["expiry"] if e else None
            row[f"{k}_pc_vol_{i}"] = e["putCallVolume"] if e else None
            row[f"{k}_pc_oi_{i}"] = e["putCallOpenInterest"] if e else None
        row[f"{k}_vol_ratio"] = next((v["pace"] for v in data["volumePace"] if v["symbol"] == sym), None)
    vix = data["vix"]
    for key in ("vix", "vix9d", "vix3m"):
        row[key] = vix[key]["close"] if vix.get(key) else None
    row["vix_basis"] = vix["vix"]["basis"] if vix.get("vix") else None
    row["vix_vix3m"], row["vix9d_vix"] = vix["vixVix3m"], vix["vix9dVix"]
    row["rsp_spy"], row["rsp_spy_avg20"] = data["breadth"]["rspSpy"]["ratioToday"], data["breadth"]["rspSpy"]["avg20Ratio"]
    basket = data["breadth"]["basket"]
    row["pct_above_sma50"], row["pct_above_sma200"] = basket.get("pctAbove50"), basket.get("pctAbove200")
    row["basket_used"] = basket.get("used")
    market_row = data["breadth"].get("market") or {}
    for column, key in (("advancing", "advancing"), ("declining", "declining"), ("adv_ratio", "advRatio"), ("new_high", "newHigh"),
                        ("new_low", "newLow"), ("us_above_sma50_pct", "aboveSma50Pct"), ("us_above_sma200_pct", "aboveSma200Pct")):
        row[column] = market_row.get(key)
    return row


def write_history(path: Path, row: dict) -> str:
    """Upsert by date. A new null never replaces a stored value. Return `inserted` or `updated`."""
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(path), timeout=10, isolation_level=None)
    try:
        con.execute(SCHEMA)
        have = {r[1] for r in con.execute("PRAGMA table_info(bottom_history)")}
        for name, kind in COLUMNS:
            if name not in have:
                con.execute(f"ALTER TABLE bottom_history ADD COLUMN {name} {kind}")
        existed = con.execute("SELECT 1 FROM bottom_history WHERE date=?", (row["date"],)).fetchone() is not None
        names = list(row)
        updates = ", ".join(f"{n}=COALESCE(excluded.{n}, {n})" for n in names if n != "date")
        con.execute(
            f"INSERT INTO bottom_history ({', '.join(names)}) VALUES ({', '.join('?' for _ in names)}) "
            f"ON CONFLICT(date) DO UPDATE SET {updates}",
            [row[n] for n in names],
        )
        return "updated" if existed else "inserted"
    finally:
        con.close()


def zweig_ema(path: Path, day: str, today_ratio) -> dict:
    """Zweig 10 day EMA of advancers / (advancers + decliners) from `bottom_history` plus today's live ratio.
    Null until there are 10 daily rows. The ratio uses all US issues (Finviz), not NYSE only."""
    ratios: dict[str, float] = {}
    try:
        con = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True, timeout=5)
        try:
            for d, r in con.execute("SELECT date, adv_ratio FROM bottom_history WHERE adv_ratio IS NOT NULL AND date < ?", (day,)):
                ratios[d] = r
        finally:
            con.close()
    except sqlite3.Error:
        pass
    if today_ratio is not None:
        ratios[day] = today_ratio
    series = [ratios[d] for d in sorted(ratios)]
    out = {"rows": len(series), "needed": ZWEIG_DAYS, "value": None,
           "rule": "EMA10 over all stored rows; seed = mean of the first 10 rows; k = 2/11"}
    if len(series) >= ZWEIG_DAYS:
        ema = sum(series[:ZWEIG_DAYS]) / ZWEIG_DAYS
        for x in series[ZWEIG_DAYS:]:
            ema = x * 2 / (ZWEIG_DAYS + 1) + ema * (1 - 2 / (ZWEIG_DAYS + 1))
        out["value"] = _r(ema, 4)
    return out


def record_decision(args, now: datetime) -> tuple[bool, str | None]:
    """(write, reason when not)."""
    if args.force_record:
        return True, None
    if not args.record:
        return False, None
    local = now.astimezone(CT)
    if local.weekday() >= 5:
        return False, "weekend: no trading day"
    if (local.hour, local.minute) < RECORD_AFTER:
        return False, f"before {RECORD_AFTER[0]}:{RECORD_AFTER[1]:02d} CT (now {local:%H:%M}); use --force-record for a test db"
    return True, None


# ---- run ------------------------------------------------------------------------------------------------------------


def run(args, ctx: Context) -> Result:
    now = ctx.now()
    workspace = Path(args.workspace or DEFAULT_WORKSPACE)
    warnings: list[str] = []
    missing: list = []
    errors: list[DataError] = []

    # 1. quotes (one Yahoo call)
    names = INDEXES + DRIVERS + CROSS
    try:
        raw = yahoo_quote.check(ctx.http.get_crumbed(yahoo_quote.URL, yahoo_quote.params(names)))
    except (ConfigError, UsageError, DeadlineExceeded):
        raise
    except DataError as error:
        raise DataError(f"Yahoo quotes failed ({error.reason}); the pack has no price rows") from None
    quotes = {r["symbol"]: yahoo_quote.row(r) for r in raw}
    for name in names:
        if name not in quotes:
            missing.append({"source": yahoo_quote.SOURCE, "item": name, "reason": "symbol not in the Yahoo quote reply"})
    for name, why in screen_quotes(ctx, quotes).items():  # a bad quote is MISSING with the reason, never a number
        del quotes[name]
        missing.append({"source": yahoo_quote.SOURCE, "item": name, "reason": why})
        warnings.append(f"quote of {name} not used: {why}")

    # 2. daily bars for indexes and drivers (cache first; Yahoo chart when stale)
    stats: dict[str, dict] = {}
    for symbol in INDEXES + DRIVERS:
        if ctx.deadline.remaining() < 15:
            missing.append({"source": "yahoo_chart", "item": f"bars {symbol}", "reason": "command deadline; later bars not read"})
            continue
        got, error = attempt(bardata.load, ctx, symbol)
        if error is not None:
            missing.append({"source": "yahoo_chart", "item": f"bars {symbol}", "reason": error.reason})
            continue
        stats[symbol] = bar_stats(got, now)
        if stats[symbol]["sma200"] is None:
            warnings.append(f"{symbol}: only {stats[symbol]['completedBars']} completed bars; SMA200 is null")

    # 3. E*TRADE: volume cross-check and option chains
    etrade_vol: dict[str, dict] = {}
    etrade_note = None
    chains: dict[str, object] = {}
    use_etrade = not args.no_etrade
    if args.force_fallback:
        etrade_note = "skipped: --force-fallback (the E*TRADE chains are not read)"
    elif args.no_etrade:
        etrade_note = "skipped: --no-etrade"
    elif etrade_bridge.token_state() != etrade_bridge.ACTIVE:
        etrade_note = f"E*TRADE token is {etrade_bridge.token_state()}; this tool never logs in"
    if args.force_fallback or etrade_note:
        use_etrade = False
    if use_etrade:
        reply = etrade_bridge.stock_quotes(PACE_SYMBOLS, max(5.0, min(25.0, ctx.deadline.remaining() - 5)))
        if reply.status == "ok":
            for item in reply.quotes:
                d = item.get("All") if isinstance(item.get("All"), dict) else {}
                stamp = item.get("dateTimeUTC")
                etrade_vol[str(item.get("symbol", "")).upper()] = {
                    "volume": d.get("totalVolume"), "status": item.get("quoteStatus"),
                    "time": datetime.fromtimestamp(stamp, tz=now.tzinfo) if isinstance(stamp, (int, float)) else None,
                }
        else:
            warnings.append(f"E*TRADE volume cross-check failed: {reply.reason}")
        today = now.astimezone(output.NY).date()
        for symbol in PUTCALL_SYMBOLS:
            left = ctx.deadline.remaining()
            if left < 8:
                missing.append({"source": unusual_options.SOURCE, "item": f"{symbol} put/call", "reason": "command deadline; chains not read"})
                continue
            chains[symbol] = etrade_bridge.option_chains(symbol, PUTCALL_EXPIRIES, None, today, left - 3)
    else:
        for symbol in PUTCALL_SYMBOLS:
            missing.append({"source": unusual_options.SOURCE, "item": f"{symbol} put/call", "reason": f"put/call skipped: {etrade_note}"})

    # 4. build rows
    levels, level_problem = read_levels(Path(args.levels_file) if args.levels_file else workspace / "state" / "watch-levels.json")
    levels_info = {"file": "state/watch-levels.json", "status": "none" if level_problem else "ok", "reason": level_problem}
    indexes = [index_row(quote_base(quotes[s], now, QUOTE_STALE_SECONDS), stats.get(s), None if level_problem else levels)
               for s in INDEXES if s in quotes]
    drivers = [driver_row(quote_base(quotes[s], now, QUOTE_STALE_SECONDS), stats.get(s)) for s in DRIVERS if s in quotes]
    cross = [quote_base(quotes[s], now, CROSS_STALE_SECONDS) for s in CROSS if s in quotes]
    if "HYG" in quotes and "LQD" in quotes and quotes["HYG"].get("previousClose") and quotes["LQD"].get("previousClose"):
        h, l = quotes["HYG"], quotes["LQD"]
        cross.append({
            "symbol": "HYG/LQD", "source": yahoo_quote.SOURCE, "asOf": min(x["asOf"] for x in cross if x["symbol"] in ("HYG", "LQD")),
            "ratio": _r(h["price"] / l["price"], 5), "previousRatio": _r(h["previousClose"] / l["previousClose"], 5),
            "pctToday": _r(_pct(h["price"] / l["price"], h["previousClose"] / l["previousClose"]), 3),
            "age_sec": max(x["age_sec"] for x in cross if x["symbol"] in ("HYG", "LQD") and x["age_sec"] is not None),
            "stale": any(x["stale"] for x in cross if x["symbol"] in ("HYG", "LQD")),
        })

    basket_path = Path(args.basket_file) if args.basket_file else workspace / "regime" / "spdr-sector-map.json"
    basket, basket_problem = basket_breadth(ctx, basket_path, now, args.refresh_breadth)
    if basket_problem:
        missing.append({"source": "bars_cache", "item": "basket breadth", "reason": basket_problem})
    elif basket["used"] < basket["size"]:
        warnings.append(
            f"basket breadth uses {basket['used']} of {basket['size']} symbols "
            f"({basket['staleExcluded']} have bars older than the freshness rule, {basket['noBars']} have none)"
        )

    market_row = None
    got, error = attempt(finviz_breadth.read, ctx)
    if error is not None:
        missing.append({"source": finviz_breadth.SOURCE, "item": "market breadth", "reason": error.reason})
    else:
        counts, info = got
        total = counts["advancing"] + counts["declining"]
        market_row = {
            "source": finviz_breadth.SOURCE, "asOf": _iso_ct(info.fetched_at), "age_sec": _age(info.fetched_at, now), "stale": False,
            "universe": "all US listed issues (NYSE, Nasdaq, AMEX); counts of issues, not volume; the free page may be delayed",
            "advRatio": _r(counts["advancing"] / total, 4) if total else None,
            **counts,
        }

    pace = [volume_pace(s, quotes.get(s), stats.get(s), etrade_vol.get(s), now) for s in PACE_SYMBOLS]
    for p in pace:
        if p["pace"] is None:
            missing.append({"source": yahoo_quote.SOURCE, "item": f"{p['symbol']} volume pace", "reason": "no quote volume, no avg20 volume or no quote time"})
        if p["recheck"]:
            warnings.append(f"{p['symbol']} volume pace is {p['pace']} (> {RECHECK_ABOVE:g}): recheck by hand before you use it")

    vix = vix_block(ctx, args.force_fallback, now, warnings, missing)

    put_call = []
    for symbol, reply in chains.items():
        row = chain_summary(symbol, reply, now)
        if reply.status != "ok":
            missing.append({"source": unusual_options.SOURCE, "item": f"{symbol} put/call", "reason": reply.reason or "chain read failed"})
        if reply.expiries:
            put_call.append(row)

    data = {
        "source": "woden-data bottom-pack",
        "asOf": _iso_ct(now),
        "session": {"open": market.is_open(now), "basis": "live" if market.is_open(now) else "last_session"},
        "indexes": indexes,
        "drivers": drivers,
        "breadth": {"rspSpy": rsp_spy(quotes, stats, now), "basket": basket, "market": market_row},
        "volumePace": pace,
        "vix": vix,
        "putCall": put_call,
        "putCallNote": etrade_note,
        "crossAsset": cross,
        "levels": levels_info,
        "partial_signal_set": True,
        "missing_signals": MISSING_SIGNALS,
        "rules": RULES,
    }

    # 5. daily history
    db_path = Path(args.db) if args.db else workspace / "data" / "woden.db"
    day = now.astimezone(CT).date().isoformat()
    if market_row:
        market_row["zweigEma10"] = zweig_ema(db_path, day, market_row["advRatio"])
    write, why = record_decision(args, now)
    history = {"requested": bool(args.record or args.force_record), "written": False, "reason": why}
    if write:
        row = history_row(data, day, now)
        try:
            history.update(written=True, action=write_history(db_path, row), date=day, db=db_path.name, row=row)
        except sqlite3.Error as error:
            history.update(reason=f"cannot write bottom_history ({type(error).__name__})")
            missing.append({"source": "bottom_history", "item": "daily row", "reason": history["reason"]})
    data["history"] = history

    if not indexes and not drivers:
        raise errors[0] if errors else DataError("no price rows could be built")
    return Result(data, warnings=warnings, missing=missing)
