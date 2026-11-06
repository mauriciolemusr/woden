"""`calendar [--write]`: one calendar for Woden. Merges the economic calendar, the IPO watch and earnings dates.

Without `--write` it is a dry run: it prints the lines it would add and writes nothing.
With `--write` it:
- writes `workspace/state/calendar.json` (the next `--days` days; each row has `event_id`, `source`, `asOf`);
- creates `workspace/state/ipo_watch.json` when missing;
- appends dated items to `workspace/actions/<date>.md`. APPEND ONLY. A line ends with `<!-- cal:EVENT_ID -->`,
  and an event id found in any actions file is never added again. A file is copied to `<name>.bak-<today>` the
  first time it is touched in a day. A line that is already in a file is never edited or deleted.

Earnings dates cover held names (`state/portfolio_state.json`) and watch names (`state/portfolio_plan.json` slots,
else `--symbols`). If a source fails, the command still writes what it has, keeps the old `calendar.json` rows of the
failed source (`carriedOver: true`), and exits 10.

`--test-hit` plants a fake Anduril S-1 hit (fixture), runs the write twice into a temp folder (no network), and shows
that the item appears and that the second run adds 0. `--force-fallback` uses the backup of each source.
"""

import json
import os
import re
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

from .. import output
from ..core import Context, Result
from ..errors import DeadlineExceeded, UsageError
from ..sources import nasdaq
from ..sources._cal import CT, to_ct
from ..sources._util import attempt
from . import _calendar, econ_calendar, ipo_watch

NAME = "calendar"
HELP = "Merge economic calendar + IPO watch + earnings dates; --write saves state/calendar.json and appends dated items to actions/<date>.md."
DEFAULT_TIMEOUT = 150.0
DEFAULT_DAYS = 30
DEFAULT_IPO_LOOKBACK_DAYS = 14
DEADLINE_MARGIN = 3.0
EARNINGS_TIME = {"BMO": "07:00", "AMC": "15:30", "unknown": "08:00"}  # nominal: Nasdaq gives only the part of the day
SYMBOL = re.compile(r"^[A-Z][A-Z.\-]{0,5}$")

TEST_ACCN = "0009999999-26-000001"
TEST_HIT = {
    "_id": f"{TEST_ACCN}:anduril-s1.htm",
    "_source": {
        "ciks": ["0009999999"], "display_names": ["Anduril Industries, Inc.  (CIK 0009999999)"],
        "form": "S-1", "file_date": None, "adsh": TEST_ACCN, "root_forms": ["S-1"],
    },
}


def add_arguments(parser) -> None:
    parser.add_argument("--write", action="store_true", help="save calendar.json and append items to actions/<date>.md (default: dry run)")
    parser.add_argument("--days", type=int, default=DEFAULT_DAYS, help="days ahead (default %(default)s)")
    parser.add_argument("--ipo-lookback-days", type=int, default=DEFAULT_IPO_LOOKBACK_DAYS, help="list filings seen in the last N days (default %(default)s)")
    parser.add_argument("--symbols", metavar="A,B,...", default=None, help="extra symbols for earnings dates (used with the plan file, or alone when there is none)")
    parser.add_argument("--workspace", metavar="DIR", default=None, help="the Woden workspace folder (default: the live one)")
    parser.add_argument("--force-fallback", action="store_true", help="use the backup of each source (ForexFactory, EDGAR submissions)")
    parser.add_argument("--skip-earnings", action="store_true", help="do not read earnings dates")
    parser.add_argument("--test-hit", action="store_true", help="plant a fake Anduril S-1 hit and run the write into a temp folder (no network)")


# ---- symbols ----------------------------------------------------------------------------


def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None


def held_symbols(state_dir: Path) -> list[str]:
    data = _read_json(state_dir / "portfolio_state.json")
    out: list[str] = []
    if isinstance(data, dict):
        for block in ("stock", "options"):
            node = data.get(block)
            for pos in (node.get("positions") if isinstance(node, dict) else None) or []:
                if isinstance(pos, dict):
                    out.append(str(pos.get("underlying") or pos.get("symbol") or ""))
            if isinstance(node, dict) and isinstance(node.get("byUnderlying"), dict):
                out.extend(node["byUnderlying"])
    return [s.upper() for s in out if SYMBOL.match(s.upper() or "")]


