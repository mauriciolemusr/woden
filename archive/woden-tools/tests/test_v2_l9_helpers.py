"""Shared builders for the v2-L9 tests: broker transactions, a fake woden.db, fake daily bars. Offline, fake values only."""

import sqlite3
from datetime import date, datetime, timedelta, timezone

from woden_data.ledger import db
from woden_data.ledger.prices import Closes

AFTER_CLOSE = datetime(2026, 12, 31, 22, 0, tzinfo=timezone.utc)  # every fake bar is a finished session


def ms(day: str, hour_utc: int = 15) -> int:
    y, m, d = (int(x) for x in day.split("-"))
    return int(datetime(y, m, d, hour_utc, tzinfo=timezone.utc).timestamp() * 1000)


def stock_tx(txn, day, kind, qty, price, symbol="GME", fee=0.0):
    sign = -1 if kind == "Bought" else 1
    return {"transactionId": txn, "transactionDate": ms(day), "amount": round(sign * qty * price - fee, 2),
            "description": f"{symbol} TEST", "transactionType": kind,
            "brokerage": {"product": {"symbol": symbol, "securityType": "EQ"}, "quantity": qty if kind == "Bought" else -qty, "price": price, "fee": fee}}


def opt_tx(txn, day, kind, qty, price, symbol="GME", cp="CALL", strike=30.0, exp=(27, 1, 15), fee=0.5):
    buy = kind == "Bought To Open"
    amount = round((-1 if buy else 1) * qty * price * 100 - fee, 2)
    return {"transactionId": txn, "transactionDate": ms(day), "amount": amount, "description": f"{cp} {symbol} TEST", "transactionType": kind,
            "brokerage": {"product": {"symbol": symbol, "securityType": "OPTN", "callPut": cp, "expiryYear": exp[0], "expiryMonth": exp[1],
                                      "expiryDay": exp[2], "strikePrice": strike},
                          "quantity": qty if buy else -qty, "price": price, "fee": fee}}


def ach_tx(txn, day, amount):
    return {"transactionId": txn, "transactionDate": ms(day), "amount": amount, "description": "ACH DEPOSIT", "transactionType": "Online Transfer",
            "brokerage": {"product": {}, "quantity": 0, "price": 0, "fee": 0}}


def weekdays_from(start: str, count: int) -> list[str]:
    day, out = date.fromisoformat(start), []
    while len(out) < count:
        if day.weekday() < 5:
            out.append(day.isoformat())
        day += timedelta(days=1)
    return out


def bars_of(start: str, closes: list[float]) -> list[dict]:
    return [{"date": d, "open": c, "high": c + 1, "low": c - 1, "close": c} for d, c in zip(weekdays_from(start, len(closes)), closes)]


def closes_of(table: dict[str, list[dict]]) -> Closes:
    def loader(symbol):
        if symbol not in table:
            raise KeyError(symbol)
        return table[symbol]

    return Closes(loader, now=AFTER_CLOSE)


def new_db(tmp_path):
    return db.connect(tmp_path / "ledger.sqlite")


HIST_TRADES = [  # the 7 trades of woden.db (id, contract, entry, entry px, exit, exit px, pnl)
    (1, "CVX 2026-10-23 220C", "2026-10-12", 1.94, "2026-10-14", 3.71, 177.0),
    (2, "WM 2026-11-20 230C", "2026-10-16", 5.3, "2026-10-22", 10.4, 510.0),
    (3, "GM 2026-10-23 83 straddle", "2026-10-19", 4.83, "2026-10-20", 4.68, -15.0),
    (4, "EQNR 2026-11-20 50C", "2026-10-26", 1.45, "2026-10-28", 0.9, -55.0),
    (5, "PLTR 2026-11-20 210C", "2026-10-21", 9.05, "2026-10-28", 7.15, -190.0),
    (6, "AMZN 2026-11-20 257.5C", "2026-10-26", 8.7, "2026-10-30", 1.12, -758.0),
    (7, "MSTR 2026-10-30 142C", "2026-10-29", 3.5, "2026-10-30", 0.06, -344.0),
]


def make_woden_db(path) -> str:
    conn = sqlite3.connect(path)
    conn.executescript(
        "CREATE TABLE trades(id INTEGER PRIMARY KEY, sym TEXT, side TEXT, contract TEXT, qty INTEGER, entry_date TEXT, entry_px REAL,"
        " exit_date TEXT, exit_px REAL, pnl REAL, pnl_pct REAL, status TEXT);"
        "CREATE TABLE plays(id INTEGER PRIMARY KEY, date TEXT, presented_at TEXT, sym TEXT, side TEXT, setup TEXT, play_type TEXT, contract TEXT,"
        " conviction TEXT, verdict TEXT, reason TEXT, stock_px REAL);"
        "CREATE TABLE account_marks(date TEXT PRIMARY KEY, value REAL, net_flow REAL, source TEXT, as_of TEXT);")
    for i, contract, ed, ep, xd, xp, pnl in HIST_TRADES:
        conn.execute("INSERT INTO trades VALUES(?,?,?,?,1,?,?,?,?,?,0,'closed')", (i, contract.split()[0], "CALL", contract, ed, ep, xd, xp, pnl))
    conn.execute("INSERT INTO plays VALUES(1,'2026-10-26',NULL,'AMZN','CALL','runup','runup','AMZN 2026-11-20 257.5C','medium','PLAY','dip entry',230.0)")
    conn.execute("INSERT INTO plays VALUES(2,'2026-10-27',NULL,'HOOD','PUT',NULL,NULL,NULL,'low','PRESENTED','fade',100.0)")
    conn.execute("INSERT INTO plays VALUES(3,'2026-10-27',NULL,'XYZ','CALL',NULL,NULL,NULL,'low','DROP','no',50.0)")
    conn.execute("INSERT INTO account_marks VALUES('2026-11-05',2667.21,0,'woden-etrade balance','2026-11-05T17:00:00-06:00')")
    conn.commit()
    conn.close()
    return str(path)
