"""`unusual-options --symbols A,B`: option volume, open interest and IV per contract, as measured.

Raw data from the E*TRADE option chains (read only, needs an ACTIVE token; this tool never logs in).
It does not pick "unusual" contracts. It gives volume, open interest, `volOiRatio`, bid/ask, IV and delta
for every contract of the expiries asked, plus per-expiry call/put totals. Optional flags --min-volume and
--min-ratio cut the contract rows (never the totals). `--summary-only` returns totals only.
IV history is raw rows from a local `iv_history` table when --iv-history-db is given.
`--force-fallback` has no backup to use: E*TRADE is the only option-chain source. The command fails with "no backup source".
"""

import argparse
import sqlite3
from datetime import date, datetime, timezone
from pathlib import Path

from .. import bardata, etrade_bridge, output
from ..core import Context, Result
from ..errors import Unavailable, UsageError

NAME = "unusual-options"
HELP = "Per-contract option volume, open interest, vol/OI, IV from E*TRADE chains for given symbols (read only). No picks."
DEFAULT_TIMEOUT = 300.0
MAX_SYMBOLS = 100
SOURCE = "etrade_chains"
HISTORY_SOURCE = "iv_history"
HISTORY_ROWS = 60


def _bounded(low: int, high: int):
    def parse(text: str) -> int:
        try:
            value = int(text)
        except ValueError:
            raise argparse.ArgumentTypeError("use a whole number") from None
        if not low <= value <= high:
            raise argparse.ArgumentTypeError(f"use a number from {low} to {high}")
        return value

    return parse


def _nonneg(text: str) -> float:
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError("use a number") from None
    if value < 0:
        raise argparse.ArgumentTypeError("use a number of 0 or more")
    return value


def add_arguments(parser) -> None:
    parser.add_argument("--symbols", help="comma list of symbols (at most %d)" % MAX_SYMBOLS)
    parser.add_argument("--symbols-file", metavar="PATH", help="text file, one symbol per line; # comments skipped")
    parser.add_argument("--expiries", type=_bounded(1, 12), default=3, help="read the first N expiries from today (default 3)")
    parser.add_argument("--max-dte", type=_bounded(0, 800), help="also skip expiries more than N days away")
    parser.add_argument("--min-volume", type=_bounded(0, 10**9), help="contract rows: keep volume of at least N")
    parser.add_argument("--min-ratio", type=_nonneg, help="contract rows: keep volume / open interest of at least X (rows with zero open interest are dropped)")
    parser.add_argument("--summary-only", action="store_true", help="return per-expiry totals and ATM IV, no contract rows")
    parser.add_argument("--force-fallback", action="store_true", help="has no backup source: fails with an error (E*TRADE is the only chain source)")
    parser.add_argument("--iv-history-db", metavar="PATH", help="SQLite file with table iv_history: add its raw rows per symbol")


def _symbols(args) -> list[str]:
    out: list[str] = []
    if args.symbols:
        out.extend(p.strip() for p in args.symbols.split(",") if p.strip())
    if args.symbols_file:
        try:
            text = Path(args.symbols_file).read_text(encoding="utf-8-sig")
        except OSError:
            raise UsageError("cannot read the symbols file") from None
        for line in text.splitlines():
            line = line.split("#", 1)[0].strip()
            if line:
                out.append(line.split()[0])
    symbols = list(dict.fromkeys(bardata.check_symbol(s) for s in out))
    if not symbols:
        raise UsageError("give --symbols or --symbols-file")
    if len(symbols) > MAX_SYMBOLS:
        raise UsageError(f"at most {MAX_SYMBOLS} symbols per run")
    return symbols