def plan_symbols(state_dir: Path) -> tuple[list[str] | None, set[str]]:
    """Watch symbols from the plan file (None when there is no plan) and the cash-like symbols to skip."""
    data = _read_json(state_dir / "portfolio_plan.json")
    if not isinstance(data, dict):
        return None, set()
    cash_like = {str(s).upper() for s in data.get("cash_like_symbols") or []}
    out: list[str] = []
    for slot in data.get("slots") or []:
        if isinstance(slot, dict):
            out.extend(str(s).upper() for s in slot.get("symbols") or [])
    return out, cash_like


def earnings_symbols(state_dir: Path, extra: str | None, warnings: list[str]) -> list[str]:
    held = held_symbols(state_dir)
    plan, cash_like = plan_symbols(state_dir)
    typed = [p.strip().upper() for p in (extra or "").split(",") if p.strip()]
    if plan is None and not typed:
        warnings.append("no portfolio_plan.json and no --symbols: earnings dates cover held names only")
    names = list(dict.fromkeys(held + (plan or []) + typed))
    return [s for s in names if SYMBOL.match(s) and s not in cash_like]


# ---- earnings ---------------------------------------------------------------------------


def read_earnings(ctx: Context, symbols: list[str], start: date, end: date) -> tuple[list[dict], list[dict], list[str]]:
    """Return (event rows, missing, warnings). One Nasdaq request per weekday; days failed go to `missing`."""
    wanted = set(symbols)
    rows: list[dict] = []
    missing: list[dict] = []
    warnings: list[str] = []
    days = [d for d in (start + timedelta(days=i) for i in range((end - start).days + 1)) if d.weekday() < 5]
    for index, day in enumerate(days):
        if ctx.deadline.remaining() < DEADLINE_MARGIN:
            left = days[index:]
            missing.extend({"source": nasdaq.SOURCE, "item": d.isoformat(), "reason": "not requested: the command deadline was near"} for d in left)
            warnings.append(f"deadline near: earnings for {len(left)} day(s) from {left[0].isoformat()} were not read; run again (done days are cached)")
            break
        got, error = attempt(nasdaq.fetch_day_detail, ctx, day)
        if error is not None:
            missing.append({"source": nasdaq.SOURCE, "item": day.isoformat(), "reason": error.reason})
            if isinstance(error, DeadlineExceeded):
                break
            continue
        stamp = to_ct(got.info.fetched_at).isoformat(timespec="seconds")
        for r in got.rows:
            if r["symbol"] in wanted:
                part = r["time"]
                rows.append({
                    "event_id": f"ER_{r['symbol']}_{r['date']}", "kind": "ER", "date": r["date"],
                    "time_ct": EARNINGS_TIME.get(part, EARNINGS_TIME["unknown"]), "timeBasis": "nominal",
                    "event": f"{r['symbol']} earnings ({part if part != 'unknown' else 'time not given'})",
                    "source": nasdaq.SOURCE, "asOf": stamp, "symbol": r["symbol"], "part": part,
                    "epsEstimate": r["epsEstimate"], "fiscalQuarter": r["fiscalQuarter"],
                })
    return rows, missing, warnings


# ---- events -----------------------------------------------------------------------------


def _consensus_text(row: dict) -> str:
    parts = []
    for c in row.get("consensus") or []:
        if c.get("forecast") or c.get("previous"):
            parts.append(f"{c['title']} f={c.get('forecast') or '-'} p={c.get('previous') or '-'}")
    return f" Consensus (ForexFactory, unofficial): {'; '.join(parts[:4])}." if parts else ""


def econ_item(row: dict) -> dict:
    flags = " (unofficial source)" if row.get("unofficial") else (" (date estimated)" if row.get("estimated") else "")
    text = f"CAL {row['event']} at {row['time_ct']} CT{flags}. Source {row['source']}.{_consensus_text(row)}"
    return {**row, "action_date": row["date"], "action_time": row["time_ct"], "text": text}


def filing_item(row: dict, today: date, now_ct: datetime) -> dict:
    text = (
        f"CAL IPO FILING {row['watch']} {row['form']} filed {row['filed']} (accn {row['accn']}, {row['company']}). "
        f"Source {row['source']}, match {row['match']}. {row['url']}"
    )
    return {
        "event_id": row["event_id"], "kind": "IPO_FILING", "date": row["filed"], "time_ct": None,
        "event": f"{row['watch']} {row['form']} filed {row['filed']}", "source": row["source"], "asOf": row["asOf"],
        "form": row["form"], "accn": row["accn"], "url": row["url"], "company": row["company"], "cik": row["cik"],
        "match": row["match"], "watch": row["watch"],
        "action_date": today.isoformat(), "action_time": now_ct.strftime("%H:%M"), "text": text,
    }


