# portfolio-state (80/20 tracker)

`woden-etrade portfolio-state --account <last4> [--plan PATH] [--out PATH] [--no-write] [--text]`

Read only: one balance, one portfolio and one transactions call (GET). It never previews, places or cancels.

- JSON on stdout (the usual envelope) and the same data written to the state file (atomic write).
  State file: `C:/Users/you/AppData/Local/hermes/profiles/woden/workspace/state/portfolio_state.json` (override: `--out` or env `WODEN_PORTFOLIO_STATE_FILE`). The account id is masked to the last 4 digits in the file.
- `--text`: 5 plain lines (cash line carries cash-like + deposits; last line carries same-bet) instead of the JSON. Warnings go to stderr.
- Options % = option market value / total account value (GME options count, per his 2026-11-05 13:45 "Yes"). Stock = every non-option position that is not cash-like. Cash = `cashBalance` (fallback `netCash`).
- **Cash-like** (`cashLike`, own line): the money-market sweep (balance `Cash.moneyMktBalance`, a balance field, not a position) plus positions in the plan's `cash_like_symbols` (default `["SGOV"]`; set `[]` to count SGOV as stock). Slot weights still count cash-like positions. 2026-11-06 root cause of the "missing $1,500": the sweep was in `Cash.moneyMktBalance`, which the parser did not read.
- Headroom USD = cap (20%) x account value - option market value. `newOptionsAllowed` is true only when the headroom is above 0 (at exactly 20% there is no room for premium).
- Cash cushion: `cash.cushionOk` is `cash + sweep >= 250` (what can be spent at once). It is a note, not a block.
- Slots: weights against a plan file. **No machine plan file existed on 2026-11-06.** The command reads `--plan PATH`, else env `WODEN_PORTFOLIO_PLAN_FILE`, else `workspace/state/portfolio_plan.json` in the Woden profile. If none is there, `slots` is null and a warning says so. Sample plan (from the 11/05 decisions; dollar targets are a guide): `docs/portfolio-plan.sample.json`. Copy it to the Woden path and edit.
- `slots[].status`: `on_plan` (within max(1 point, 10% of target)), `under`, `over`. `unslotted` lists stock positions outside every slot.
- Fails closed: no `totalAccountValue` in the balance = error, no guess. A gap above $5 between options + stock + cash-like + cash and the account value is a warning. `reconcileDiffUsd` = that gap. `reconcileBalanceDiffUsd` = the same check with the balance's own `netMv` (same moment, so 0.00 when the parser is right). A live gap with a 0.00 balance check is price drift between the portfolio call and the balance call (options are priced at mid in one and at the realtime value in the other).
- `deposits`: ACH deposits this calendar month (NY time), from `transactions` rows whose description has `ACH` and amount > 0. Plan key `monthly_deposit_min` sets `minUsd` / `metMin`. A failed transactions call leaves `deposits` null with a warning; the other numbers stay.
- `sameBet`: plan key `themes` = `[{name, symbols}]`. For each theme, `count` = distinct names held (stock or option underlying; GME shares + GME calls = 1). `maxCount` = the largest count. A theme with 2+ names is one bet repeated. No `themes` = null with a warning.
