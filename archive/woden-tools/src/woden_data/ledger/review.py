"""The weekly review tables (design part 5). Code computes the tables. Woden writes at most 3 lessons.

Sections: score (account vs SPY), record (wins vs losses; real trades first, paper calls apart), calls (each call of the
week and each open call), market_read (L6 store: MISSING until it exists), by_setup / by_bucket / by_side (with counts),
cut_review (each exit 5, 10 and 20 sessions later), lessons.
Real trades with `not_held` status (stale rows) are left out. Pre-rebuild paper calls show only with `include_history`.
"""

import sqlite3
from datetime import date, timedelta

from . import MISSING, shadow
from .calls import SIDES, paper_result
from .exits import FOLLOW_SESSIONS, exit_rows
from .prices import Closes

MAX_LESSONS_PER_WEEK = 3


def week_label(day: str) -> str:
    iso = date.fromisoformat(day).isocalendar()
    return f"{iso[0]}-W{iso[1]:02d}"


def stats(values: list[float]) -> dict:
    wins = [v for v in values if v > 0]
    losses = [v for v in values if v < 0]
    n = len(values)
    avg_win = round(sum(wins) / len(wins), 2) if wins else MISSING
    avg_loss = round(sum(losses) / len(losses), 2) if losses else MISSING
    payoff = round(avg_win / abs(avg_loss), 2) if wins and losses else MISSING
    return {"n": n, "wins": len(wins), "losses": len(losses), "win_rate_pct": round(len(wins) / n * 100, 1) if n else MISSING,
            "avg_win": avg_win, "avg_loss": avg_loss, "payoff": payoff, "total": round(sum(values), 2)}


def _group(rows: list[tuple[str, float]]) -> list[dict]:
    groups: dict[str, list[float]] = {}
    for key, value in rows:
        groups.setdefault(key or "(none)", []).append(value)
    return [dict(key=k, **stats(v)) for k, v in sorted(groups.items())]


def score_section(conn: sqlite3.Connection, spy: Closes, end: str | None) -> dict:
    marks = sorted((r["date"], r["value"]) for r in conn.execute("SELECT date, value FROM account_marks"))
    flows = sorted((r["date"], r["amount"]) for r in conn.execute("SELECT date, amount FROM flows"))
    spans = shadow.periods(marks, end)
    if not spans:
        return {"status": MISSING, "why": "fewer than 2 account marks"}
    out: dict = {"status": "ok", "warnings": shadow.mark_warnings(marks, flows)}
    for name, (base, last) in spans.items():
        out[name] = shadow.compute(marks, flows, spy, base, last)
    return out


def record_section(conn: sqlite3.Connection, start: str, end: str) -> dict:
    closed = sorted(conn.execute("SELECT * FROM trades WHERE status = 'closed' AND pnl_known = 1").fetchall(), key=lambda t: (t["exit_date"], t["id"]))
    in_week = [t for t in closed if start < t["exit_date"] <= end]
    open_rows = sorted(conn.execute("SELECT * FROM trades WHERE status = 'open'").fetchall(), key=lambda t: (t["entry_date"] or "", t["id"]))
    unknown = conn.execute("SELECT COUNT(*) FROM trades WHERE status = 'closed' AND pnl_known = 0").fetchone()[0]
    opens = []
    for t in open_rows:
        gain = None if t["mark_value"] is None or t["cost"] is None else round(t["mark_value"] - t["cost"], 2)
        opens.append({"trade_id": t["id"], "ikey": t["ikey"], "qty": t["qty_open"], "cost": t["cost"], "value": t["mark_value"] if t["mark_value"] is not None else MISSING,
                      "unrealized": gain if gain is not None else MISSING, "asof": t["mark_asof"] or MISSING, "source": t["mark_source"] or MISSING})
    return {
        "week": stats([t["pnl"] for t in in_week]), "all_closed": stats([t["pnl"] for t in closed]),
        "closed_this_week": [{"trade_id": t["id"], "ikey": t["ikey"], "entry": t["entry_date"], "exit": t["exit_date"], "pnl": t["pnl"],
                              "pnl_pct": t["pnl_pct"], "origin": t["origin"]} for t in in_week],
        "open": opens, "closed_without_pnl": unknown,
        "note": "P&L = broker proceeds minus cost, net of fees. Trades with no known buy are counted in closed_without_pnl, not as 0.",
    }


