# portfolio-state (80/20 tracker)

`woden-etrade portfolio-state --account <last4> [--plan PATH] [--out PATH] [--no-write] [--text]`

Read only: one balance call and one portfolio call (GET). It never previews, places or cancels.

- JSON on stdout (the usual envelope) and the same data written to the state file (atomic write).
  State file: `C:/Users/you/AppData/Local/hermes/profiles/woden/workspace/state/portfolio_state.json` (override: `--out` or env `WODEN_PORTFOLIO_STATE_FILE`). The account id is masked to the last 4 digits in the file.
- `--text`: 5 plain lines instead of the JSON. Warnings go to stderr.
- Options % = option market value / total account value (GME options count, per his 2026-11-05 13:45 "Yes"). Stock = every non-option position (ETFs such as SGOV included). Cash = `cashBalance` (fallback `netCash`).
- Headroom USD = cap (20%) x account value - option market value. `newOptionsAllowed` is true only when the headroom is above 0 (at exactly 20% there is no room for premium).
- Cash cushion: `cash.cushionOk` is `cash >= 250`.
- Slots: weights against a plan file. **No machine plan file existed on 2026-11-06.** The command reads `--plan PATH`, else env `WODEN_PORTFOLIO_PLAN_FILE`, else `workspace/state/portfolio_plan.json` in the Woden profile. If none is there, `slots` is null and a warning says so. Sample plan (from the 11/05 decisions; dollar targets are a guide): `docs/portfolio-plan.sample.json`. Copy it to the Woden path and edit.
- `slots[].status`: `on_plan` (within max(1 point, 10% of target)), `under`, `over`. `unslotted` lists stock positions outside every slot.
- Fails closed: no `totalAccountValue` in the balance = error, no guess. A mismatch between stock + options + cash and the account value above max($5, 1%) is a warning.
- Not in this version (design 2d lists them): deposits this month, same-bet count.
