# woden-tools

Read-only tools for the Woden bot. First tool: `woden-etrade`, a read-only E*TRADE command-line client.

- It reads accounts, balances, positions, quotes, option chains and transactions.
- It has no code, path or payload for any write call. The HTTP client sends GET only, to a fixed allowlist.
- Every command starts, does its job and exits. There is no daemon, no database and no background process.
- No GitHub remote and no push without Mauricio's yes.
- The browser auto-login is a separate lane. This lane gives it three functions (see "Login hook").

## Install

```
uv sync
uv run woden-etrade --help
uv run pytest
```

Python 3.12 or newer. Runtime dependencies: `requests`, `requests-oauthlib`, `keyring`, `tzdata`. Dev: `pytest`.

## Secrets

All secrets live in the Windows Credential Manager, read through `keyring`, service `woden-etrade`.

| Name | Content |
|---|---|
| `ETRADE_CONSUMER_KEY` | production consumer key |
| `ETRADE_CONSUMER_SECRET` | production consumer secret |
| `ETRADE_ACCESS_TOKEN` | one JSON value: `oauth_token`, `oauth_token_secret`, `obtained_at`, `expires_at`, `last_renew_at` (timezone-aware ISO strings) |

- There is no file or environment fallback. If keyring fails, the tool exits with code 9.
- The tool never prints or logs a key, token, secret, verifier, `Authorization` header or signed URL.
- Error output holds fixed words plus the E*TRADE error code. It never holds a response body.

## Commands

Run as `uv run woden-etrade <command>`. Every command takes `--timeout SECONDS` (hard deadline, default 60).

| Command | E*TRADE call | Notes |
|---|---|---|
| `accounts` | `/v1/accounts/list` | list of accounts |
| `balance --account LAST4` | `/v1/accounts/{key}/balance` | `cashBuyingPower`, `optionLevel`, `accountMode`; a missing field is `null`, never 0 |
| `portfolio --account LAST4` | `/v1/accounts/{key}/portfolio` | `view=COMPLETE` (greeks, IV), all pages |
| `quotes SYM [SYM ...]` | `/v1/market/quote/{symbols}` | 25 symbols per call; flags `DELAYED`; missing symbol gives exit 10 |
| `expirations SYM` | `/v1/market/optionexpiredate` | `expiryType=ALL` (weeklies included) |
| `chains SYM --expiry YYYY-MM-DD [--strike-near N] [--strikes N] [--type CALL\|PUT\|CALLPUT]` | `/v1/market/optionchains` | always `priceType=ALL`, `includeWeekly=true`, `skipAdjusted=true`; output has `pairsReturned` |
| `transactions --account LAST4 [--start D] [--end D] [--max N]` | `/v1/accounts/{key}/transactions` | 50 per page, follows `marker`; `--max` cuts the output and sets `truncated` |
| `renew` | `/oauth/renew_access_token` | resets the 2-hour idle timer |
| `status` | none | token state; no network call |

`--account` takes the last 4 digits of the account number. The tool resolves the account key itself. No match, or more than one match, is a usage error (exit 2).

### Output

Success: one JSON object on stdout, exit 0, only when the data is complete.

```
{"ok": true, "command": "accounts", "asOf": "2026-10-12T10:00:00-04:00", "data": ..., "warnings": []}
```

Failure: nothing on stdout. One JSON line on stderr and a non-zero exit code.

```
{"ok": false, "error": "login_needed", "reason": "no access token stored; login needed"}
```

The `reason` text is short and safe to send to Telegram.

The one exception: `quotes` with a symbol that E*TRADE does not return. Stdout then holds the envelope with `"ok": false, "complete": false, "missing": [...]` and the exit code is 10. No other case prints stdout on a non-zero exit.

Masking applies to all output, at every depth: `accountId` shows as `****1234`, `accountIdKey` is removed, and account keys inside URL strings are replaced.

`status` always exits 0 when it can read the keyring. Read `data.state`:

| State | Meaning |
|---|---|
| `ACTIVE` | token is usable |
| `IDLE_RISK` | more than 110 minutes since the last renew; run `renew` now |
| `DEAD` | past 23:55 New York time, or past `expires_at`; a browser login is needed |
| `NO_TOKEN` | no token stored, or the stored value is unreadable |

Data calls also reset the idle timer, but only `renew` and a new login update `last_renew_at`. So `IDLE_RISK` can show after a busy hour. A `renew` fixes it.

## Exit codes

Defined once, in `src/woden_etrade/config.py`.

| Code | Meaning |
|---|---|
| 0 | ok |
| 2 | usage error |
| 3 | login needed (no token, dead token, token rejected) |
| 4 | rate limited |
| 5 | E*TRADE not available (HTTP 500 with code 100, or code 670 maintenance) |
| 6 | other API error |
| 7 | network error or timeout (including the command deadline) |
| 8 | login failure (reserved for the browser login lane) |
| 9 | config or secret missing, or keyring failure |
| 10 | partial data (`quotes` only) |

