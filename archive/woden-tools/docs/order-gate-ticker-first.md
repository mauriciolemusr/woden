# One order gate for shares and options (2026-11-06)

Scripts live in the Woden profile, not in this repo: `profiles/woden/scripts/{gate_pitch,validate_research,gate_order}.py`
(backups: `*.bak-20261106`; diff: `~/.claude/lanes/briefs/woden-tools-main/p0.item2.diff`). Tests live here:
`tests/test_gate_eq_path.py`, `tests/test_gate_option_path.py`, `tests/test_gate_order_spread.py`.

## Research file (ticker-first, design 2a/2b/2c)
A file is ticker-first when it has a fenced `json` verdict block or a `VEHICLE:` line. Any other file uses the old
12-section option rules (unchanged). A ticker-first file needs:
- header: `# SYM (Company) ...`, `Written: YYYY-MM-DD HH:MM CT`, `Market: open|pre|closed|after-hours`
- `## 0. Market and sector fit` (same contract as before). Write `Side: call (long shares)` for a long thesis, `put` for a short one.
- `## Thesis` with `Catalyst:`, `Invalidation:`, `Against:` (30+ chars), a dated catalyst, 2+ numbers.
- the verdict JSON: `sym, direction (LONG|SHORT|NONE), conviction_pct, horizon{type,target_date,why}, entry_zone[lo,hi], invalidation{...}, targets[], expected_move_pct, catalysts[{date,what}], status (ACT_NOW|ARMED|NO)`. `ARMED` also needs `trigger{type,level}`.
- ONE vehicle line: `VEHICLE: SHARES n @ limit` | `CALL K YYYY-MM-DD [xN] [@ limit]` | `PUT K YYYY-MM-DD [xN] [@ limit]` | `NONE`, then `-- because <15+ chars>`.
- 3+ distinct `asOf YYYY-MM-DDTHH:MM` stamps.
Cross checks: `SHARES` needs `LONG` (cash account, no shorting); `CALL` needs `LONG`; `PUT` needs `SHORT`; `ACT_NOW` needs a vehicle other than `NONE`; `NO` needs `NONE`.

## Review file
A review with its own JSON verdict block in `## 2. Independent view (blind)` is ticker-first: same five sections as before, its own `VEHICLE:` line, `Probability`, `Invalidation`, a `$` loss, perf-digest rows with `n=`, and the comparison must name the vehicle. `AGREE` with a different vehicle fails the gate.

## Gate flow
1. `gate_pitch SYM [--type EQ|OPTN]`: validators, review fresh and newer, stance match, live E*TRADE quote under 10 min with a valid bid/ask (shares: limit below the ask). PASS is logged with `vehicle`.
2. His yes in `fleet/decisions.md` (dated today, explicit yes, for the symbol; GME too).
3. `gate_order --type EQ ...` (no strike/expiry/right) or `--type OPTN ...`: PASS in the last 2 h whose vehicle matches type, qty (and right, strike, expiry for options); `--qty` whole number; live bid/ask pulled now; limit inside the spread. A PASS from a 12-section file covers option orders only. `--dry-run --no-preview` stops before E*TRADE preview.
