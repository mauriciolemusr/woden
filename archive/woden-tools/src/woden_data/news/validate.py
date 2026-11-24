"""Live validation report for design 6.2 ("Live validation before done"). Tool only: the real run is MARKET-HOURS CHECK 11/24.

After each day, code builds the list of real events (SEC 8-K items on held and watchlist names, halts on those names)
and compares it with the alerts the watcher sent. The table:

| Check | Pass |
| Period | 2 full sessions or more, and the hours between them |
| Cases | 10 real material events or more |
| Speed | alert time minus first public time: median 3 minutes or less; each case 5 minutes or less |
| Misses | 0 missed top-tier events on a held or watchlist name |
| False alerts | 1 a day or fewer (an alert with no real event behind it; relay and market alerts go to a review list) |
| Any hour | 1 real event or more outside the session alerts in 5 minutes or less |
| Newsletter | built by the set time on each market day |
"""

from __future__ import annotations

import json
import statistics
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from . import futures
from .render import halt_code
from .tags import SEC_ITEM_TAGS, TIER1, is_luld

CT = ZoneInfo("America/Chicago")
MEDIAN_MAX_S = 180
EACH_MAX_S = 300
MIN_CASES = 10
MIN_SESSIONS = 2
FALSE_PER_DAY_MAX = 1.0
SUBMISSIONS = "https://data.sec.gov/submissions/CIK{cik:010d}.json"


def weekdays(start: date, end: date) -> list[date]:
    out, d = [], start
    while d <= end:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def day_bounds(start: date, end: date) -> tuple[float, float]:
    a = datetime(start.year, start.month, start.day, tzinfo=CT).timestamp()
    z = datetime(end.year, end.month, end.day, tzinfo=CT).timestamp() + 86400
    return a, z


def sec_events(fetcher, watch, start_ts: float, end_ts: float) -> tuple[list[dict], list[str]]:
    """Real events: 8-K filings with a material item on held and watchlist names (data.sec.gov submissions, acceptance time)."""
    events, failures = [], []
    for cik, sym in sorted(watch.cik.items(), key=lambda p: p[1]):
        try:
            rec = json.loads(fetcher.get_text(SUBMISSIONS.format(cik=cik)))["filings"]["recent"]
        except Exception:  # noqa: BLE001
            failures.append(f"MISSING: SEC submissions for {sym}")
            continue
        for i, form in enumerate(rec.get("form", [])):
            if form not in ("8-K", "8-K/A", "6-K"):
                continue
            try:
                t = datetime.fromisoformat(rec["acceptanceDateTime"][i].replace("Z", "+00:00")).timestamp()
            except (ValueError, KeyError, IndexError):
                continue
            if not start_ts <= t < end_ts:
                continue
            codes = [c for c in (rec.get("items", [""] * (i + 1))[i] or "").split(",") if c]
            tags = [SEC_ITEM_TAGS[c] for c in codes if c in SEC_ITEM_TAGS]
            if tags:
                events.append({"name": sym, "event": tags[0], "t": t, "kind": "sec", "ref": rec["accessionNumber"][i],
                               "items": codes, "tier1": any(x in TIER1 for x in tags)})
    return events, failures


def halt_events(store, watch, start_ts: float, end_ts: float) -> list[dict]:
    rows = store.db.execute(
        "SELECT * FROM items WHERE (tags LIKE '%halt%' OR tags LIKE '%luld%') AND published_at>=? AND published_at<? AND family='halt'", (start_ts, end_ts)).fetchall()
    out = []
    for r in rows:
        luld = "luld" in json.loads(r["tags"] or "[]") or is_luld({"code": halt_code(r["title"])})  # old rows hold the code in the title
        for t in json.loads(r["tickers"]):
            if watch.is_watched(t) and not (luld and t not in watch.held):  # a LULD pause alerts only for a held name
                out.append({"name": t, "event": "halt", "t": r["published_at"], "kind": "halt", "ref": r["key"], "items": [], "tier1": True})
    return out