def _paper(conn: sqlite3.Connection, prices: Closes, include_history: bool) -> list[dict]:
    rows = []
    for c in sorted(conn.execute("SELECT * FROM calls WHERE taken = 0").fetchall(), key=lambda r: (r["made_date"], r["id"])):
        call = dict(c)
        if call["origin"] == "pre-rebuild" and not include_history:
            continue
        res = paper_result(call, prices)
        rows.append({"call_id": call["id"], "symbol": call["symbol"], "side": call["side"], "vehicle": call["vehicle"], "made": call["made_date"],
                     "setup": call["setup"], "bucket": call["bucket"], "origin": call["origin"], **res})
    return rows


def calls_section(conn: sqlite3.Connection, prices: Closes, start: str, end: str, include_history: bool) -> dict:
    paper = _paper(conn, prices, include_history)
    taken = []
    taken_rows = conn.execute("SELECT c.*, t.status AS t_status, t.pnl AS t_pnl, t.pnl_pct AS t_pct, t.cost AS t_cost, t.mark_value AS t_value, t.id AS t_id "
                              "FROM calls c JOIN trades t ON t.id = c.trade_id WHERE c.taken = 1").fetchall()
    for c in sorted(taken_rows, key=lambda r: (r["made_date"], r["id"])):
        if c["origin"] == "pre-rebuild" and not include_history and not (start < c["made_date"] <= end):
            continue
        if c["t_status"] == "not_held":
            continue
        closed = c["t_status"] == "closed"
        last = prices.last(c["symbol"])
        taken.append({
            "call_id": c["id"], "symbol": c["symbol"], "side": c["side"], "vehicle": c["vehicle"], "made": c["made_date"], "trade_id": c["t_id"],
            "entry_px": c["entry_px"] if c["entry_px"] is not None else MISSING, "target": c["target"] if c["target"] is not None else MISSING,
            "cut": c["cut"] if c["cut"] is not None else MISSING,
            "stock_now": last["close"] if last else MISSING, "stock_asof": last["date"] if last else MISSING,
            "result": "closed" if closed else "open", "dollars": c["t_pnl"] if closed and c["t_pnl"] is not None else
            (round(c["t_value"] - c["t_cost"], 2) if not closed and c["t_value"] is not None and c["t_cost"] is not None else MISSING),
            "pct": c["t_pct"] if closed and c["t_pct"] is not None else MISSING,
            "basis": "real trade (option result)" if c["vehicle"] == "option" else "real trade",
        })
    in_scope = lambda r: (start < r["made"] <= end) or r.get("status", r.get("result")) == "open"  # noqa: E731
    return {"taken": [r for r in taken if in_scope(r)], "paper": [r for r in paper if in_scope(r)],
            "paper_stats": stats([r["pct"] for r in paper if isinstance(r.get("pct"), (int, float))]),
            "paper_note": "Untaken calls = paper trades, scored on the stock price (high/low walk to the cut level or target). Percent is the stock move in the call's direction."}


def by_section(conn: sqlite3.Connection, prices: Closes, include_history: bool) -> dict:
    real = {"setup": [], "bucket": [], "side": []}
    for t in conn.execute("SELECT t.pnl, c.setup, c.bucket, t.direction FROM trades t LEFT JOIN calls c ON c.id = t.call_id "
                          "WHERE t.status = 'closed' AND t.pnl_known = 1").fetchall():
        real["setup"].append((t["setup"], t["pnl"]))
        real["bucket"].append((t["bucket"], t["pnl"]))
        real["side"].append(({1: "up", -1: "down", 0: "spread"}[t["direction"]], t["pnl"]))  # up AND down plays, one name for each
    paper = {"setup": [], "bucket": [], "side": []}
    for r in _paper(conn, prices, include_history):
        if isinstance(r.get("pct"), (int, float)):
            paper["setup"].append((r["setup"], r["pct"]))
            paper["bucket"].append((r["bucket"], r["pct"]))
            paper["side"].append(("down" if r["side"] == "put" else "up", r["pct"]))
    return {f"by_{k}": {"real_dollars": _group(real[k]), "paper_pct": _group(paper[k])} for k in real}


