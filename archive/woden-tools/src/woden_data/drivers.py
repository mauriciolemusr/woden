"""Driver map and live-quote helpers for `market-now` and `ticker-now` (lane v2-L2).

Driver map: a symbol maps to its sector fund (the Select Sector SPDR map in the Woden workspace), and a sector
or an industry maps to the instruments that move it. Energy -> crude. Semis -> SMH. Banks -> the 10-year yield.
`drivers_for(symbol)` returns the plan. `ticker-now` prints one "Driver:" line from it.

Live quotes: E*TRADE is the live source (`etrade_bridge.stock_quotes`, read only). Yahoo is the named backup
(15 minutes late). Each row has `source`, `asOf` (Central Time), `session` and `stale`. A missing symbol is
absent from the result: the caller prints MISSING, never 0.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import etrade_bridge, market, output, quotecheck
from .errors import DataError
from .sources import yahoo_quote

ETRADE = "etrade_quotes"
YAHOO = yahoo_quote.SOURCE
DEFAULT_WORKSPACE = "C:/Users/you/AppData/Local/hermes/profiles/woden/workspace"
SECTOR_MAP_FILE = "regime/spdr-sector-map.json"

# A live quote older than this in a regular session is STALE (seconds).
STALE_ETF = 10 * 60
STALE_INDEX = 30 * 60  # VIX and TNX stop printing at set times; this is slack, not a promise
STALE_YAHOO = 35 * 60  # the Yahoo feed is 15 minutes late by design


@dataclass(frozen=True)
class Driver:
    key: str
    label: str
    etrade: str | None  # E*TRADE symbol (the live source)
    yahoo: str | None  # Yahoo symbol (futures, or the backup)
    scale: float = 1.0  # multiply the price (TNX 49.18 -> 4.918 percent)
    unit: str = ""


DRIVERS: dict[str, Driver] = {d.key: d for d in (
    Driver("crude", "crude oil (USO)", "USO", "CL=F"),
    Driver("gold", "gold (GLD)", "GLD", "GC=F"),
    Driver("y10", "10-year yield", "TNX", "^TNX", 0.1, "%"),
    Driver("semis", "semis (SMH)", "SMH", "SMH"),
    Driver("nasdaq", "Nasdaq 100 (QQQ)", "QQQ", "QQQ"),
    Driver("dollar", "dollar (UUP)", "UUP", "UUP"),
    Driver("regbanks", "regional banks (KRE)", "KRE", "KRE"),
    Driver("homebuilders", "homebuilders (XHB)", "XHB", "XHB"),
    Driver("airlines", "airlines (JETS)", "JETS", "JETS"),
)}

# Sector fund -> driver keys (the "relation" says how the driver moves the sector).
SECTOR_DRIVERS: dict[str, list[tuple[str, str]]] = {
    "XLE": [("crude", "direct")],
    "XLF": [("y10", "direct")],
    "XLK": [("semis", "direct"), ("nasdaq", "direct")],
    "XLC": [("nasdaq", "direct")],
    "XLB": [("dollar", "inverse"), ("gold", "direct")],
    "XLU": [("y10", "inverse")],
    "XLRE": [("y10", "inverse")],
    "XLY": [("y10", "inverse")],
    "XLI": [("dollar", "inverse")],
    "XLV": [],
    "XLP": [],
}

# E*TRADE symbol -> Yahoo symbol, for the backup (indexes carry a caret on Yahoo; ^TNX is already in percent there).
YAHOO_NAME = {"VIX": "^VIX", "VIX9D": "^VIX9D", "VIX3M": "^VIX3M", "TNX": "^TNX"}

SEMIS = {"NVDA", "AMD", "AVGO", "MU", "INTC", "QCOM", "TXN", "AMAT", "LRCX", "KLAC", "MRVL", "ADI", "ON", "NXPI",
         "MCHP", "ARM", "TSM", "ASML", "SMCI", "MPWR", "SWKS", "QRVO", "GFS", "WOLF", "COHR", "ALAB", "CRDO"}
BANKS = {"JPM", "BAC", "C", "WFC", "GS", "MS", "USB", "PNC", "TFC", "SCHW", "COF", "BK", "STT", "FITB", "RF", "HBAN",
         "KEY", "CFG", "MTB", "ZION", "WAL", "CMA"}
REG_BANKS = {"USB", "PNC", "TFC", "FITB", "RF", "HBAN", "KEY", "CFG", "MTB", "ZION", "WAL", "CMA"}
GOLD_MINERS = {"NEM", "GOLD", "AEM", "KGC", "AU", "FNV", "WPM", "GDX", "GDXJ"}
OIL_USERS = {"DAL": "inverse", "UAL": "inverse", "AAL": "inverse", "LUV": "inverse", "ALK": "inverse", "JBLU": "inverse"}
HOMEBUILDERS = {"DHI", "LEN", "PHM", "NVR", "TOL", "KBH", "TMHC"}
OIL_NAMES = {"XOM", "CVX", "COP", "OXY", "EOG", "DVN", "FANG", "APA", "HAL", "SLB", "BKR", "MPC", "VLO", "PSX", "HES", "MRO",
             "USO", "XLE", "XOP", "OIH", "UCO", "SCO"}
FUND_SECTOR = {"XLE": "XLE", "XOP": "XLE", "OIH": "XLE", "XLF": "XLF", "KRE": "XLF", "KBE": "XLF", "XLK": "XLK", "SMH": "XLK",
               "SOXX": "XLK", "XLC": "XLC", "XLB": "XLB", "XLU": "XLU", "XLRE": "XLRE", "XLY": "XLY", "XLI": "XLI",
               "XLV": "XLV", "XLP": "XLP"}


def load_sector_map(workspace: str | Path | None = None) -> tuple[dict, str | None]:
    """Return ({SYM: sector fund}, problem). A missing or odd file gives ({}, reason)."""
    path = Path(workspace or DEFAULT_WORKSPACE) / SECTOR_MAP_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        symbols = data["symbols"]
        if not isinstance(symbols, dict):
            raise ValueError
    except FileNotFoundError:
        return {}, f"{path.name} does not exist"
    except (OSError, ValueError, KeyError, TypeError):
        return {}, f"{path.name} is unreadable"
    return {str(k).upper(): str(v).upper() for k, v in symbols.items()}, None


def drivers_for(symbol: str, sector_map: dict) -> dict:
    """The driver plan of one symbol: {sector, industry, drivers: [(key, relation)], reason}.

    Rule sequence: industry list first (semis, banks, oil names, airlines, gold miners, homebuilders), then the sector fund
    from the map. `sector` is None when the symbol is in no map; `drivers` is then empty and `reason` says why.
    """
    s = symbol.upper()
    sector = FUND_SECTOR.get(s) or sector_map.get(s) or sector_map.get(s.replace("-", "."))
    plan: list[tuple[str, str]] = []
    industry = None
    if s in OIL_NAMES:
        industry, plan = "oil", [("crude", "direct")]
    elif s in OIL_USERS:
        industry, plan = "airlines", [("crude", OIL_USERS[s])]
        sector = sector or "XLI"
    elif s in SEMIS:
        industry, plan = "semis", [("semis", "direct")]
        sector = sector or "XLK"
    elif s in BANKS:
        industry, plan = "banks", [("y10", "direct")] + ([("regbanks", "direct")] if s in REG_BANKS else [])
        sector = sector or "XLF"
    elif s in GOLD_MINERS:
        industry, plan = "gold miners", [("gold", "direct")]
        sector = sector or "XLB"
    elif s in HOMEBUILDERS:
        industry, plan = "homebuilders", [("y10", "inverse"), ("homebuilders", "direct")]
        sector = sector or "XLY"
    elif sector:
        plan = list(SECTOR_DRIVERS.get(sector, []))
    reason = None
    if not sector and not plan:
        reason = f"{s} is not in the sector map, so no driver can be chosen"
    elif not plan:
        reason = f"sector {sector} has no driver in the map (own sector fund only)"
    return {"symbol": s, "sector": sector, "industry": industry, "drivers": plan, "reason": reason}


# ---- live quotes ----------------------------------------------------------------------------------------------------


def session_of(now: datetime) -> str:
    """pre | regular | post | closed, from the New York clock. Holidays are not modelled (L1 adds the holiday list)."""
    local = now.astimezone(output.NY)
    if local.weekday() >= 5:
        return "closed"
    t = local.time()
    if market.OPEN <= t < market.CLOSE:
        return "regular"
    if t >= market.CLOSE and t < datetime(2000, 1, 1, 20, 0).time():
        return "post"
    if datetime(2000, 1, 1, 4, 0).time() <= t < market.OPEN:
        return "pre"
    return "closed"


def _stamp(value) -> datetime | None:
    return datetime.fromtimestamp(value, tz=timezone.utc) if isinstance(value, (int, float)) and value > 0 else None


def _num(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def is_stale(moment: datetime | None, now: datetime, limit: int) -> bool:
    """In a regular session: older than `limit` seconds. Otherwise: older than the last close minus 30 minutes."""
    if moment is None:
        return True
    if market.is_open(now):
        return (now - moment).total_seconds() > limit
    return moment < market.last_close_before(now) - timedelta(minutes=30)


def etrade_row(item: dict, now: datetime, limit: int | None = None) -> dict:
    """One normalised row from an E*TRADE quote item. No value is invented: a missing field is None."""
    d = item.get("All") if isinstance(item.get("All"), dict) else {}
    symbol = str(item.get("symbol", "")).upper()
    kind = (item.get("Product") or {}).get("securityType")
    # price time: the last regular trade when present, else the quote time. After hours `dateTimeUTC` can be an
    # extended-hours stamp that is not the time of the price shown, so the trade time wins.
    moment = _stamp(d.get("timeOfLastTrade")) or _stamp(item.get("dateTimeUTC"))
    price = _num(d.get("lastTrade"))
    ext = d.get("ExtendedHourQuoteDetail") if isinstance(d.get("ExtendedHourQuoteDetail"), dict) else {}
    stale_limit = limit if limit is not None else (STALE_INDEX if kind == "INDX" else STALE_ETF)
    row = {
        "symbol": symbol,
        "source": ETRADE,
        "asOf": output.iso_ct(moment) if moment else None,
        "ageSec": max(0, int((now - moment).total_seconds())) if moment else None,
        "session": session_of(now),
        "quoteStatus": item.get("quoteStatus"),
        "stale": is_stale(moment, now, stale_limit),
        "price": price,
        "previousClose": _num(d.get("previousClose")),
        "changePct": _num(d.get("changeClosePercentage")),
        "volume": _num(d.get("totalVolume")),
        "avgVolume": _num(d.get("averageVolume")),
        "high52": _num(d.get("high52")),
        "low52": _num(d.get("low52")),
        "name": d.get("companyName"),
        "nextEarningDate": d.get("nextEarningDate") or None,
        "extended": None,
    }
    ext_moment = _stamp(ext.get("timeOfLastTrade"))
    if _num(ext.get("lastPrice")) and ext_moment and (moment is None or ext_moment > moment):
        row["extended"] = {"price": ext["lastPrice"], "changePct": _num(ext.get("percentChange")),
                           "asOf": output.iso_ct(ext_moment), "status": ext.get("quoteStatus")}
    if price is None or price == 0 and kind != "INDX":
        row["price"] = None  # 0 is not a price
    elif row["extended"] and row["session"] == "pre":
        # Pre-market (fix 11/24): E*TRADE has rolled `previousClose` to the last regular close, so `lastTrade` vs
        # `previousClose` is 0.00%. The live price is the extended-hours trade; the prior close is the last regular trade.
        ext_row = row["extended"]
        row["regularClose"] = {"price": price, "asOf": row["asOf"]}
        row["price"] = ext_row["price"]
        row["previousClose"] = price
        row["changePct"] = round((ext_row["price"] / price - 1) * 100, 2) if price else ext_row["changePct"]
        row["asOf"] = ext_row["asOf"]
        row["ageSec"] = max(0, int((now - ext_moment).total_seconds()))
        row["stale"] = False
        row["priceBasis"] = "extended"
    return row


def yahoo_row(raw: dict, now: datetime) -> dict:
    r = yahoo_quote.row(raw)
    moment = datetime.fromisoformat(r["priceTime"]) if r.get("priceTime") else None
    price, prev = _num(r.get("price")), _num(r.get("previousClose"))
    # Yahoo's own percent field was wrong for index quotes (VIX -57% when price and prior close say -26%): recompute it.
    change = (price / prev - 1) * 100 if price is not None and prev else _num(r.get("changePct"))
    return {
        "symbol": r["symbol"], "source": YAHOO,
        "asOf": output.iso_ct(moment) if moment else None,
        "ageSec": max(0, int((now - moment).total_seconds())) if moment else None,
        "session": session_of(now), "quoteStatus": r.get("marketState"),
        "stale": is_stale(moment, now, STALE_YAHOO),
        "price": price, "previousClose": prev, "changePct": round(change, 2) if change is not None else None,
        "volume": _num(r.get("volume")), "avgVolume": _num(r.get("avgVolume3m")),
        "high52": _num(r.get("fiftyTwoWeekHigh")), "low52": _num(r.get("fiftyTwoWeekLow")),
        "name": r.get("name"), "nextEarningDate": None, "extended": None, "delayMinutes": r.get("delayMinutes"),
    }


def etrade_quotes(symbols: list[str], now: datetime, seconds: float) -> tuple[dict, str | None]:
    """E*TRADE quotes for the symbols. Return ({SYM: row}, problem). Never raises. A symbol not returned is absent."""
    symbols = list(dict.fromkeys(s.upper() for s in symbols))
    state = etrade_bridge.token_state()
    if state != etrade_bridge.ACTIVE:
        return {}, f"E*TRADE token is {state}; this tool never logs in"
    reply = etrade_bridge.stock_quotes(symbols, max(5.0, seconds))
    if reply.status != "ok":
        return {}, reply.reason or "E*TRADE quote failed"
    rows = {}
    for item in reply.quotes:
        row = etrade_row(item, now)
        if row["symbol"]:
            rows[row["symbol"]] = row
    return rows, None


def yahoo_quotes(ctx, symbols: list[str], now: datetime) -> tuple[dict, str | None]:
    """Yahoo quotes (15 minutes late) for the symbols. Return ({SYM: row}, problem). Never raises a DataError."""
    symbols = list(dict.fromkeys(s.upper() for s in symbols))
    try:
        raw = yahoo_quote.check(ctx.http.get_crumbed(yahoo_quote.URL, yahoo_quote.params(symbols)))
    except DataError as error:
        return {}, f"Yahoo quote failed ({error.reason})"
    return {str(r["symbol"]).upper(): yahoo_row(r, now) for r in raw}, None


def live_quotes(ctx, etrade_symbols: list[str], yahoo_symbols: list[str], now: datetime) -> tuple[dict, dict, list[str]]:
    """E*TRADE for `etrade_symbols`; Yahoo for `yahoo_symbols` (futures) and as the backup for any E*TRADE symbol that
    did not come back. Return (rows by key, notes, problems). The key of a row is the symbol asked.
    Backup rows keep `source` = yahoo_quote, so the reader sees which source gave each number.
    A fund row that fails `quotecheck` is absent (MISSING); `notes["rejected"]` and `problems` hold the reason."""
    rows, problems = {}, []
    notes: dict = {}
    wanted = {s.upper() for s in etrade_symbols}
    # a fund is judged against SPY: pull SPY too when the caller did not ask for it, and take it out again
    extra_market = quotecheck.MARKET not in wanted and bool(wanted & set(quotecheck.GAP_LIMIT))
    if extra_market:
        etrade_symbols = [*etrade_symbols, quotecheck.MARKET]
    got, why = etrade_quotes(etrade_symbols, now, max(5.0, min(25.0, ctx.deadline.remaining() - 8)))
    rows.update(got)
    if why:
        problems.append(why)
        notes["etrade"] = why
    backup = [s.upper() for s in etrade_symbols if s.upper() not in rows]
    # Index rows E*TRADE has not updated since before the last close (VIX9D, VIX3M pre-market): ask Yahoo too;
    # the newer row wins (fix 11/24: VIX9D asOf 11/22 23:01).
    refresh = [s.upper() for s in etrade_symbols if s.upper() in YAHOO_NAME and s.upper() in rows and rows[s.upper()].get("stale")]
    asked = {YAHOO_NAME.get(s, s): s for s in backup + refresh}  # Yahoo name -> the key the caller uses
    want = list(dict.fromkeys([*[s.upper() for s in yahoo_symbols], *asked]))
    if want:
        yrows, ywhy = yahoo_quotes(ctx, want, now)
        if ywhy:
            problems.append(ywhy)
            notes["yahoo"] = ywhy
        replaced = []
        for name, r in yrows.items():
            key = asked.get(name, name)
            if key not in rows:
                rows[key] = r
            elif key in refresh and _newer(r, rows[key]):
                r = dict(r, etradeAsOf=rows[key].get("asOf"))
                if session_of(now) != "regular":
                    # the newest print is the last session's close: its change is not today's change
                    r.update(priceBasis="prior session close", changePct=None)
                rows[key] = r
                replaced.append(key)
        notes["yahooBackupFor"] = [asked[n] for n in asked if n in yrows and asked[n] in backup]
        if replaced:
            notes["yahooNewerFor"] = replaced
    rejected = _rejected(ctx, rows)
    if extra_market:
        rows.pop(quotecheck.MARKET, None)
        rejected.pop(quotecheck.MARKET, None)
        if notes.get("yahooBackupFor"):
            notes["yahooBackupFor"] = [s for s in notes["yahooBackupFor"] if s != quotecheck.MARKET]
    for key, why in rejected.items():
        rows.pop(key, None)
        problems.append(f"quote of {key} not used: {why}")
    if rejected:
        notes["rejected"] = rejected
    return rows, notes, problems


def check_view(row: dict) -> dict:
    """A quote row in the shape `quotecheck` reads."""
    stamp = row.get("asOf")
    day = datetime.fromisoformat(stamp).astimezone(output.NY).date().isoformat() if stamp else None
    if row.get("priceBasis") == "extended":
        basis = "extended"
    elif row.get("session") == "pre" and row.get("source") == ETRADE:
        basis = "idle"  # pre-market with no trade yet: its 0% is not a move
    else:
        basis = "closed" if row.get("session") == "closed" else "regular"
    return {"price": row.get("price"), "prev": row.get("previousClose"), "pct": row.get("changePct"), "day": day, "basis": basis}


def _rejected(ctx, rows: dict) -> dict[str, str]:
    """{key: reason} for the rows that fail the sanity check, with the stored daily closes as the second reference."""
    views = {key: check_view(row) for key, row in rows.items() if row.get("price") is not None}
    refs = {}
    cache = getattr(ctx, "cache", None)
    for key, view in views.items():
        if cache is None or key not in quotecheck.BANDED:
            continue
        stored = cache.load_bars(key)
        if stored is not None:
            refs[key] = quotecheck.ref_close(stored.rows, view["day"])
    return quotecheck.screen(views, refs)


def _newer(a: dict, b: dict) -> bool:
    if not a.get("asOf") or a.get("price") is None:
        return False
    return not b.get("asOf") or datetime.fromisoformat(a["asOf"]) > datetime.fromisoformat(b["asOf"])


def scaled(row: dict | None, driver: Driver) -> dict | None:
    """A driver row with the price scaled (TNX 49.18 -> 4.918). None when the row has no price."""
    if not row or row.get("price") is None:
        return None
    out = dict(row)
    factor = driver.scale if row.get("source") == ETRADE else 1.0  # Yahoo ^TNX is already in percent
    out["price"] = round(row["price"] * factor, 4)
    if row.get("previousClose") is not None:
        out["previousClose"] = round(row["previousClose"] * factor, 4)
    return out
