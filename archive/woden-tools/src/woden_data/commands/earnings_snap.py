"""`earnings-snap SYM [SYM ...] --phase before|after`: write the state of a name before or after its report to var/earnings.sqlite.

One row per (symbol, report_date, phase). A re-run replaces the row and keeps `first_written_at`.
Timing: `before` = close of the last trading day before the report day (BMO and AMC alike). `after` = close of the reaction
day (BMO on D: D. AMC on D: the next trading day). `--due` needs no symbols and no phase: it reads the week list (Earnings
Whispers calweek) and the Nasdaq calendar and snaps the names whose before or after day is TODAY (New York date). It is the cron entry.
`--as-of YYYY-MM-DD` = replay from stored bars: options, sentiment, short interest and news get null and "not checked: replay".
With `--due`, `--as-of` is only the date treated as today. `--dry-run` prints what would be snapped and writes nothing.
Options come from the read-only E*TRADE bridge (token must be ACTIVE; this command never logs in). `--no-etrade` skips them.
A field that fails never fails the row: it gets null and a note in `extra_json.notes`.
"""

import argparse
from datetime import date, datetime, timedelta

from .. import bardata, output
from ..core import Context, Result
from ..earnloop import snap, store, timing, weeklist
from ..errors import DeadlineExceeded, UsageError
from ..sources import earningswhispers as ew
from ..sources._util import attempt

NAME = "earnings-snap"
HELP = "Snapshot a name before/after its earnings report into earnings.sqlite (--due = the cron pick, no model)."
DEFAULT_TIMEOUT = 600.0
MAX_SYMBOLS = 40


def _day(text: str) -> date:
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        raise argparse.ArgumentTypeError("use YYYY-MM-DD") from None


def add_arguments(parser) -> None:
    parser.add_argument("symbols", nargs="*", metavar="SYM", help="symbols (not needed with --due)")
    parser.add_argument("--phase", choices=("before", "after"), help="before: close before the report day. after: close of the reaction day")
    parser.add_argument("--report-date", type=_day, metavar="YYYY-MM-DD", help="the report date (default: found in the week list, the Nasdaq calendar or the surprise table)")
    parser.add_argument("--as-of", type=_day, metavar="YYYY-MM-DD", help="replay: use only what was known up to this date")
    parser.add_argument("--due", action="store_true", help="pick the names whose before or after snapshot is due at today's close")
    parser.add_argument("--per-session", type=int, default=3, metavar="N", help="--due: also take the first N names of each BMO/AMC session of the week (default 3)")
    parser.add_argument("--force", action="store_true", help="--due: write again a row that is already there")
    parser.add_argument("--dry-run", action="store_true", help="print what would be snapped; write nothing")
    parser.add_argument("--db", metavar="PATH", help="earnings.sqlite path (default: env WODEN_EARNINGS_DB, else next to the bar store)")
    parser.add_argument("--no-etrade", action="store_true", help="skip the option chains (E*TRADE)")


def due_targets(ctx: Context, con, today: date, per_session: int, force: bool, write: bool, warnings: list[str]) -> list[dict]:
    """Names whose before or after day is `today`. Week lists: this week and the next (a Monday report is snapped on Friday)."""
    candidates: dict[str, dict] = {}
    for monday in (ew.monday_of(today), ew.monday_of(today) + (timedelta(days=7))):
        got, error = attempt(weeklist.build, ctx, monday)
        if error is not None:
            warnings.append(f"week list {monday:%Y%m%d}: {error.reason}")
            continue
        rows, _info, notes = got
        warnings.extend(notes)
        if write:
            store.replace_week(con, monday.strftime("%Y%m%d"), rows, output.iso_ny(ctx.now()))
        for r in rows:
            if r["date"] and (r["rank"] or (r["sessionRank"] or 99) <= per_session):
                candidates.setdefault(r["symbol"], r)
    targets = []
    for r in candidates.values():
        report = date.fromisoformat(r["date"])
        time = r["time"]
        for phase in timing.phases_due(report, time, today):
            done = store.get_snap(con, r["symbol"], r["date"], phase)
            if done and done["mode"] == "live" and not force:
                targets.append({**r, "phase": phase, "action": "skip: row already written"})
            else:
                targets.append({**r, "phase": phase, "action": "snap"})
    targets.sort(key=lambda t: (t["phase"], t["rank"] or 99, t["symbol"]))
    return targets