def cut_section(conn: sqlite3.Connection) -> dict:
    rows = exit_rows(conn)
    total: dict[str, dict] = {}
    for r in rows:
        for n, f in r["follow"].items():
            if f.get("status") != "done" or f["verdict"] == MISSING:
                continue
            bucket = total.setdefault(n, {})
            cell = bucket.setdefault(f["verdict"], {"count": 0, "dollars": 0.0, "options_without_dollars": 0})
            cell["count"] += 1
            if isinstance(f["dollars"], (int, float)):
                cell["dollars"] = round(cell["dollars"] + f["dollars"], 2)
            else:
                cell["options_without_dollars"] += 1
    unknown = sum(1 for r in rows if r["reason"] == "unknown" and r["exit_kind"] != "held_past_cut")
    return {"exits": rows, "by_sessions": total, "reason_unknown": unknown,
            "note": "saved = the stock went the wrong way after the cut. missed = it came back to the entry or the target. Dollars are exact for shares. An option row has dollars only when its delta is stored (ledger exit-set --delta); otherwise it counts in options_without_dollars."}


def lessons_section(conn: sqlite3.Connection, week: str) -> dict:
    rows = sorted((dict(r) for r in conn.execute("SELECT id, week, text, plays, created_at FROM lessons WHERE week = ?", (week,))), key=lambda r: r["id"])
    return {"week": week, "lessons": rows, "max_per_week": MAX_LESSONS_PER_WEEK}


def add_lesson(conn: sqlite3.Connection, week: str, text: str, plays: str | None, created_at: str) -> int:
    n = conn.execute("SELECT COUNT(*) FROM lessons WHERE week = ?", (week,)).fetchone()[0]
    if n >= MAX_LESSONS_PER_WEEK:
        raise ValueError(f"{week} has {n} lessons already (the limit is {MAX_LESSONS_PER_WEEK} a week)")
    return conn.execute("INSERT INTO lessons(week,text,plays,created_at) VALUES(?,?,?,?)", (week, text, plays, created_at)).lastrowid


def symbols_needed(conn: sqlite3.Connection) -> list[str]:
    syms = {r[0] for r in conn.execute("SELECT symbol FROM calls")}
    syms |= {r[0] for r in conn.execute("SELECT symbol FROM trades WHERE status != 'not_held'")}
    return sorted(syms)


def build(conn: sqlite3.Connection, prices: Closes, end: str, include_history: bool = False) -> dict:
    start = (date.fromisoformat(end) - timedelta(days=7)).isoformat()
    review = {
        "end": end, "window_start": start,
        "score": score_section(conn, prices, end),
        "record": record_section(conn, start, end),
        "calls": calls_section(conn, prices, start, end, include_history),
        "market_read": {"status": MISSING, "why": "the daily market-read store (lane L6) is not built yet; direction vs SPY at 5 and 10 sessions cannot be scored"},
        **by_section(conn, prices, include_history),
        "cut_review": cut_section(conn),
        "lessons": lessons_section(conn, week_label(end)),
    }
    if prices.failed:
        review["bars_failed"] = dict(prices.failed)
    return review


def render_text(review: dict) -> str:
    """A short plain-text version for a scheduled message. The tables stay in the JSON."""
    lines = [f"Weekly review to {review['end']}"]
    score = review["score"]
    if score.get("status") == "ok":
        for name in ("week", "month", "since_start"):
            if name in score and score[name].get("status") == "ok":
                lines.append(f"{name.replace('_', ' ').title()}: {score[name]['line']}")
    else:
        lines.append(f"Score: MISSING ({score.get('why')})")
    rec = review["record"]["week"]
    lines.append(f"Real trades closed this week: {rec['n']} ({rec['wins']} wins, {rec['losses']} losses), total ${rec['total']:+,.2f}"
                 if rec["n"] else "Real trades closed this week: none")
    allr = review["record"]["all_closed"]
    lines.append(f"All closed real trades: {allr['n']}, win rate {allr['win_rate_pct']}%, total ${allr['total']:+,.2f}")
    ps = review["calls"]["paper_stats"]
    lines.append(f"Untaken calls scored on paper: {ps['n']} ({ps['wins']} up, {ps['losses']} down)")
    for n, cell in sorted(review["cut_review"]["by_sessions"].items(), key=lambda kv: int(kv[0])):
        parts = ", ".join(f"{v} {c['count']} (${c['dollars']:,.2f}" + (f", {c['options_without_dollars']} option(s) with no dollars" if c["options_without_dollars"] else "") + ")"
                          for v, c in sorted(cell.items()))
        lines.append(f"Exits {n} sessions later: {parts}")
    if review["lessons"]["lessons"]:
        lines += [f"Lesson {i}: {l['text']}" for i, l in enumerate(review["lessons"]["lessons"], 1)]
    return "\n".join(lines)
