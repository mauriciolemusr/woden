# woden-etrade: orders

Four commands: `preview`, `place`, `orders`, `cancel`. They handle real money. Owner go: 2026-10-12.
All four need a live E*TRADE token. Run as `uv run woden-etrade <command>`.

## What the tool allows (hard rules)

* Equity (`EQ`) and single-leg option (`OPTN`) orders only. One leg per order.
* Actions: `EQ` takes `BUY` or `SELL`. `OPTN` takes `BUY_OPEN` or `SELL_CLOSE`. Nothing else.
* Price type is `LIMIT`. It is written in one place in the code. No command takes a price type. `--limit` is required.
* `--term DAY` (good for day) or `GTC` (good until cancelled). Session is `REGULAR`. All-or-none is off.
* Quantity: whole number, 1 to 10 for `OPTN`, 1 to 1000 for `EQ` (`config.MAX_ORDER_QTY`). Above the cap is a usage error.
* `--limit` has at most 2 decimals for `OPTN` and at most 4 for `EQ`. A price with more decimals is refused. It is never rounded.
* `place` takes `--preview-id`, `--gate-token` and `--timeout`. It has no other option. Without a gate token that `scripts/gate_order.py` logged for this preview, `place` is refused before any network call (`src/woden_etrade/gate.py`, lane fB 2026-11-09, after order #229 was placed by hand). Order tests go through `gate_order.py --test-order --decision <id>`.
* Two steps only. `place` sends a stored preview made by `preview`. There is no "preview and place" command, flag, environment variable or function.
* `place` and `cancel` are sent once. They never retry.
* No change-order endpoint, no multi-leg order types, no market, stop or all-or-none option.

Any rule break is a usage error (exit 2) before any network call. When a rule is in doubt, the tool refuses.

## Commands

### `preview`

```
woden-etrade preview --account LAST4 --symbol SYM --type EQ|OPTN
    [--right CALL|PUT --strike N --expiry YYYY-MM-DD]
    --action BUY|SELL|BUY_OPEN|SELL_CLOSE --qty N --limit P --term DAY|GTC
```

* `OPTN` needs `--right`, `--strike` and `--expiry`. `EQ` must not have them.
* For `OPTN` the tool calls `expirations` (the expiry must be listed) and `chains` (the strike must be in the chain). A miss is a usage error that lists the strikes near it.
* The tool makes a `clientOrderId` (at most 20 letters and digits, time part plus random part). It is made once and reused by `place`.
* It posts the order to E*TRADE's preview endpoint. A busy or network reply may retry (a preview is safe to repeat).
* It checks E*TRADE's echo of the order: price type, limit, term, action, quantity, symbol, and for options right, strike and expiry. Any difference, or any field left out, is exit 6 `preview echo does not match the request`. The preview is not stored.
* It stores the preview in `var/etrade-previews.sqlite` (override: `WODEN_ETRADE_PREVIEW_DB`): preview id, client order id, account key (never printed), masked account, the exact request JSON, time, status `unused`.

Output (`data`):

```
previewId, previewCreatedAt, expiresAt, clientOrderId, account ("****1234"),
order: {symbol, type, right, strike, expiry, action, quantity, limitPrice, priceType: "LIMIT", term},
estimate: {total, commission, totalOrderValue, [totalCommission]}   each: {value, source: "etrade", asOf}
messages: [{code, type, description}, ...]   every E*TRADE message, warnings included
placeCommand: "scripts/gate_order.py (same order, no --dry-run); preview <id> is placed only with a gate token"
```

`warnings` (top level) repeats each E*TRADE message as one line. A missing estimate field is `null`, never 0.

### `place`

```
woden-etrade place --preview-id ID --gate-token TOKEN [--timeout S]
```

Checks, in this order, all local (no network call):

| Stored state | Result |
|---|---|
| id not found | exit 2 `unknown preview id (preview first)` |
| no gate token, or no `PLACE_AUTHORIZED` record in the gate log for this preview id and token, or a stale record (over preview life + 60 s), or a record for a different order (symbol, type, action, qty, limit) | exit 2 `place refused: ...` (preview stays `unused`) |
| status `placed`, `placed_mismatch`, `failed` | exit 2 `preview already used` |
| status `placing` or `unknown` | exit 2 `place state unknown: run `woden-etrade orders` before any new preview` |
| older than 170 s (`PREVIEW_TTL_SECONDS`) or status `expired` | exit 2 `preview expired, re-preview`. No call, no new quote. |

Then it checks the token is live (a dead token exits 3 and keeps the preview `unused`). Then, in one SQLite write transaction, it sets the preview to `placing`. Two processes cannot both place one preview. Then it sends one POST. The body is the stored request JSON plus `PreviewIds`. Nothing is rebuilt from flags.

| E*TRADE answer | Result | Stored status |
|---|---|---|
| success with an order id and a matching echo | exit 0 | `placed` |
| success with an order id but an echo that differs | exit 6, `ORDER PLACED (orderId N) but ...`; stderr JSON holds `orderId` | `placed_mismatch` |
| success without an order id, or a reply that cannot be read | exit 6, `place state unknown ...` | `unknown` |
| error that says the preview id is expired or invalid | exit 2 `preview expired, re-preview` | `expired` |
| other 4xx API error | exit 6 | `failed` |
| 401, token rejected, rate limit | exit 3 or 4 (nothing was processed) | `failed` |
| HTTP 5xx (busy 100, maintenance 670, other) | exit 5 or 6, reason starts `place state unknown ...` | `unknown` |
| network error, timeout, command deadline | exit 7, reason starts `place state unknown ...` | `unknown` |

After `unknown` or `placing`, run `woden-etrade orders` and look for the order before any new preview. The watchdog (hard stop) also says `place state unknown`.

Output (`data`): `orderId, previewId, placedTime, account (masked), order (same fields as preview), messages, clientOrderId`.

### `orders`

```
woden-etrade orders --account LAST4 [--status OPEN|EXECUTED|CANCELLED|INDIVIDUAL_FILLS|CANCEL_REQUESTED|EXPIRED|REJECTED]
    [--from YYYY-MM-DD --to YYYY-MM-DD] [--symbol SYM]
```

Reads the order list, all pages (follows `marker`). `--from` and `--to` go together. A failed page prints nothing on stdout (the rule of every paged read). One row per order leg: `orderId, status, placedTime, executedTime, symbol, type, right, strike, expiry, action, quantity {ordered, filled}, limitPrice, priceType, averageExecutionPrice, term, leg, legs, source, asOf`. Orders placed outside this tool, with several legs, show one row per leg.

### `cancel`

```
woden-etrade cancel --account LAST4 --order-id N
```

One PUT with `CancelOrderRequest {orderId}`. No retry. The reply must name the same order id. Output: `orderId, cancelTime, account (masked), messages`. A 5xx, network error or timeout is `cancel state unknown: run `woden-etrade orders` to see the order status`.

## Preview to place life cycle

```
preview ok ──> unused ──place──> placing ──> placed
                 │                   ├──────> placed_mismatch
                 │                   ├──────> failed
                 │                   ├──────> expired     (E*TRADE says the id is dead)
                 │                   └──────> unknown     (result not known)
                 └──(older than 170 s)──> expired
```

A status never goes back to `unused`. To try again, run `preview` again (a new preview id and a new client order id).

## Exit codes (orders)

| Code | Orders meaning |
|---|---|
| 0 | done |
| 2 | usage: a rule break, an unknown, used, expired or unknown-state preview id, a bad option |
| 3 | login needed |
| 4 | rate limited |
| 5 | E*TRADE not available (for `place`: state unknown) |
| 6 | API error, preview echo mismatch, order placed with a different echo, place reply without an order id |
| 7 | network error or timeout (for `place`: state unknown) |

## What Woden must show Mauricio (yes / no / edit)

Show every field before the question. Take them from the `preview` output. Never show or invent any other value.

* Symbol, type (`EQ` or `OPTN`), and for options: right (call or put), strike, expiry.
* Action (`BUY_OPEN`, `SELL_CLOSE`, `BUY`, `SELL`), quantity, limit price, term (`DAY` or `GTC`).
* Estimated total (`estimate.total`), commission (`estimate.commission`), order value (`estimate.totalOrderValue`), each with its `asOf`.
* Every item of `messages` (code, type, description). Do not drop a warning. A concentrated-position warning is one of them.
* The masked account (`****1234`) and `expiresAt`. The preview dies at `expiresAt` (170 s after the call). Ask for the answer inside that time, or run `preview` again.

Answers:

* **yes**: run `scripts/gate_order.py` with the same order and no `--dry-run` (it previews, logs the gate record and runs `place --preview-id <previewId> --gate-token <token>` once). A bare `place` is refused. Report `orderId`. Then run `orders --account LAST4 --status OPEN` to confirm.
* **no**: do nothing. The preview dies by itself. Do not run `place`.
* **edit**: ask which field changes (strike, expiry, quantity, limit price). Never guess. Then run `preview` again and ask again.

If `place` exits 2 with `preview expired, re-preview`, run `preview` again and ask Mauricio again. If `place` exits 5, 6 or 7 with `place state unknown`, do not preview again. Run `orders` first.

## Files

* `src/woden_etrade/orders.py`: payload builder, echo check, the four operations.
* `src/woden_etrade/previews.py`: the local preview store and its status rules.
* `src/woden_etrade/http.py`: the (method, path) allowlist, JSON body, `retry=False` for `place` and `cancel`.
* `src/woden_etrade/signing.py`: signs the HTTP method, the URL and the OAuth parameters. A JSON body is not signed.
* `tests/test_orders_gate.py`: the tests that keep the hard rules true.
