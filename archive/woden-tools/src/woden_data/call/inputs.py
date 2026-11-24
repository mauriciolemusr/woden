"""Live inputs of a call. READ ONLY: quotes, option chains, balance, bars, calendar. No trade endpoint is touched.

Each reader returns `(value, problem)`. `problem` is None on success, else one short plain reason. The builder turns a
problem into "not checked: <what>" and goes on. A reader never raises.
Tests replace these functions (they are plain module-level functions).
"""

import datetime as dt
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from .. import bardata, etrade_bridge, market, output, techcalc
from . import options as opt
from .util import num

PORTFOLIO_STATE = "C:/Users/you/AppData/Local/hermes/profiles/woden/workspace/state/portfolio_state.json"
MACRO_KINDS = ("FOMC", "CPI")


class Rows(list):
    """Chain rows plus the count of E*TRADE requests that read them (the scale check)."""

    requests = 0


def session_of(moment: dt.datetime) -> str:
    """pre | regular | post | closed (New York clock; the holiday list is L1's job)."""
    local = moment.astimezone(output.NY)
    if local.weekday() >= 5:
        return "closed"
    if market.is_open(moment):
        return "regular"
    t = local.time()
    if dt.time(4, 0) <= t < dt.time(9, 30):
        return "pre"
    if dt.time(16, 0) <= t < dt.time(20, 0):
        return "post"
    return "closed"


NAMES_FILE = "C:/Users/you/AppData/Local/hermes/profiles/woden/workspace/state/ticker_names.json"


def display_name(symbol: str, etrade_name, path: str = NAMES_FILE):
    """The short company name from ticker_names.json; else the E*TRADE name; else None."""
    try:
        name = json.loads(Path(path).read_text(encoding="utf-8")).get(symbol)
        if isinstance(name, str) and name.strip():
            return name.strip()
    except (OSError, ValueError, AttributeError):
        pass
    return etrade_name.strip().title() if isinstance(etrade_name, str) and etrade_name.strip() else None


def read_quote(symbol: str, seconds: float, now: dt.datetime):
    """One E*TRADE quote with bid, ask, name, session and the next earnings date."""
    if etrade_bridge.token_state() != etrade_bridge.ACTIVE:
        return None, "E*TRADE token is not active"
    reply = etrade_bridge.stock_quotes([symbol], seconds)
    if reply.status != "ok" or not reply.quotes:
        return None, reply.reason or f"E*TRADE returned no quote for {symbol}"
    item = reply.quotes[0]
    d = item.get("All") if isinstance(item.get("All"), dict) else {}
    when = d.get("timeOfLastTrade") or item.get("dateTimeUTC")  # the last trade time; dateTimeUTC lags it
    return {
        "symbol": symbol, "name": display_name(symbol, d.get("companyName")), "price": num(d.get("lastTrade")), "bid": num(d.get("bid")), "ask": num(d.get("ask")),
        "quoteStatus": item.get("quoteStatus"), "session": session_of(now),
        "asOf": output.iso_ct(dt.datetime.fromtimestamp(when, dt.timezone.utc)) if isinstance(when, (int, float)) else output.iso_ct(now),
        "nextEarningDate": etrade_bridge.parse_date(d.get("nextEarningDate")), "source": "E*TRADE quotes", "requests": reply.requests,
    }, None


def read_chart(ctx, symbol: str):
    """Daily bars and the technicals of this run. -> ({tech, rows, closes}, problem)."""
    try:
        loaded = bardata.load(ctx, symbol)
        tech, warnings = techcalc.compute(loaded)
    except Exception as error:  # a source error; the text may hold a URL
        return None, f"daily bars failed ({type(error).__name__})"
    rows = loaded.rows[:-1] if loaded.partial else loaded.rows
    return {"tech": tech, "rows": rows, "closes": [r["close"] for r in rows], "warnings": warnings}, None


def _etrade_cli() -> str | None:
    exe = Path(sys.executable).parent / "woden-etrade.exe"
    return str(exe) if exe.exists() else shutil.which("woden-etrade")


def _etrade_json(args: list[str], seconds: float):
    exe = _etrade_cli()
    if not exe:
        return None, "woden-etrade command not found"
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME")}
    try:
        done = subprocess.run([exe, *args], capture_output=True, text=True, timeout=seconds, env=env)
        body = json.loads(done.stdout or "{}")
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return None, "woden-etrade did not answer in time or gave no JSON"
    if not body.get("ok"):
        return None, "woden-etrade reply was not ok"
    return body, None


