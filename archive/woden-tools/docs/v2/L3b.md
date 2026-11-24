# v2 lane L3b: watch sweep

Command: `woden-data watch-sweep [--task T] [--slot HH:MM]`. Cron wrapper: `profiles/woden/scripts/watch_sweep.py`.
Design: system-design-v2 sections 2.3, 2.4, 2.7. The sweep reads E*TRADE quotes. It never trades and never messages. It uses no model.

## Tasks
| `--task` | What | When (CT) |
|---|---|---|
| `build-base` | Stores SMA20/50/200, ATR, 20-day volume, 20/55-day and 52-week highs and lows, open gap edges (the `technicals` numbers) in table `base` | 06:50, once a day |
| `sweep` (default) | Pulls quotes, stores `watch_ticks`, computes values, finds T1 to T7, writes wake files and the board | 36 slots (below) |
| `board-check` | Ranks the board for Woden | 09:05, 11:30, 14:20 |
| `news-hit` | T8: `--symbol SYM --tier top|std --news-id ID --news-time ISO-UTC`. Pulls one quote at once | called by news-watch |
| `close-check`, `grade` | Run by the sweep itself at 14:45 and at the close print. Stand-alone for a retry | |
| `day-report` | Sweeps stored vs expected, slowest sweep, missing rows, trigger counts | after 15:10 and after 18:35 |

Sweep slots: pre 07:00 07:30 08:00 08:20; in session 08:35 08:45, each 15 minutes 09:00 to 14:45, 14:55, 15:05 (28); after hours 15:30 16:15 17:00 18:30.
The command picks the slot nearest to now (within 7 minutes). 11/26 is closed. 11/27 closes at 12:00: slots stop at 12:05, no after-hours sweeps, pace is MISSING.

## Files
- `var/watch.sqlite`: `sweeps`, `watch_ticks` (one row per symbol per sweep), `triggers`, `pending`, `base`, `board_checks`.
- `var/watch-sweep.log`: one line per sweep with the day's trigger count per type (`T1=.. T2=.. ... T8=..`).
- `state/watch_board.json`: ranked board (rebuilt from `triggers` at each sweep and each check).
- Wake files: `woden_data.wake.write_wake` when lane L3 is merged; before that a local writer with the same contract.
- Env for tests: `WODEN_WATCH_DB`, `WODEN_WATCH_STATE_DIR`, `WODEN_WATCH_WATCHLIST`.

## Symbols (about 115)
Watchlist file + held (from `portfolio_state.json`) + hot list (`state/watch_hot.json`, 20 or fewer) + SPY QQQ IWM DIA RSP SMH + VIX VIX9D VIX3M TNX + USO GLD UUP KRE + 11 sector funds.
Funds get no stock trigger; a sector fund can raise T6s. `BRK-B` is asked as `BRK.B`.

## Row status
`OK`, `STALE` (in session, last trade older than 5 minutes: no trigger), `DELAYED` or `INVALID` (loud warning, no trigger), `MISSING` (no quote in the reply: all values NULL, shown as MISSING). A bid or ask of 0 is stored as NULL.
A quote with a spread above 1% is "thin": a trigger on it fires only on 2 sweeps in a row.

## Levels
1. `state/watch_levels.json` (L7). Used: `support`, `resistance`, `gaps`, `atr`, `ref.*` (prior high/low/close, 20/55-day and 52-week highs and lows, SMAs, `avg_vol20`). T2 also reads `wait_for`, `entry {lo, hi}` and `side` (call|put).
2. Fallback: the table `base` (same numbers as `technicals`).
3. A base or file whose prior close differs from the E*TRADE prior close by more than 0.5% is not used (loud warning). After the close (post session) a base built from today's bar is used.

## Triggers (numbers in `watch/rules.py`)
T1 level cross, T2 entry zone, T3 volume pace, T4 day move, T5 fast move, T6 vs sector, T6s sector move, T7 gap (08:35 and pre-market), T8 news hit.
One trigger per type, name, level and day. T1 to T6 run in session only.
Action: strong, or 2 triggers in one direction within 30 minutes, or any trigger on a held name -> one wake file (`kind` = `trigger:T1`..`trigger:T8`; T6s uses `trigger:T6`). Not more than one start per name per 60 minutes unless a strong trigger of a new type fires. Everything else goes to the board.
Board score (partial 2.7): confirmed today +2, watchlist or held +1, location +1 / chase -2. The inputs of lanes L6, L8, L2 are listed under `notScored`.
Grades: signed % move from the trigger price to the close print, 1 session and 5 sessions later.

## Known limits
- Pace uses the starting curve until a name has 20 stored sessions; then its own median curve. Pace is MISSING on early-close days and outside the regular session.
- The holiday list in `watch/schedule.py` is a stop-gap until the list of lane L1 is merged.
- After L1, set `QUOTE_CHUNK` to 50 (fewer calls). The sweep needs no other change.
- A +5% market day makes many strong T4 triggers: each one starts a wake file. The launcher (L3) must cap parallel analyses.