## Token model

- The 2-hour clock is an idle timer. Any API call resets it. `GET /oauth/renew_access_token` also resets it, with no browser. It returns only a text line, not a new token.
- Midnight US Eastern is a hard expiry. Only a full browser login recovers it. The tool uses `America/New_York`, never Chicago. `expires_at` is the next New York midnight and is correct on DST change days.
- The tool treats the token as dead from 23:55 New York time.
- `oauth_problem=token_expired` or HTTP 401 from E*TRADE wins over the clock.
- A data call that gets HTTP 401 runs one renew and one retry. If that fails, the exit code is 3.
- A failed renew never changes or deletes the stored token.

## Errors and retries

| E*TRADE reply | Behavior |
|---|---|
| HTTP 500, code 100 | backoff and retry up to 3 times (exponential, with jitter), then exit 5 |
| HTTP 500, code 670 | retry up to 2 times, then exit 5 with reason "maintenance" |
| HTTP 400 HTML, "exceeded the rate limit" | retry up to 2 times, then exit 4 |
| HTTP 400 HTML, `oauth_problem=token_expired` or `token_rejected` | no retry, exit 3 |
| HTTP 400 HTML, other `oauth_problem` | no retry, exit 6 |
| HTTP 401 | renew once, retry once, then exit 3 |
| HTTP 204 | a complete, empty result |
| HTTP 200 that is not JSON | exit 6 |
| network error or timeout | retry once, then exit 7 |

- Pacing: at most 2 requests per second to `/v1/accounts/*` and 4 per second to `/v1/market/*`. Pacing holds inside one command. Two commands started at the same moment do not share a limiter.
- Each request has a connect timeout of 10 s and a read timeout of 20 s, shortened to fit the command deadline.
- The command deadline (default 60 s) covers all retries and backoff. A watchdog thread ends the process with exit code 7 if the deadline fails to stop a slow call. The thread is stopped and joined before exit.
- E*TRADE turns a one-element array into a bare object. All array reads go through `as_list()`.
- Option symbols keep literal colons in the URL path (`AAPL:2026:10:16:CALL:230`).

## Schedule `renew`

Run `renew` about every 75 minutes while the PC is awake. This gives two tries inside the 2-hour idle window. Example for Windows Task Scheduler (not installed by this repo; times are PC local time):

```
schtasks /Create /TN "woden-etrade-renew" /SC MINUTE /MO 75 /ST 07:30 /ET 15:30 ^
  /TR "cmd /c cd /d C:\Users\you\Documents\dev\code\woden-tools && uv run woden-etrade renew --timeout 45"
```

- Exit 0: the token is alive. Do nothing.
- Exit 3: the token is dead or rejected. The login lane must run a browser login.
- Exit 5, 7: E*TRADE or the network is down. Try again at the next slot.
- Do not run `renew` against a dead token on purpose: `renew` exits 3 at once, with no network call, from 23:55 New York time.

## Login hook (for the browser login lane)

`woden_etrade.oauth` exposes three functions. There is no `login` command in this lane.

```python
from woden_etrade import oauth

request_token, request_secret, authorize_url = oauth.get_request_token()
# ... the browser opens authorize_url, logs in, reads the verifier ...
stored = oauth.exchange_verifier(request_token, request_secret, verifier)  # saves the token
oauth.renew()
```

Rules for the caller:

- The authorize URL holds the consumer key and the request token. Do not log it. The request token lives 5 minutes.
- Errors are `woden_etrade.errors.ETradeError` subclasses. Each has `.name`, `.reason` and `.exit_code`. Exit code 8 (login failure) is for the caller to use.
- Print errors with `woden_etrade.output.write_error(error.name, error.reason)`. It scrubs known secrets.

## Scale check

Numbers use the 0.4 s round trip seen in the live probe in note 22, and the pacing floor of 0.5 s per accounts call and 0.25 s per market call.

| Command | Requests | Typical time | Worst case against the 60 s deadline |
|---|---|---|---|
| `accounts` | 1 | 0.5 s | 4 attempts at 500/100 cost about 7 to 10 s of backoff; timeouts end at 60 s with exit 7 |
| `balance` | 2 (list, balance) | 1 s | same |
| `portfolio` | 1 + pages (50 positions each) | 200 positions: 5 requests, about 5 s | 60 s fits about 65 pages (3,000+ positions) |
| `quotes` | ceil(symbols / 25) | 100 symbols: 4 requests, about 3 s | 500 symbols: 20 requests, about 13 s |
| `expirations`, `chains` | 1 | 0.5 s | same as `accounts` |
| `transactions` | 1 + pages (50 each) | 1,000 rows: 21 requests, about 19 s | 60 s fits about 65 pages (3,200 rows). A longer history needs `--timeout 120` or a date range |
| `renew` | 1 | 0.5 s | same as `accounts` |
| `status` | 0 | instant | instant |

A 401 adds 2 requests (renew, retry). The hourly limits (7,000 accounts, 14,000 market) are far above any one command.