def run(args, ctx: Context) -> Result:
    today = args.as_of or ctx.now().astimezone(output.NY).date()
    warnings: list[str] = []
    missing: list[dict] = []
    if not args.due and not args.phase:
        raise UsageError("give --phase before|after (or --due)")
    if args.due and (args.symbols or args.report_date):
        raise UsageError("--due picks the names itself: give no symbols and no --report-date")
    if not args.due and not args.symbols:
        raise UsageError("give symbols, for example: earnings-snap MRVL --phase before (or --due)")
    names = [bardata.check_symbol(p.strip()) for token in args.symbols for p in token.split(",") if p.strip()]
    names = list(dict.fromkeys(names))
    if len(names) > MAX_SYMBOLS:
        raise UsageError(f"at most {MAX_SYMBOLS} symbols per run")
    con = store.connect_readonly(args.db) if args.dry_run else store.connect(args.db)
    try:
        if args.due:
            plan = due_targets(ctx, con, today, args.per_session, args.force, not args.dry_run, warnings)
            jobs = [t for t in plan if t["action"] == "snap"]
            skipped = [{"symbol": t["symbol"], "phase": t["phase"], "reportDate": t["date"], "why": t["action"]} for t in plan if t["action"] != "snap"]
        else:
            plan = [{"symbol": s, "phase": args.phase, "date": args.report_date.isoformat() if args.report_date else None,
                     "time": None, "company": None, "action": "snap"} for s in names]
            jobs, skipped = plan, []
        data = {"today": today.isoformat(), "mode": "replay" if args.as_of and not args.due else "live", "dryRun": args.dry_run,
                "due": args.due, "alreadyDone": skipped}
        if args.dry_run:
            data["wouldSnap"] = [{"symbol": t["symbol"], "phase": t["phase"], "reportDate": t["date"], "reportTime": t["time"],
                                  "rank": t.get("rank"), "snapDay": today.isoformat()} for t in jobs]
            data["written"] = 0
            return Result(data, warnings)
        written = []
        replay_day = args.as_of if not args.due else None
        for job in jobs:
            if ctx.deadline.remaining() < 8:
                missing.append({"symbol": job["symbol"], "source": "earnings-snap", "reason": "not snapped: the command deadline was near"})
                continue
            report = date.fromisoformat(job["date"]) if job["date"] else None
            built = snap.snap_symbol(ctx, con, job["symbol"], job["phase"], report, replay_day, today, not args.no_etrade, job.get("company"))
            if "skipped" in built:
                missing.append({"symbol": job["symbol"], "source": "report date", "reason": built["skipped"]})
                continue
            store.upsert_snap(con, built["symbol"], built["reportDate"], built["phase"], built["mode"], built["values"], built["extra"], output.iso_ny(ctx.now()))
            filled = {k: v for k, v in built["values"].items() if v is not None}
            written.append({"symbol": built["symbol"], "phase": built["phase"], "reportDate": built["reportDate"], "reportTime": built["reportTime"],
                            "mode": built["mode"], "fieldsFilled": len(filled), "notChecked": len(built["notes"]),
                            "values": filled, "notes": built["notes"], "headlines": built["extra"].get("headlines")})
        data["written"] = len(written)
        data["rows"] = written
        data["db"] = str(args.db or store.default_path())
        return Result(data, warnings, missing)
    finally:
        con.close()
