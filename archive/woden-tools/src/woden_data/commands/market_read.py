"""`market-read inputs|record|score`: the numbers of the daily market read, and the read's scorecard.

- `inputs` (default): live inputs of the read: indexes, 11 sectors ranked, today line, breadth, risk, drivers, news,
  calendar, and nine direction signals. Writes nothing. A block that fails is the word MISSING and exit 10.
  Inputs come from the existing commands until `market-now` (L2) is merged.
- `record --direction up|down|sideways [--today-direction D] [--why TEXT] [--changes TEXT] [--lean calls|puts|stocks|mixed]`:
  store the read of the day (Woden's call) in `var/reads.sqlite` with the inputs it saw and the SPY base close.
  A second read on the same date replaces the row; the old one goes to history.
- `score`: fill the SPY result at 1, 5 and 10 sessions for each row whose session is final, then print the hit rates and rows.

`direction` is the call for the next 1 to 2 weeks (scored at 5 and 10 sessions). `--today-direction` is the call for today
(scored at 1 session). The hit rule and bands are in `woden_data.read.calc`. The command only reads and stores. Nothing here blocks a play.
"""

import json
from datetime import date
from pathlib import Path

from .. import bardata, output
from ..core import Context, Result
from ..errors import UsageError
from ..read import build, calc, collect, store

NAME = "market-read"
HELP = "Daily market read: inputs (indexes, sector rank, today line, direction signals), record the read, score it vs SPY at 1, 5, 10 sessions."
DEFAULT_TIMEOUT = 120.0
LEANS = ("calls", "puts", "stocks", "mixed")
TEXT_MAX = 2000


def add_arguments(parser) -> None:
    parser.add_argument("action", nargs="?", choices=("inputs", "record", "score"), default="inputs")
    parser.add_argument("--direction", choices=calc.DIRECTIONS, help="record: the call for the next 1 to 2 weeks")
    parser.add_argument("--today-direction", choices=calc.DIRECTIONS, help="record: the call for today (default: same as --direction)")
    parser.add_argument("--why", help="record: the 2 or 3 facts that carry the read")
    parser.add_argument("--changes", help="record: what changes the read")
    parser.add_argument("--lean", choices=LEANS, help="record: what it means for us")
    parser.add_argument("--date", metavar="YYYY-MM-DD", help="record: read date, Central Time (default today)")
    parser.add_argument("--base-date", metavar="YYYY-MM-DD", help="record: base the SPY result on the close of this session (back-fill of an old read; default the last finished session)")
    parser.add_argument("--inputs-file", metavar="PATH", help="record: reuse the JSON output of `market-read inputs` instead of a new live pull")
    parser.add_argument("--rows", type=int, default=10, help="score: show the last N rows (default 10)")


def _text(value: str | None, flag: str) -> str | None:
    if value is None:
        return None
    if len(value) > TEXT_MAX:
        raise UsageError(f"{flag} is longer than {TEXT_MAX} characters")
    return value.strip() or None


def _read_inputs_file(path: str) -> dict:
    try:
        body = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        raise UsageError("cannot read --inputs-file as JSON") from None
    data = body.get("data") if isinstance(body, dict) else None
    if not isinstance(data, dict) or "todayLine" not in data or "directionInputs" not in data:
        raise UsageError("--inputs-file is not the output of `market-read inputs`")
    return data


def _inputs(ctx: Context) -> Result:
    g = collect.gather(ctx)
    data, warnings = build.build(g, ctx.now())
    return Result(data, warnings, g["missing"])


def _record(args, ctx: Context) -> Result:
    if not args.direction:
        raise UsageError("record needs --direction up|down|sideways")
    if args.date:
        try:
            day = date.fromisoformat(args.date).isoformat()
        except ValueError:
            raise UsageError("--date must be YYYY-MM-DD") from None
    else:
        day = build.read_date(ctx.now())
    inputs, warnings, gaps = None, [], []
    if args.inputs_file:
        inputs = _read_inputs_file(args.inputs_file)
    else:
        got = _inputs(ctx)
        inputs, warnings, gaps = got.data, got.warnings, got.missing
    spy = bardata.load(ctx, "SPY")
    base = build.base_bar(spy.rows, ctx.now(), args.base_date)
    if base is None:
        raise UsageError(f"no finished SPY bar to use as the base close{' for ' + args.base_date if args.base_date else ''}")
    di = inputs["directionInputs"]
    conn = store.connect()
    try:
        row = store.save_read(
            conn, read_date=day, made_at=output.iso_ct(ctx.now()), direction_today=args.today_direction or args.direction,
            direction=args.direction, why=_text(args.why, "--why"), changes=_text(args.changes, "--changes"), lean=args.lean,
            today_line=inputs["todayLine"].get("line"), mech_lean=di.get("lean"), mech_score=di.get("score"),
            base_date=base["date"], base_close=round(base["close"], 4), base_source=spy.source, inputs=inputs,
        )
    finally:
        conn.close()
    if gaps:
        warnings.append(f"{len(gaps)} input item(s) were MISSING when the read was stored; see inputsMissing")
    shown = {k: v for k, v in row.items() if k != "inputs_json"}
    data = {"stored": shown, "revision": row["revision"], "db": str(store.path()), "inputsMissing": gaps}
    return Result(data, warnings)  # a stored read is a success; the gaps are in the data and the warnings


def _score(args, ctx: Context) -> Result:
    spy = bardata.load(ctx, "SPY")
    conn = store.connect()
    try:
        filled = store.fill_results(conn, spy.rows, ctx.now(), output.iso_ct(ctx.now()))
        data = {
            "asOf": output.iso_ct(ctx.now()), "spyBarsThrough": spy.last_date, "source": spy.source,
            "filledNow": filled, "score": store.score(conn), "bands": calc.BANDS,
            "rows": [{k: v for k, v in r.items() if k != "inputs_json"} for r in store.rows(conn, max(1, args.rows))],
            "db": str(store.path()),
        }
    finally:
        conn.close()
    return Result(data, list(spy.warnings))


def run(args, ctx: Context) -> Result:
    if args.action == "record":
        return _record(args, ctx)
    if args.action == "score":
        return _score(args, ctx)
    return _inputs(ctx)