def match(events: list[dict], alerts: list[dict]) -> list[dict]:
    rows, used = [], set()
    for ev in sorted(events, key=lambda e: e["t"]):
        best = None
        for a in alerts:
            if a["id"] in used or a["name"] != ev["name"]:
                continue
            if ev["t"] - 3600 <= a["sent_at"] <= ev["t"] + 6 * 3600:
                best = a
                break
        if best is None:
            rows.append({**ev, "alerted": False, "delay_s": None})
            continue
        used.add(best["id"])
        first_public = min(ev["t"], best["first_public"] or ev["t"])
        rows.append({**ev, "alerted": True, "delay_s": round(best["sent_at"] - first_public, 1), "alert_id": best["id"]})
    return rows


def evaluate(events: list[dict], alerts: list[dict], start: date, end: date, newsletter_built: dict[str, float | None],
             newsletter_by: str = "07:00") -> dict:
    rows = match(events, alerts)
    used = {r.get("alert_id") for r in rows}
    days = weekdays(start, end)
    matched = [r for r in rows if r["alerted"]]
    delays = [r["delay_s"] for r in matched]
    median = statistics.median(delays) if delays else None
    missed_top = [r for r in rows if not r["alerted"] and r["tier1"]]
    missed_other = [r for r in rows if not r["alerted"] and not r["tier1"]]
    unmatched = [a for a in alerts if a["id"] not in used]
    off_hours = [r for r in matched if not futures.in_session(r["t"])]
    hh, mm = (int(x) for x in newsletter_by.split(":"))
    late, absent = [], []
    for d in days:
        built = newsletter_built.get(d.isoformat())
        limit = datetime(d.year, d.month, d.day, hh, mm, tzinfo=CT).timestamp()
        if built is None:
            absent.append(d.isoformat())
        elif built > limit:
            late.append(d.isoformat())
    per_day = len(unmatched) / max(len(days), 1)
    checks = [
        ("Period", len(days) >= MIN_SESSIONS, f"{len(days)} market day(s) {start} to {end}; need {MIN_SESSIONS}"),
        ("Cases", len(rows) >= MIN_CASES, f"{len(rows)} real event(s); need {MIN_CASES}"),
        ("Speed median", median is not None and median <= MEDIAN_MAX_S,
         f"median {median if median is not None else 'MISSING'} s; limit {MEDIAN_MAX_S}"),
        ("Speed each", bool(delays) and max(delays) <= EACH_MAX_S, f"max {max(delays) if delays else 'MISSING'} s; limit {EACH_MAX_S}"),
        ("Misses", not missed_top, f"{len(missed_top)} missed top-tier event(s); {len(missed_other)} other missed"),
        ("False alerts", per_day <= FALSE_PER_DAY_MAX, f"{len(unmatched)} alert(s) with no real event, {per_day:.1f} a day; review list below"),
        ("Any hour", any(r["delay_s"] <= EACH_MAX_S for r in off_hours), f"{len(off_hours)} event(s) outside the session alerted"),
        ("Newsletter", not late and not absent, f"built by {newsletter_by}: late {late or 'none'}, absent {absent or 'none'}"),
    ]
    return {
        "from": start.isoformat(), "to": end.isoformat(), "marketDays": len(days),
        "pass": all(ok for _n, ok, _t in checks) and len(rows) > 0,
        "table": [{"check": n, "pass": ok, "detail": t} for n, ok, t in checks],
        "events": [{**r, "t": datetime.fromtimestamp(r["t"], timezone.utc).astimezone(CT).isoformat(timespec="seconds")} for r in rows],
        "reviewAlerts": [{"id": a["id"], "name": a["name"], "event": a["event"], "text": (a["text"] or "").splitlines()[0]} for a in unmatched],
        "note": "Real events here come from SEC 8-K items and halts on held and watchlist names. Price shocks on his names are not "
                "listed (they need the session tape). The real run is MARKET-HOURS CHECK 11/24.",
    }