def read_account(account: str | None, seconds: float):
    """Live balance + options room. -> ({accountValue, settledCash, optionLevel, optionRoom, ...}, problem)."""
    if not account:
        return None, "no --account given (last 4 digits)"
    bal, why = _etrade_json(["balance", "--account", account, "--timeout", str(int(seconds))], seconds + 5)
    if bal is None:
        return None, f"live balance: {why}"
    data = bal.get("data") or {}
    state, why2 = _etrade_json(["portfolio-state", "--account", account, "--no-write", "--timeout", str(int(seconds))], seconds + 5)
    sdata = (state or {}).get("data") or {}
    options = sdata.get("options") or {}
    out = {
        "accountValue": num(data.get("totalAccountValue")), "settledCash": num(data.get("settledCashForInvestment")),
        "cashBuyingPower": num(data.get("cashBuyingPower")), "optionLevel": data.get("optionLevel"),
        "optionRoom": num(options.get("headroomUsd")), "optionPct": num(options.get("pct")),
        "asOf": bal.get("asOf"), "source": "E*TRADE balance + portfolio-state",
    }
    if out["optionRoom"] is None:
        out["optionRoomProblem"] = f"option room: {why2 or 'portfolio-state gave no headroom'}"
    return out, None


def read_account_file(path: str = PORTFOLIO_STATE):
    """Fallback: the stored portfolio_state.json (marked as a file read with its own asOf)."""
    try:
        s = json.loads(Path(path).read_text(encoding="utf-8"))
        cash = s.get("cash") or {}
        return {
            "accountValue": num(s.get("accountValue")), "settledCash": num(cash.get("availableForInvestment")), "cashBuyingPower": None,
            "optionLevel": None, "optionRoom": num((s.get("options") or {}).get("headroomUsd")), "optionPct": num((s.get("options") or {}).get("pct")),
            "asOf": s.get("asOf"), "source": "portfolio_state.json (stored file, not a live pull)",
        }, None
    except (OSError, ValueError, AttributeError):
        return None, "portfolio_state.json missing or unreadable"


def read_chain(symbol: str, right: str, horizon_days: int, today: dt.date, expiry: str | None, seconds: float):
    """Two expiries from the first one that outlives the horizon (or the one expiry Woden named). -> (rows, problem)."""
    if etrade_bridge.token_state() != etrade_bridge.ACTIVE:
        return None, "E*TRADE token is not active"
    if expiry:
        floor, span, count = dt.date.fromisoformat(expiry), 0, 1
    else:
        floor, span, count = opt.min_expiry(today, horizon_days), 45, 2
    reply = etrade_bridge.option_chains(symbol, count, span, floor, seconds)
    if reply.status == "error" or not reply.expiries:
        return None, reply.reason or "no option chain"
    rows = Rows(opt.rows_of(reply.expiries, right, today))
    rows.requests = reply.requests
    return rows, (reply.reason if reply.status == "partial" else None)


CALENDAR_FILE = "C:/Users/you/AppData/Local/hermes/profiles/woden/workspace/state/calendar.json"


def read_report_date(symbol: str, today: dt.date, path: str = CALENDAR_FILE):
    """Fallback when E*TRADE gives no report date: the stored calendar (Nasdaq earnings rows). -> ({date, source, asOf, part}, None)."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        rows = [e for e in data.get("events", []) if e.get("kind") == "ER" and e.get("symbol") == symbol and str(e.get("date", "")) >= today.isoformat()]
    except (OSError, ValueError, AttributeError, TypeError):
        return None, "stored calendar missing or unreadable"
    if not rows:
        return None, "no report date in the stored calendar"
    row = min(rows, key=lambda e: e["date"])
    return {"date": dt.date.fromisoformat(row["date"]), "source": f"calendar.json ({row.get('source')})", "asOf": row.get("asOf"), "part": row.get("part")}, None


def read_events(ctx, start: dt.date, end: dt.date):
    """Fed and CPI dates inside [start, end] from the official sources (BLS, Fed). -> (rows, problem).

    ForexFactory (consensus, unofficial) is skipped on purpose: it is rate limited and cost 40 s in the live run.
    """
    try:
        from ..commands import econ_calendar
        from ..sources._util import attempt
    except Exception as error:
        return None, f"economic calendar failed to load ({type(error).__name__})"
    rows, problems = [], []
    for module, kinds in econ_calendar.OFFICIAL:
        if not set(kinds) & set(MACRO_KINDS):
            continue
        got, error = attempt(module.fetch, ctx)
        if error is not None:
            problems.append(f"{module.SOURCE}: {error.reason}")
            continue
        found, info = got
        stamp = output.iso_ct(info.fetched_at)
        rows += [{"date": r["date"], "event": r["event"], "kind": r["kind"], "source": module.SOURCE, "asOf": stamp}
                 for r in found if r.get("kind") in MACRO_KINDS and start.isoformat() <= r["date"] <= end.isoformat()]
    rows.sort(key=lambda r: (r["date"], r["kind"]))
    return rows, ("; ".join(problems) or None)