def nasdaq_ipo_item(row: dict, today: date, now_ct: datetime) -> dict:
    day = row["date"] or today.isoformat()
    future = day >= today.isoformat()
    detail = f"{row['status']} {day}; {row['company']}" + (f" ({row['symbol']})" if row["symbol"] else "")
    if row.get("price"):
        detail += f", price {row['price']}"
    return {
        "event_id": row["event_id"], "kind": "IPO_CALENDAR", "date": day, "time_ct": None,
        "event": f"{row['watch']} IPO calendar: {detail}", "source": row["source"], "asOf": row["asOf"],
        "status": row["status"], "watch": row["watch"], "dealId": row["dealId"],
        "action_date": day if future else today.isoformat(),
        "action_time": "07:00" if future else now_ct.strftime("%H:%M"),
        "text": f"CAL IPO CALENDAR {row['watch']}: {detail}. Source {row['source']}.",
    }


def earnings_item(row: dict) -> dict:
    eps = f", EPS estimate {row['epsEstimate']}" if row.get("epsEstimate") is not None else ""
    text = f"CAL {row['event']} on {row['date']}{eps}. Time is nominal (part of day only). Source {row['source']}."
    return {**row, "action_date": row["date"], "action_time": row["time_ct"], "text": text}


# ---- calendar.json ----------------------------------------------------------------------


def _public(item: dict) -> dict:
    return {k: v for k, v in item.items() if k not in ("text",)}


def carry_over(path: Path, failed_sources: set[str], start: date, end: date, keep_ids: set[str]) -> list[dict]:
    """Old calendar rows of a failed source that are still in the window and not re-read now."""
    old = _read_json(path)
    out = []
    if isinstance(old, dict):
        for ev in old.get("events") or []:
            if (
                isinstance(ev, dict) and ev.get("source") in failed_sources and ev.get("event_id") not in keep_ids
                and start.isoformat() <= str(ev.get("date")) <= end.isoformat()
            ):
                out.append({**ev, "carriedOver": True})
    return out


