"""The board (`state/watch_board.json`), the 3 board checks, the 14:45 close check and the trigger grades (design 2.4, 2.7).

The board is rebuilt from the table `triggers` each time, so the file and the table never disagree.
Score inputs that other lanes own (market read, RS63, sector rank, driver, catalyst, 2-year line) are listed under `notScored`.
"""

import datetime as dt
import json
import os
from statistics import mean

from . import rules, schedule, store

CHECK_SLOTS = ("09:05", "11:30", "14:20")
NOT_SCORED = ["side fits the market read (lane L6)", "RS63 (lane L8)", "sector rank (lane L6)", "driver trend (lane L2)",
              "catalyst date (lane L8)", "2-year line (lane L8)", "second setup / options flow / insider (lane L8)"]


def write_json_atomic(path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".tmp{os.getpid()}")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def _minutes_between(a: str, b: str) -> float:
    return abs((dt.datetime.fromisoformat(a) - dt.datetime.fromisoformat(b)).total_seconds()) / 60


def _direction(trigs: list[dict]) -> str:
    votes = {"up": 0, "down": 0}
    for t in trigs:
        if t["direction"] in votes:
            votes[t["direction"]] += 2 if t["strong"] else 1
    if votes["up"] == votes["down"]:
        return "none"
    return "up" if votes["up"] > votes["down"] else "down"


def confirmed(trigs: list[dict]) -> bool:
    """2 triggers in the same direction inside 30 minutes, or the move held at the close check."""
    if any(t["close_held"] for t in trigs):
        return True
    for i, a in enumerate(trigs):
        for b in trigs[i + 1 :]:
            if a["direction"] == b["direction"] != "none" and a["type"] != b["type"] and _minutes_between(a["ts_ct"], b["ts_ct"]) <= rules.COMBO_MINUTES:
                return True
    return False


def score(entry: dict, trigs: list[dict], tick: dict | None, base: dict | None) -> dict:
    """Partial rank score of section 2.7: only the inputs this lane can compute."""
    pts: dict[str, int] = {}
    if confirmed(trigs):
        pts["confirmed today"] = 2
    if entry["watchlist"] or entry["held"]:
        pts["watchlist or held"] = 1
    last, sma20, atr = (tick or {}).get("last"), (base or {}).get("sma20"), (base or {}).get("atr")
    if last is not None and sma20 and atr:
        stretch = (last - sma20) / atr
        entry["stretch"] = round(stretch, 2)
        if -1.5 <= stretch <= 1.5:
            pts["location"] = 1
        elif (stretch > 3 and entry["direction"] == "up") or (stretch < -3 and entry["direction"] == "down"):
            pts["chase"] = -2
    return {"score": sum(pts.values()), "scoreInputs": pts}


def build(conn, day: str, universe, base: dict[str, dict], now_ct: dt.datetime) -> dict:
    """The board of `day`: one entry per name with a trigger, ranked."""
    trigs_by: dict[str, list[dict]] = {}
    for t in store.triggers_of_day(conn, day):
        if t["action"] != "suppressed":
            trigs_by.setdefault(t["symbol"], []).append(t)
    last_ticks = {}
    for sym in trigs_by:
        rows = [dict(r) for r in conn.execute("SELECT * FROM watch_ticks WHERE day=? AND symbol=? AND last IS NOT NULL", (day, sym))]
        last_ticks[sym] = max(rows, key=lambda r: r["slot"]) if rows else None
    entries = []
    for sym, trigs in trigs_by.items():
        entry = {
            "symbol": sym, "direction": _direction(trigs), "watchlist": sym in (universe.watchlist if universe else []),
            "held": sym in (universe.held if universe else []), "state": "analysis" if any(t["action"] == "analysis" for t in trigs) else "board",
            "strongCount": sum(1 for t in trigs if t["strong"]),
            "heldMove": None if all(t["close_held"] is None for t in trigs) else any(t["close_held"] for t in trigs),
            "triggers": [{"type": t["type"], "level": t["level_key"], "direction": t["direction"], "strong": bool(t["strong"]), "price": t["price"],
                          "slot": t["slot"], "ts": t["ts_ct"], "action": t["action"], "summary": t["summary"]} for t in trigs],
            "last": (last_ticks[sym] or {}).get("last"), "asOf": (last_ticks[sym] or {}).get("as_of"), "source": rules.SOURCE,
        }
        entry.update(score(entry, trigs, last_ticks[sym], base.get(sym)))
        entries.append(entry)
    entries.sort(key=lambda e: (-e["score"], -e["strongCount"], e["symbol"]))
    checks = [{"slot": r["slot"], "ts": r["ts_ct"], "entries": r["entries"]} for r in conn.execute("SELECT * FROM board_checks WHERE day=?", (day,))]
    return {"v": 1, "day": day, "asOf": now_ct.isoformat(timespec="seconds"), "source": "watch-sweep", "entries": entries,
            "checks": checks, "checkSlots": list(CHECK_SLOTS), "notScored": NOT_SCORED}


