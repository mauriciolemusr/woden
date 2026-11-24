"""Broker transactions -> fill rows and cash flows. Pure functions plus two small store helpers.

Input is the `transactions` list of `woden-etrade transactions` (E*TRADE JSON). Dates are the New York date of the fill.
Buy = `Bought`, `Bought To Open`. Sell = `Sold`, `Sold To Close`, `Option Expired` (price 0). Short-side types
(`Sold To Open`, `Sold Short`, `Bought To Close`, `Bought To Cover`) are returned in `unsupported`: the account is a cash
account with long options only, so these should not appear.
"""

import re
import sqlite3
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
BUY_TYPES = {"bought", "bought to open"}
SELL_TYPES = {"sold", "sold to close"}
EXPIRE_TYPES = {"option expired", "expired"}
UNSUPPORTED_TYPES = {"sold to open", "sold short", "bought to close", "bought to cover", "option assigned", "option exercised"}
FLOW_WORDS = ("transfer", "deposit", "withdraw", "wire", "ach")
OPTION_MULT = 100
_OPT_CONTRACT = re.compile(r"^(?P<sym>[A-Z0-9.]+) (?P<exp>\d{4}-\d{2}-\d{2}) (?P<strike>[\d.]+)(?P<cp>[CP])$")
_OSI = re.compile(r"^(?P<sym>[A-Z0-9.]+?)-*(?P<yy>\d{2})(?P<mm>\d{2})(?P<dd>\d{2})(?P<cp>[CP])(?P<strike>\d{8})$")


def ny_date(ms) -> str:
    return datetime.fromtimestamp(float(ms) / 1000.0, timezone.utc).astimezone(NY).date().isoformat()


def option_key(symbol: str, expiry: str, right: str, strike: float) -> str:
    return f"{symbol} {expiry} {right[0].upper()} {float(strike):g}"


def parse_option_key(ikey: str) -> dict | None:
    """'GME 2027-01-15 C 30' -> {symbol, expiry, right, strike}. Other keys (shares, spreads) give None."""
    parts = ikey.split(" ")
    if len(parts) == 4 and parts[2] in ("C", "P") and re.fullmatch(r"\d{4}-\d{2}-\d{2}", parts[1]):
        return {"symbol": parts[0], "expiry": parts[1], "right": parts[2], "strike": float(parts[3])}
    return None


def key_from_osi(osi: str) -> str | None:
    m = _OSI.match(osi or "")
    if not m:
        return None
    return option_key(m["sym"], f"20{m['yy']}-{m['mm']}-{m['dd']}", m["cp"], int(m["strike"]) / 1000.0)


def key_from_history_contract(contract: str) -> tuple[str, str, str] | None:
    """'CVX 2026-10-23 220C' -> (ikey, symbol, kind). A straddle or other text keeps its own text as the key."""
    m = _OPT_CONTRACT.match(contract.strip())
    if m:
        return option_key(m["sym"], m["exp"], m["cp"], float(m["strike"])), m["sym"], "OPTN"
    sym = contract.strip().split(" ")[0].upper()
    return contract.strip(), sym, "SPREAD"


def _num(value, default=0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def parse_transactions(transactions: list[dict]) -> tuple[list[dict], list[dict], list[str]]:
    """Return (fills, flows, notes). `notes` lists skipped or unsupported rows (ids only, no account numbers)."""
    fills: list[dict] = []
    flows: list[dict] = []
    notes: list[str] = []
    for t in transactions:
        kind_text = str(t.get("transactionType") or "").strip().lower()
        txn_id = str(t.get("transactionId"))
        brokerage = t.get("brokerage") if isinstance(t.get("brokerage"), dict) else {}
        product = brokerage.get("product") if isinstance(brokerage.get("product"), dict) else {}
        ms = t.get("transactionDate")
        if ms is None:
            notes.append(f"txn {txn_id}: no date, skipped")
            continue
        date = ny_date(ms)
        amount = _num(t.get("amount"))
        if kind_text in BUY_TYPES or kind_text in SELL_TYPES or kind_text in EXPIRE_TYPES:
            sec = str(product.get("securityType") or "").upper()
            symbol = str(product.get("symbol") or "").upper()
            if not symbol or sec not in ("EQ", "OPTN"):
                notes.append(f"txn {txn_id}: {kind_text} with security type {sec or 'none'}, skipped")
                continue
            if sec == "OPTN":
                right = str(product.get("callPut") or "")[:1].upper()
                try:
                    expiry = f"20{int(product['expiryYear']) % 100:02d}-{int(product['expiryMonth']):02d}-{int(product['expiryDay']):02d}"
                    ikey = option_key(symbol, expiry, right, float(product["strikePrice"]))
                except (KeyError, TypeError, ValueError):
                    notes.append(f"txn {txn_id}: option without contract fields, skipped")
                    continue
            else:
                ikey = symbol
            action = "buy" if kind_text in BUY_TYPES else "sell"
            qty = abs(_num(brokerage.get("quantity")))
            price = 0.0 if kind_text in EXPIRE_TYPES else _num(brokerage.get("price"), None)
            fills.append(
                {
                    "txn_id": txn_id, "date": date, "ts": int(ms), "symbol": symbol, "kind": sec, "ikey": ikey,
                    "action": action, "qty": qty, "price": price, "fee": _num(brokerage.get("fee")), "amount": amount,
                    "mult": OPTION_MULT if sec == "OPTN" else 1, "origin": "broker", "descr": str(t.get("description") or "")[:80],
                }
            )
        elif kind_text in UNSUPPORTED_TYPES:
            notes.append(f"txn {txn_id}: {kind_text} is not supported in a long-only cash account, skipped")
        elif amount and any(w in kind_text for w in FLOW_WORDS) and not product.get("symbol"):
            flows.append({"txn_id": txn_id, "date": date, "amount": amount, "origin": "broker", "descr": str(t.get("description") or "")[:40]})
    return fills, flows, notes


def store_fills(conn: sqlite3.Connection, fills: list[dict], flows: list[dict]) -> tuple[int, int]:
    """Insert new rows only (the transaction id is the key). Return (new fills, new flows)."""
    new_f = new_c = 0
    for f in fills:
        cur = conn.execute(
            "INSERT OR IGNORE INTO fills(txn_id,date,ts,symbol,kind,ikey,action,qty,price,fee,amount,mult,origin,descr) "
            "VALUES(:txn_id,:date,:ts,:symbol,:kind,:ikey,:action,:qty,:price,:fee,:amount,:mult,:origin,:descr)", f)
        new_f += cur.rowcount
    for c in flows:
        cur = conn.execute("INSERT OR IGNORE INTO flows(txn_id,date,amount,origin,descr) VALUES(:txn_id,:date,:amount,:origin,:descr)", c)
        new_c += cur.rowcount
    return new_f, new_c