def write_json_atomic(path: Path, body: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(body, indent=1, ensure_ascii=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)


# ---- run --------------------------------------------------------------------------------


def _check(args) -> None:
    if args.days < 1 or args.days > 120:
        raise UsageError("--days must be 1 to 120")
    if args.ipo_lookback_days < 1 or args.ipo_lookback_days > 365:
        raise UsageError("--ipo-lookback-days must be 1 to 365")


def run_test_hit(args, ctx: Context) -> Result:
    now_ct = ctx.now().astimezone(CT)
    today = now_ct.date()
    keep = Path(args.workspace) if args.workspace else Path(tempfile.mkdtemp(prefix="woden-calendar-test-"))
    p = _calendar.paths(str(keep))
    watch, _created = _calendar.load_watch(p["state"])
    hit = json.loads(json.dumps(TEST_HIT))
    hit["_source"]["file_date"] = today.isoformat()
    got = ipo_watch.collect(ctx, watch, today - timedelta(days=30), today, planted=[hit], nasdaq=False)
    items = [filing_item(r, today, now_ct) for r in got["filings"]]
    runs = []
    for number in (1, 2):
        plan = _calendar.plan_actions(items, p["actions"])
        added, backups = _calendar.append_actions(p["actions"], plan, today)
        runs.append({"run": number, "added": len(added), "lines": [a["line"] for a in added], "backups": backups})
    target = p["actions"] / f"{today.isoformat()}.md"
    text = target.read_text(encoding="utf-8") if target.exists() else ""
    found = [e["event_id"] for e in items if f"<!-- cal:{e['event_id']} -->" in text]
    write_json_atomic(p["state"] / _calendar.CALENDAR_FILE, {"testMode": True, "events": [_public(i) for i in items]})
    data = {
        "testMode": True, "tempDir": str(keep), "actionsFile": str(target),
        "plantedHit": {"company": "Anduril", "form": "S-1", "accn": TEST_ACCN},
        "itemAppears": bool(found), "eventIds": found, "runs": runs,
        "secondRunAdded": runs[1]["added"], "asOf": output.iso_ny(ctx.now()),
    }
    warnings = ["TEST MODE: fake hit, temp folder, no network; the live files were not touched"]
    if not found:
        raise UsageError("test mode: the planted item did not reach the actions file")
    return Result(data, warnings)


def run(args, ctx: Context) -> Result:
    _check(args)
    if args.test_hit:
        return run_test_hit(args, ctx)
    now_ct = ctx.now().astimezone(CT)
    today = now_ct.date()
    end = today + timedelta(days=args.days)
    p = _calendar.paths(args.workspace)
    warnings: list[str] = []
    missing: list[dict] = []
    sources: list[dict] = []
    failed: set[str] = set()

    watch, created = _calendar.load_watch(p["state"], create=args.write)
    if created:
        warnings.append(f"watch file {_calendar.WATCH_FILE} was missing; created with {', '.join(e['name'] for e in watch)}")

    econ = econ_calendar.collect(ctx, today, end, args.force_fallback)
    warnings.extend(econ["warnings"])
    missing.extend(econ["missing"])
    sources.extend(econ["sources"])
    failed |= econ["failed"]
    items = [econ_item(r) for r in econ["rows"]]

    since = today - timedelta(days=args.ipo_lookback_days)
    ipo = ipo_watch.collect(ctx, watch, since, today, force_fallback=args.force_fallback)
    warnings.extend(ipo["warnings"])
    missing.extend(ipo["missing"])
    sources.extend(ipo["sources"])
    failed |= {m["source"] for m in ipo["missing"]}
    if "sec_edgar_submissions" in failed:
        failed.add("sec_edgar_fts")  # the old filing rows came from either EDGAR source
    items += [filing_item(r, today, now_ct) for r in ipo["filings"] if r["filed"] >= since.isoformat()]
    items += [nasdaq_ipo_item(r, today, now_ct) for r in ipo["ipoRows"]]

    if args.skip_earnings:
        symbols: list[str] = []
        sources.append({"source": nasdaq.SOURCE, "status": "skipped"})
    else:
        symbols = earnings_symbols(p["state"], args.symbols, warnings)
        er_rows, er_missing, er_warnings = read_earnings(ctx, symbols, today, end) if symbols else ([], [], [])
        warnings.extend(er_warnings)
        missing.extend(er_missing)
        if er_missing:
            failed.add(nasdaq.SOURCE)
        sources.append({"source": nasdaq.SOURCE, "status": "failed" if er_missing else "ok", "symbols": symbols})
        items += [earnings_item(r) for r in er_rows]
    # an event that is already over (earlier today, or an earlier day) is not a calendar item; filings keep their own rule
    clock_now = now_ct.strftime("%H:%M")
    items = [
        i for i in items
        if i.get("time_ct") is None or (i["date"], i["time_ct"]) >= (today.isoformat(), clock_now)
    ]
    # one item per event id (two sources can give the same one)
    unique: dict[str, dict] = {}
    for item in items:
        unique.setdefault(item["event_id"], item)
    items = sorted(unique.values(), key=lambda i: (i["date"], i.get("time_ct") or "99:99", i["event_id"]))

    carried = carry_over(p["state"] / _calendar.CALENDAR_FILE, failed, today, end, set(unique))
    if carried:
        warnings.append(f"kept {len(carried)} old calendar row(s) of failed source(s): {', '.join(sorted(failed))}")
    events = [_public(i) for i in items] + carried
    events.sort(key=lambda e: (str(e.get("date")), str(e.get("time_ct") or "99:99"), str(e.get("event_id"))))

    plan = _calendar.plan_actions(items, p["actions"])
    would_add = [{"file": f"{day}.md", "line": e["line"], "event_id": e["event_id"]} for day, entries in plan.items() for e in entries]
    data = {
        "asOf": output.iso_ny(ctx.now()), "timezone": "America/Chicago", "mode": "write" if args.write else "dry-run",
        "window": {"from": today.isoformat(), "to": end.isoformat()},
        "forcedFallback": bool(args.force_fallback), "eventCount": len(events), "events": events, "sources": sources,
        "earningsSymbols": symbols,
    }
    if args.write:
        body = {
            "schema": "woden-calendar.v1", "asOf": to_ct(ctx.now()).isoformat(timespec="seconds"), "timezone": "America/Chicago",
            "window": data["window"], "count": len(events), "events": events,
            "sources": sources, "failedSources": sorted(failed),
        }
        write_json_atomic(p["state"] / _calendar.CALENDAR_FILE, body)
        added, backups = _calendar.append_actions(p["actions"], plan, today)
        data.update({
            "calendarFile": str(p["state"] / _calendar.CALENDAR_FILE), "added": len(added), "addedLines": added, "backups": backups,
        })
    else:
        data.update({"wouldAdd": len(would_add), "wouldAddLines": would_add})
    return Result(data, warnings, missing)