def refresh(conn, day, universe, base, now_ct, path=None) -> dict:
    board = build(conn, day, universe, base, now_ct)
    write_json_atomic(path or rules.board_path(), board)
    return board


def nearest_check_slot(now_ct: dt.datetime, tolerance: int = 20) -> str | None:
    here = now_ct.hour * 60 + now_ct.minute
    best = min(CHECK_SLOTS, key=lambda s: abs(schedule.minutes(s) - here))
    return best if abs(schedule.minutes(best) - here) <= tolerance else None


def check(conn, day: str, slot: str, universe, base, now_ct, path=None) -> dict:
    """One board check: rank the board, record the check, say which entries are new since the last check."""
    prev = max(conn.execute("SELECT id, ts_ct FROM board_checks WHERE day=?", (day,)).fetchall(), key=lambda r: r["id"], default=None)
    board = build(conn, day, universe, base, now_ct)
    for e in board["entries"]:
        e["newSinceLastCheck"] = prev is None or any(t["ts"] > prev["ts_ct"] for t in e["triggers"])
    conn.execute("INSERT INTO board_checks(day, slot, ts_ct, entries, names) VALUES (?,?,?,?,?)",
                 (day, slot, now_ct.isoformat(timespec="seconds"), len(board["entries"]), json.dumps([e["symbol"] for e in board["entries"]])))
    conn.commit()
    board["checks"].append({"slot": slot, "ts": now_ct.isoformat(timespec="seconds"), "entries": len(board["entries"])})
    board["thisCheck"] = slot
    write_json_atomic(path or rules.board_path(), board)
    return board


def close_check(conn, day: str, slot: str) -> list[dict]:
    """14:45: for each name with a directional trigger today, record if the move held (up: range position 0.75 or more; down: 0.25 or less)."""
    out = []
    for t in store.triggers_of_day(conn, day):
        if t["direction"] not in ("up", "down") or t["close_held"] is not None or t["action"] == "suppressed":
            continue
        tick = store.tick(conn, day, slot, t["symbol"])
        pos = (tick or {}).get("range_pos")
        if pos is None:
            continue
        held = pos >= rules.HELD_MOVE_UP if t["direction"] == "up" else pos <= rules.HELD_MOVE_DOWN
        conn.execute("UPDATE triggers SET close_held=? WHERE id=?", (1 if held else 0, t["id"]))
        out.append({"symbol": t["symbol"], "type": t["type"], "direction": t["direction"], "rangePos": round(pos, 2), "held": held})
    conn.commit()
    return out


def _signed(close, price, direction):
    if close is None or not price or direction not in ("up", "down"):
        return None
    r = (close / price - 1) * 100
    return round(r if direction == "up" else -r, 3)


def grade(conn, day: str) -> dict:
    """Grade triggers: at the close print of their day, and 1 and 5 sessions later. A grade is the signed % move from the trigger price."""
    closes = {}  # (day, symbol) -> close print
    close_days = sorted(r["day"] for r in conn.execute("SELECT DISTINCT day FROM watch_ticks WHERE slot IN ('15:05','12:05') AND session='regular'"))
    for r in conn.execute("SELECT day, symbol, last FROM watch_ticks WHERE slot IN ('15:05','12:05') AND session='regular' AND last IS NOT NULL"):
        closes[(r["day"], r["symbol"])] = r["last"]
    done = {"close": 0, "1s": 0, "5s": 0}
    for t in conn.execute("SELECT * FROM triggers WHERE grade_close IS NULL OR grade_1s IS NULL OR grade_5s IS NULL").fetchall():
        idx = close_days.index(t["day"]) if t["day"] in close_days else None
        for col, key, off in (("grade_close", "close", 0), ("grade_1s", "1s", 1), ("grade_5s", "5s", 5)):
            if t[col] is not None or idx is None or idx + off >= len(close_days):
                continue
            g = _signed(closes.get((close_days[idx + off], t["symbol"])), t["price"], t["direction"])
            if g is not None:
                conn.execute(f"UPDATE triggers SET {col}=? WHERE id=?", (g, t["id"]))
                done[key] += 1
    conn.commit()
    return {"graded": done, "byType": grade_table(conn)}


def grade_table(conn) -> dict:
    """Per trigger type: count, and the mean grade and win rate at the close, 1 session and 5 sessions."""
    out = {}
    for typ in rules.TRIGGER_TYPES:
        rows = conn.execute("SELECT grade_close, grade_1s, grade_5s FROM triggers WHERE type=?", (typ,)).fetchall()
        if not rows:
            continue
        entry = {"count": len(rows)}
        for col in ("grade_close", "grade_1s", "grade_5s"):
            vals = [r[col] for r in rows if r[col] is not None]
            entry[col] = {"n": len(vals), "mean": round(mean(vals), 3) if vals else "MISSING", "win": round(sum(v > 0 for v in vals) / len(vals), 2) if vals else "MISSING"}
        out[typ] = entry
    return out
