# Earnings loop: `earnings-snap`, `earnings-week`

Tools only, no model. Records the state of each "most anticipated" earnings name before and after its report,
so Woden can score its calls and find patterns. Store: `var/earnings.sqlite` (next to `data.sqlite`; env `WODEN_EARNINGS_DB` or `--db` override).

## Commands
- `woden-data earnings-week [--week YYYYMMDD] [--no-store]`: Earnings Whispers calweek names with rank, date, BMO/AMC.
  Writes table `earnings_week`. Gaps (a ranked name with no cell) come from the Nasdaq calendar.
- `woden-data earnings-snap SYM [SYM ...] --phase before|after [--report-date D] [--as-of D] [--db P] [--no-etrade]`
- `woden-data earnings-snap --due [--dry-run] [--as-of D] [--per-session N] [--force]`: the cron entry. Picks the names whose
  before or after day is today (New York date) from the week lists of this and next week (ranked names + first N of each session).
  A live row already written is skipped (`--force` writes it again). `--dry-run` writes nothing.

## Timing rule
- `before` = close of the last trading day before the report day (D-1), for BMO and AMC.
- `after` = close of the reaction day: BMO on D gives D; AMC on D gives the next trading day. Unknown time gives no moves (not guessed).
- Holidays: `earnloop/timing.py` HOLIDAYS (extend each year). Bar dates win when bars exist.

## Table `earnings_snap`
Key (symbol, report_date, phase). `mode` = live | replay. Numbers are columns (see `earnloop/store.py` FIELDS). `extra_json` holds
`notes` (field group -> "not checked: <why>") and `headlines`. A re-run replaces the row and keeps `first_written_at`.
Definitions: `move_1d_pct` = reaction close vs before close. `move_5d_pct` = close of the 5th session counted from the reaction day
(that day = 1) vs before close. `actual_vs_implied` = abs(move_1d) / implied move of the before row. `iv_crush` = ATM IV after / before,
same expiry. `move_vs_atr` = abs(move_1d) / ATR14 percent of the before day (works in replay). `implied_move_pct` = ATM straddle mid /
price, first expiry on or after the reaction day. `guide` is a keyword heuristic on exhibit 99.1 (up/down/unknown).

## Replay (`--as-of`)
Bar-based fields are computed from stored bars. Options, short interest, news, StockTwits and ApeWisdom are null with
"not checked: replay". Consensus EPS comes from the dated Nasdaq calendar row. A past report time comes from the 8-K
acceptance time (Nasdaq drops BMO/AMC for past days). Outcome fields (5-day move) use bars after `--as-of`.

## Not available without a browser
Earnings Whispers `/api/caldata` and the stock pages answer 403 or a cookie wall: revenue consensus and the whisper number are
"not checked". The CBOE delayed options JSON answers 403: options come from the read-only E*TRADE bridge (token must be ACTIVE;
the command never logs in).