def _num(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def contract_row(expiry: str, kind: str, raw: dict, near: float | None) -> dict:
    volume, oi = _num(raw.get("volume")), _num(raw.get("openInterest"))
    bid, ask = _num(raw.get("bid")), _num(raw.get("ask"))
    mid = round((bid + ask) / 2, 4) if bid is not None and ask is not None and ask > 0 else None
    greeks = raw.get("OptionGreeks") if isinstance(raw.get("OptionGreeks"), dict) else {}
    iv = _num(greeks.get("iv"))
    strike = _num(raw.get("strikePrice"))
    return {
        "expiry": expiry,
        "type": kind,
        "strike": strike,
        "osi": raw.get("osiKey"),
        "volume": volume,
        "openInterest": oi,
        "volOiRatio": round(volume / oi, 2) if volume is not None and oi else None,
        "oiZero": oi == 0,
        "bid": bid,
        "ask": ask,
        "mid": mid,
        "spreadPct": round((ask - bid) / mid * 100, 2) if mid else None,
        "lastPrice": _num(raw.get("lastPrice")),
        "ivPct": round(iv * 100, 2) if iv is not None else None,
        "delta": _num(greeks.get("delta")),
        "inTheMoney": raw.get("inTheMoney") == "y",
        "strikeVsPricePct": round((strike / near - 1) * 100, 2) if strike and near else None,
        "quoteTime": _iso_epoch(raw.get("timeStamp")),
    }


def _iso_epoch(stamp) -> str | None:
    if isinstance(stamp, (int, float)) and stamp > 0:
        return output.iso_ny(datetime.fromtimestamp(stamp, tz=timezone.utc))
    return None


def expiry_block(chain: dict, today: date) -> tuple[dict, list[dict]]:
    """Return (summary of one expiry, its contract rows)."""
    near = _num(chain.get("nearPrice"))
    rows: list[dict] = []
    for pair in chain["pairs"]:
        for key, kind in (("Call", "CALL"), ("Put", "PUT")):
            raw = pair.get(key) if isinstance(pair, dict) else None
            if isinstance(raw, dict):
                rows.append(contract_row(chain["date"], kind, raw, near))
    calls = [r for r in rows if r["type"] == "CALL"]
    puts = [r for r in rows if r["type"] == "PUT"]

    def total(group, field):
        return sum(r[field] or 0 for r in group)

    cv, pv = total(calls, "volume"), total(puts, "volume")
    atm = None
    if near is not None and rows:
        strike = min({r["strike"] for r in rows if r["strike"] is not None}, key=lambda s: abs(s - near), default=None)
        at = [r for r in rows if r["strike"] == strike and r["ivPct"] is not None]
        if at:
            atm = {"strike": strike, "callIvPct": next((r["ivPct"] for r in at if r["type"] == "CALL"), None),
                   "putIvPct": next((r["ivPct"] for r in at if r["type"] == "PUT"), None),
                   "meanIvPct": round(sum(r["ivPct"] for r in at) / len(at), 2)}
    summary = {
        "expiry": chain["date"],
        "dte": (date.fromisoformat(chain["date"]) - today).days,
        "expiryType": chain.get("expiryType"),
        "contracts": len(rows),
        "callVolume": cv, "putVolume": pv,
        "callOpenInterest": total(calls, "openInterest"), "putOpenInterest": total(puts, "openInterest"),
        "putCallVolumeRatio": round(pv / cv, 2) if cv else None,
        "callVolumeShare": round(cv / (cv + pv), 3) if cv + pv else None,
        "atm": atm,
        "quoteType": chain.get("quoteType"),
        "chainTime": _iso_epoch(chain.get("timeStamp")),
    }
    return summary, rows


def iv_history(path: str, symbol: str) -> dict:
    try:
        con = sqlite3.connect(f"file:{Path(path).as_posix()}?mode=ro", uri=True, timeout=5)
    except sqlite3.Error:
        return {"source": HISTORY_SOURCE, "error": "cannot open the --iv-history-db file", "rows": []}
    try:
        got = con.execute(
            "SELECT date, atm_iv, expiry, dte, event_in_expiry, as_of FROM iv_history WHERE symbol=?", (symbol,)
        ).fetchall()
        got = sorted(got, reverse=True)[:HISTORY_ROWS]  # newest first
    except sqlite3.Error:
        return {"source": HISTORY_SOURCE, "error": "table iv_history not readable", "rows": []}
    finally:
        con.close()
    rows = [{"date": d, "atmIvPct": iv, "expiry": e, "dte": dte, "eventInExpiry": bool(ev), "asOf": a}
            for d, iv, e, dte, ev, a in got]
    return {"source": HISTORY_SOURCE, "unit": "percent", "count": len(rows), "rows": rows}


def run(args, ctx: Context) -> Result:
    symbols = _symbols(args)
    if getattr(args, "force_fallback", False):
        raise Unavailable(f"no backup source: {SOURCE} is the only option-chain source, so --force-fallback has nothing to use")
    state = etrade_bridge.token_state()
    if state != etrade_bridge.ACTIVE:
        raise Unavailable(f"E*TRADE token is {state}; this tool never logs in. Run woden-etrade login or renew, then retry")
    today = ctx.now().astimezone(output.NY).date()
    warnings: list[str] = []
    missing: list = []
    rows_out = []
    for symbol in symbols:
        left = ctx.deadline.remaining()
        if left < 5:
            missing.append({"symbol": symbol, "source": SOURCE, "reason": "command deadline; this and later symbols not read"})
            break
        reply = etrade_bridge.option_chains(symbol, args.expiries, args.max_dte, today, left - 2)
        if reply.status != "ok":
            missing.append({"symbol": symbol, "source": SOURCE, "reason": reply.reason})
        summaries, contracts = [], []
        for chain in reply.expiries:
            summary, rows = expiry_block(chain, today)
            summaries.append(summary)
            if not args.summary_only:
                contracts.extend(rows)
        total_contracts = len(contracts)
        if args.min_volume is not None:
            contracts = [r for r in contracts if (r["volume"] or 0) >= args.min_volume]
        if args.min_ratio is not None:
            contracts = [r for r in contracts if r["volOiRatio"] is not None and r["volOiRatio"] >= args.min_ratio]
        near = next((c.get("nearPrice") for c in reply.expiries if c.get("nearPrice") is not None), None)
        row = {
            "symbol": symbol,
            "source": SOURCE,
            "asOf": output.iso_ny(ctx.now()),
            "status": reply.status,
            "nearPrice": near,
            "requests": reply.requests,
            "expiries": summaries,
            "contractsRead": total_contracts,
            "contracts": contracts,
        }
        if args.iv_history_db:
            row["ivHistory"] = iv_history(args.iv_history_db, symbol)
        rows_out.append(row)
    if any(c.get("quoteType") not in (None, "REALTIME") for r in rows_out for c in r["expiries"]):
        warnings.append("some chains are not REALTIME (market closed or delayed); see expiries[].quoteType and chainTime")
    data = {
        "source": SOURCE,
        "fallback": None,
        "filters": {"expiries": args.expiries, "maxDte": args.max_dte, "minVolume": args.min_volume,
                    "minRatio": args.min_ratio, "summaryOnly": args.summary_only},
        "counts": {"symbols": len(rows_out), "contracts": sum(len(r["contracts"]) for r in rows_out),
                   "contractsRead": sum(r["contractsRead"] for r in rows_out)},
        "rows": rows_out,
    }
    return Result(data, warnings=warnings, missing=missing)
