# woden-tools

Tools for the Woden bot. First tool: `woden-etrade`, an E*TRADE command-line client. It reads, and it places LIMIT orders in two steps (preview, then place a stored preview).

Second tool: `woden-data`, free market data with no API key (bars, technicals, scan). See the section "woden-data" at the end of this file.

- It reads accounts, balances, positions, quotes, option chains and transactions.
- Its only write calls are the four order commands (see "Orders"). The HTTP client sends only the (method, path) pairs on a fixed allowlist: every read is GET, and the writes are `POST .../orders/preview`, `POST .../orders/place` and `PUT .../orders/cancel`.
- Every command starts, does its job and exits. There is no daemon, no database and no background process.
- No GitHub remote and no push without Mauricio's yes.
- `login` gets a new access token with a Playwright browser flow and no typed input (see "Login").

## Install

```
uv sync
uv run woden-etrade --help
uv run pytest
```

Python 3.12 or newer. Runtime dependencies: `requests`, `requests-oauthlib`, `keyring`, `tzdata`, `playwright`. Dev: `pytest`.

`login` uses the installed Microsoft Edge. Do not run `playwright install`: the default path needs no downloaded browser.

## Secrets

All secrets live in the Windows Credential Manager, read through `keyring`, service `woden-etrade`.

| Name | Content |
|---|---|
| `ETRADE_CONSUMER_KEY` | production consumer key |
| `ETRADE_CONSUMER_SECRET` | production consumer secret |
| `ETRADE_ACCESS_TOKEN` | one JSON value: `oauth_token`, `oauth_token_secret`, `obtained_at`, `expires_at`, `last_renew_at` (timezone-aware ISO strings) |

The web login for `login` is a Windows generic credential, not a keyring password entry:

| Target | Content |
|---|---|
| `woden-etrade-web` | user name = E*TRADE web user name, password = E*TRADE web password. Mauricio adds it. The tool reads it with `keyring.get_credential("woden-etrade-web", None)` |

- There is no file or environment fallback. If keyring fails, the tool exits with code 9.
- The tool never prints or logs a key, token, secret, verifier, `Authorization` header or signed URL.
- Error output holds fixed words plus the E*TRADE error code. It never holds a response body.

## Secrets on the server

A server with nobody logged in can encrypt only inside a scheduled task with a stored Windows password. An SSH session cannot. The values go there through a named pipe:

1. Server, one time: a task `Woden-SecretPut` (stored password, no trigger) with the action `<venv>\Scripts\python.exe -I -m woden_etrade.cli secrets serve`.
2. This PC: `woden-etrade secrets push --start-task Woden-SecretPut` reads the 4 values, then starts `ssh` and writes all lines at once.
3. Server, SSH session: `secrets relay` reads stdin to the end and starts the task.
4. Server, task: `secrets serve` owns `\\.\pipe\woden-etrade-secrets` (current user only, one client, no remote client).
5. It stores each item in the encrypted store file, reads it back, answers with a proof, then exits (no client in 120 s: exit 3).
6. `push` checks each proof and prints `NAME stored=True|False proof_ok=True|False`. Exit 0 only when all are true.

Rules:

- A value is never on a command line and never printed. Do not write your own script that prints one.
- Prove the path first with a dummy: `woden-etrade secrets push --test-item TEST_X=dummy --start-task Woden-SecretPut` (reads no real secret). `--dry-run` prints the names only and opens no connection.
- Allowed names: `ETRADE_CONSUMER_KEY`, `ETRADE_CONSUMER_SECRET`, `ETRADE_WEB_USERNAME`, `ETRADE_WEB_PASSWORD`, `TEST_*`. `ETRADE_ACCESS_TOKEN` only with `--allow-token` on both `push` and the task's `serve`.
- `woden-etrade secrets check [--names ...]` prints `present=True|False store=dpapi|keyring|none|unreadable`. Exit 0 when all are present and readable. In a server SSH session the store is `unreadable`: run `check` in a stored-password task.
- A failed write of the encrypted store file is an error (exit 9). `WODEN_ETRADE_DPAPI_FILE` overrides the file path (tests and proofs only).
- Proof on a PC, no server: `uv run python scripts/proof_secret_pipe.py`.

Trusted browser profile (no SMS code on the server). Edge wraps its cookie key with DPAPI of one user on one machine:

1. Close Edge on both profiles. Copy `var/browser-profile`: `Local State` and, in `Default`, `Network`, `Local Storage`, `Session Storage`, `IndexedDB`, `WebStorage`, `Service Worker`, `Preferences`, `Secure Preferences`.
2. **Do not start Edge or `login` on the copy before step 3: Edge replaces the key it cannot read and deletes the cookies.**
3. This PC: `woden-etrade secrets push-browser-key --start-task Woden-SecretPut` -> `EDGE_PROFILE_KEY stored=True proof_ok=True cookies_good=N/N` (`serve --browser-profile <dir>` when the copy is not in `<repo>/var/browser-profile`).
4. Server, stored-password task: `woden-etrade secrets check-browser-key` -> `key=readable cookies_good=N/N`. App-bound (`v20`) cookies are refused: this method does not work for them.
5. Proof on a PC with a temp profile and Edge, no server: `uv run python scripts/proof_browser_key.py`.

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
| `straddle SYM --earnings YYYY-MM-DD [--time BMO\|AMC\|unknown]` | quote, `optionexpiredate`, `optionchains` | ATM straddle at the expiry that brackets the earnings date (see "Earnings straddle") |
| `straddles --from-file PATH [--days N] [--store] [--db PATH]` | same, per row | one snapshot per earnings row; `--store` appends to SQLite |
| `transactions --account LAST4 [--start D] [--end D] [--max N]` | `/v1/accounts/{key}/transactions` | 50 per page, follows `marker`; `--max` cuts the output and sets `truncated` |
| `preview --account LAST4 --symbol SYM --type EQ\|OPTN [--right CALL\|PUT --strike N --expiry D] --action A --qty N --limit P --term DAY\|GTC` | `.../orders/preview` (POST) | previews one LIMIT order, places nothing (see "Orders") |
| `place --preview-id ID` | `.../orders/place` (POST) | places the stored preview, once, no retry (see "Orders") |
| `orders --account LAST4 [--status S] [--from D --to D] [--symbol SYM]` | `.../orders` | order list with status and fills, all pages |
| `cancel --account LAST4 --order-id N` | `.../orders/cancel` (PUT) | cancels one order, once, no retry |
| `renew` | `/oauth/renew_access_token` | resets the 2-hour idle timer |
| `login [--headed] [--assist] [--mode headless\|hidden\|auto] [--force] [--timeout N] [--browser msedge\|chrome\|chromium] [--debug]` | `/oauth/request_token`, `/oauth/access_token` (or `renew`) | renew first, then a browser login (see "Login") |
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
| 8 | login failure (`login` only; the reason says what failed) |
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

## Orders

`preview` asks E*TRADE to price one order and stores the answer in `var/etrade-previews.sqlite`. `place --preview-id ID` sends exactly that stored order, once. There is no one-step path, no market order, no multi-leg order. Equity and single-leg option orders only; price type is always LIMIT; `place` takes a preview id and nothing else; a preview lives 170 s; a `place` that times out marks the preview `unknown` and is never retried. Commands, rules, life cycle and the fields Woden must show Mauricio: `docs/woden-etrade-orders.md`.

## Earnings straddle

`straddle` and `straddles` snapshot the at-the-money straddle at the expiry that brackets an earnings date: BMO takes the first expiry on or after the date, AMC and unknown take the first expiry after it. `straddles` reads `SYM YYYY-MM-DD [BMO|AMC]` lines or the JSON of `woden-data earnings`, keeps rows within `--days` (default 14), and `--store` appends them to `var/etrade-snapshots.sqlite`. Both are read-only and need a live token. Full rules and the collector call: `docs/woden-etrade-straddle.md`.

## Schedule `renew`

Run `renew` about every 75 minutes while the PC is awake. This gives two tries inside the 2-hour idle window. Example for Windows Task Scheduler (not installed by this repo; times are PC local time):

```
schtasks /Create /TN "woden-etrade-renew" /SC MINUTE /MO 75 /ST 07:30 /ET 15:30 ^
  /TR "cmd /c cd /d C:\Users\you\Documents\dev\code\woden-tools && uv run woden-etrade renew --timeout 45"
```

- Exit 0: the token is alive. Do nothing.
- Exit 3: the token is dead or rejected. Run `login`.
- Exit 5, 7: E*TRADE or the network is down. Try again at the next slot.
- Do not run `renew` against a dead token on purpose: `renew` exits 3 at once, with no network call, from 23:55 New York time.

## Login

`woden-etrade login [--headed] [--assist] [--mode headless|hidden|auto] [--force] [--timeout N] [--browser msedge|chrome|chromium] [--debug]`

Steps:

1. **Renew first.** If a stored token is not past its expiry, `login` calls `renew`. If that works, it prints the envelope with `"method": "renew"` and exits 0. No browser starts. `--force` skips this step. If E*TRADE refuses the renew (login needed), the browser step runs. Other renew errors (maintenance, network) end the command with their own exit code.
2. **Web credential.** `login` reads `woden-etrade-web` from the Credential Manager. Missing: exit 9, reason `web credential woden-etrade-web not found`. No E*TRADE call and no browser start happen before this check.
3. **Request token.** One call to `/oauth/request_token`. The authorize URL holds the consumer key and the request token. It is never printed.
4. **Browser.** Playwright `launch_persistent_context` with the profile folder `var/browser-profile/` (gitignored), the installed Edge (`channel="msedge"`). Without `--headed` the run is unattended: see "Modes". `--headed` shows the window. `--browser` picks `msedge`, `chrome` or `chromium` (`chromium` needs `playwright install chromium`; the other two use the installed browser).
5. **Log on.** The tool types the user name and password with real key events, one key at a time, with a random delay of 60 to 160 ms per key and a pause of 0.3 to 0.8 s between the two fields and before the click (`clock.uniform`, so tests replace it). It never sets a field value by script: E*TRADE rejects untrusted input (note 22, section 3.2). It clicks the log on button. The tool types and submits the credential **at most one time** per run. A visible password field always means the log on form, even if the page also shows an error element. A login error counts only after the submit, and only when it shows on 2 polls in a row.
   **Busy wait.** After the submit E*TRADE may keep processing: the form stays, the log on button is disabled (`disabled`, `aria-disabled`, `aria-busy`) or a spinner shows (`busy` candidates in `SELECTORS`). The tool then waits up to 90 s (`MAX_BUSY_SECONDS`). It never types or submits again. Busy time does not count for the 15 s "form still shown" limit; only time with the form shown and not busy counts. Step `busy_seen` marks it. Busy longer than 90 s: reason `login still processing 90 s after submit (E*TRADE did not answer; bot check?)`.
6. **Second factor (SMS code).** After the log on, E*TRADE shows page A ("Help us confirm your identity", a masked phone number, a "Send code" button). Nothing is sent until "Send code" is clicked. Then page B shows the field "Verification code", a "Resend code" link, the choice "Would you like to save this device?" ("Yes, save this device." is the default) and a "Submit" button.
   - **Headless and hidden:** the tool does not click "Send code" (nobody can type the code). Exit 8 at once, reason ``2FA needed (SMS code): run `woden-etrade login --headed` one time and type the code in the window``.
   - **Headed:** the tool clicks "Send code" **one time** per run (step `send_code_clicked`; `send_code` in `SELECTORS`). It never clicks "Resend code". Assist mode never clicks it.
   - **The tool never types the SMS code and never clicks "Submit" on page B. It does not change the "save this device" choice. You do.**
   - **Hint** (stderr, one line, once). Button clicked: `2FA: E*TRADE sent an SMS code to your phone. Type the 6-digit code in the browser window, keep 'Yes, save this device', then click Submit.` Button not found: `2FA: in the browser window click 'Send code', type the 6-digit SMS code, keep 'Yes, save this device', then click Submit.`
   - **Window.** The tool raises the window one time, at the start (the window check). It does not raise it again at the 2FA step.
   - **"Save this device".** The tool does not touch it. It stays as E*TRADE sets it (default: yes).
   - **Deadline.** If you do not enter the code before the timeout: reason `2FA: SMS code not entered in the browser window before the timeout of N s`.
   - **Debug.** After "Send code" is clicked (or when the code field shows), `--debug` takes no more progress screenshots and no final screenshot, because a screenshot could show the code. The note says `screenshot: skipped (2FA code page)`. Screenshots of page A are fine.
7. **Accept and verifier.** The tool clicks Accept. Only after that click does it look for the verifier. The verifier page can use the words "verification code", so after Accept the verifier check wins over the 2FA check. After Accept, a page with no verifier and no code field is never a 2FA page: the tool keeps polling. The tool reads the verifier in tiers. The format is `^[A-Z0-9]{5}$`, except for the narrow candidates of tier a. A tier counts only when it gives exactly **one** distinct value. With two or more values the tool goes to the next tier. If no tier gives one value, the page is not known yet.
   - **Tier a, an `<input>` or `<textarea>` value.** First the narrow candidates (`input#verifierCode`, `name=verifier`, `name=oauth_verifier`; 4 to 8 letters or digits). Then any text field that is not a 2FA code field (`verifier_input` in `SELECTORS`).
   - **Tier b, a plain-text element.** A visible element with no child element, outside `a`, `button`, `nav`, `header`, `footer`, `select` and `label`. Its own trimmed text must be the token.
   - **Tier c, the visible body text.** A token that follows the word code, verifier or verification within 100 characters. The text "E*TRADE" (any case) is removed first, so "TRADE" is never a token.
   - **Wait.** After Accept the tool waits up to 30 s for the verifier. Then it fails with `verifier not found on page`.
   Then it calls `/oauth/access_token`. The core stores the token.
8. **Log out and close.** In `finally`, on success and on failure: web logout, then close the context and stop Playwright, then kill any child process that is still alive. A failed web logout after a stored token is a warning, not a failure.

Success (stdout, exit 0). `method` is `browser`, `assist` or `renew`. A browser or assist login adds `mode` (`headless`, `hidden` or `headed`: the mode of the run that logged in). The keys are at the top level and also in `data`:

```
{"ok": true, "command": "login", "asOf": "...", "data": {"method": "browser", "expiresAt": "2026-10-13T00:00:00-04:00", "mode": "headless"}, "method": "browser", "expiresAt": "2026-10-13T00:00:00-04:00", "mode": "headless", "warnings": []}
```

The output never holds the token, the verifier, the user name, the password or the authorize URL.

### Modes (unattended login)

| Mode | What it is |
|---|---|
| `headed` | `--headed` or `--assist`. A visible window. The only mode that clicks "Send code". |
| `headless` | No window. The user agent has no "Headless" mark (see below). |
| `hidden` | A normal headed Edge window that nobody sees and that takes no focus. It starts off screen (`--window-position=-32000,-32000`) and the tool hides every window of the run with win32 `ShowWindow(SW_HIDE)`. A watcher thread hides each new window while the browser starts, so no window shows and no taskbar button stays. The tool never raises the window and never calls `SetForegroundWindow`. The window check (`window_visible`) does not run. Extra switches keep the hidden page live (`--disable-features=CalculateNativeWinOcclusion`, `--disable-backgrounding-occluded-windows`, `--disable-renderer-backgrounding`, `--disable-background-timer-throttling`). |

`--mode headless|hidden|auto` picks the unattended mode (default `auto`). `--mode` with `--headed` or `--assist` is a usage error (exit 2).

- **`auto` = fallback rule.** Try headless. If the **first navigation** fails with a browser or network error, **before anything was typed**, the tool closes that browser and tries **one time** more in `hidden` mode in the same command (new browser start, same request token). Nothing is typed twice: the credential is typed at most one time per command. After the credential was typed, a browser error never starts a second try. `--mode headless` and `--mode hidden` never fall back.
- **Trace.** `steps` shows both tries: `browser_started`, `navigation_failed`, `fallback_hidden`, `browser_restarted`. A failure also holds `"modes": ["headless", "hidden"]` (one entry per browser start). The debug note has `mode: headless, hidden`.
- **2FA in an unattended mode** fails at once with the 2FA reason (exit 8). The tool never clicks "Send code" there and nobody is prompted.
- **User agent in headless.** Headless Edge sends `HeadlessChrome/<ver>` in `User-Agent` and `navigator.userAgent`. Some edge networks drop such a request. The tool reads the real user agent of the installed browser with one short headless start (`Browser.getVersion`; no version is hard-coded), replaces `HeadlessChrome` with `Chrome`, and starts the browser with `--user-agent=<that>`. `Sec-CH-UA` already holds the same brands as the headed browser. `navigator.webdriver` is `false` in every mode. No other fingerprint change and no script injection. If the read fails, the run goes on with the default user agent.
- **Proof.** `uv run python scripts/proof_window_visible.py --mode hidden` starts the real driver in hidden mode on `about:blank` and prints the win32 facts (visible false, rectangle off every monitor, foreground window not moved, no process left). `uv run python scripts/proof_fake_flow.py --mode headless|hidden` runs the real flow against a local fake page (login, Accept, verifier). `scripts/proof_browser_cleanup.py --mode hidden` proves the close and the watchdog path.

### Browser launch and window

- Launch: `launch_persistent_context` with the installed Edge and the dedicated profile `var/browser-profile/`. Arguments: `--no-first-run`, `--no-default-browser-check`, `--disable-blink-features=AutomationControlled`. Playwright's default `--enable-automation` is dropped (`ignore_default_args`). Headed adds `--window-position=80,80` and `--window-size=1280,900`. Headless adds `--user-agent` (the installed browser's own, with no "Headless" mark); hidden adds the arguments of "Modes". No other stealth code, no script injection.
- **Window check (headed and assist).** Before the tool opens E*TRADE, it forces the browser windows to show (restore, move to the primary monitor, bring to the top, foreground on a best-effort basis) and checks them with win32: visible, not minimized, on a monitor. Step `window_visible` in `steps`. If no window passes, exit 8, reason `browser window is not visible on the desktop (start the command from your own PowerShell)`. Nothing was opened and nothing was typed.
- A window can be visible and still behind other windows. The tool raises it to the top one time, at the start, but Windows may refuse the keyboard focus for a process that a background agent started.
- Proof: `uv run python scripts/proof_window_visible.py` prints the session id, window station and desktop, STARTUPINFO flags, job membership and each browser window. It exits 0 only if a window is visible, not minimized and on a monitor.
- **If the window does not show when an agent starts the command, run it yourself:** `powershell -File scripts/run3.ps1`. It changes to the repo root, runs `uv run woden-etrade login --headed --debug`, and prints the exit code and the last stderr line only.

### First run

Run this one time on the PC, at the desk, before the first scheduled run:

```
uv run woden-etrade login --headed --force
```

When the window shows the 2FA step, the tool clicks "Send code". E*TRADE texts a 6-digit code to your phone. Type the code in the window, keep "Yes, save this device", and click Submit. The browser profile in `var/browser-profile/` keeps the "trusted device" state, so later headless runs may skip the prompt. If E*TRADE asks for 2FA every day, headless `login` exits 8 each morning with the 2FA reason. Then the daily login needs a human, or a later design change.

The request token lives 5 minutes. Type the SMS code fast: a 2FA wait longer than that ends with `token exchange failed: E*TRADE rejected the verifier`. Run `login --headed` again.

### SMS code without a window

- **Variable.** `WODEN_ETRADE_SMS_CODE_FILE=<path>` changes one thing in an unattended run (headless, hidden, auto): at the 2FA page the tool does the step itself. Unset, or `--headed` / `--assist`: everything above stays as written. `WODEN_ETRADE_SMS_FIX_TEXT` replaces the fix text of the `token-watch` alert.
- **Helper.** `echo <code> | python -m woden_etrade.sms_code put --file <path>` reads the 6 digits from stdin (never argv) and writes the file for the current user only. Write it after the SMS arrives: the tool deletes an older file.
- **Time.** The tool clicks "Send code" only when at least 90 s remain before the deadline. It waits for the file until 30 s before the deadline. Use `--timeout 300`; the request token lives 5 minutes.
- **Rules.** One "Send code" click, never "Resend", one code, one "Yes, save this device", one "Submit". No second try. The code is never in a trace, log, error, debug file or screenshot. The file is overwritten and deleted when it is read, and removed again at the end of every run and at process exit. A killed process can leave it; the next run deletes it first.
- **At most 2 SMS in 24 hours.** The tool writes the time into `var/sms-sends.json` and flushes it before the click. With 2 sends in the last 24 hours it clicks nothing: `2FA: SMS limit reached (2 in 24 h); next allowed at <local time>; no code sent`. A damaged or unreadable log, or one that cannot be written, also stops the click. There is no override. `WODEN_ETRADE_SMS_SEND_LOG` is for tests only. The log counts only runs of this path in this checkout: not `--headed`, `--assist` or a click by hand.
- **Failure.** Every failure after the 2FA page has a reason that starts with `2FA`, so `token-watch` stops all retries. It also stops them after any failed login during which a send was logged (timeout or kill too). Steps: `send_code_clicked`, `sms_code_wait`, `sms_code_typed`, `sms_code_submitted`.
- **Unproven.** The `twofa_submit` and `save_device_yes` rows of `SELECTORS` are guesses; no live run used them. If the save choice is not found, the tool warns and submits with E*TRADE's own choice.

### Assist mode (`login --assist`)

Use it when the automatic log on fails or when you do not want the tool to type your credential.

```
uv run woden-etrade login --assist --force
```

What the tool does:

- It opens the E*TRADE authorize page in a headed window. `--assist` implies `--headed`. The deadline is 300 s (`--timeout N` changes it). Renew-first stays; `--force` skips it.
- It writes one line on stderr: `assist: log on by hand in the browser window; do not close it`.
- It **types nothing and submits nothing**. It does not read the web credential from the Credential Manager (the credential does not need to exist).
- It waits while the page is the log on form, a log on error, a 2FA step or a page it does not know. Only the deadline ends the wait.
- When an Accept button shows, the tool clicks it. If the page has no Accept button the tool can click, you click Accept yourself.
- After the Accept click it reads the verifier with the same tiers as the automatic flow (step 7). If you clicked Accept, the tool takes a verifier only when it has exactly 5 characters (capital letters or digits) and the same value shows on 4 polls in a row (2 s). A 6-digit 2FA code is never taken.
- It exchanges the verifier, stores the token, logs out of the web session and closes the browser. The envelope has `"method": "assist"`.

What you do:

1. Run the command. A browser window opens on the E*TRADE log on page.
2. Log on by hand in that window. If it asks for 2FA, click "Send code" yourself, type the SMS code and click Submit. The tool does not click "Send code" in assist mode.
3. Click Accept if the tool does not click it.
4. Do not close the window. If you close it, the run ends with exit 8, reason `assist: the browser window was closed`.

**The request token lives 5 minutes.** Log on and accept within that time. A later verifier ends with `token exchange failed: E*TRADE rejected the verifier`. Run the command again.

Deadline: reason `assist: no verifier before the timeout of N s` (exit 8, with `steps`).

With `--debug`, assist mode writes the debug note to `var/login-debug/` on success **and** on failure. It never saves a screenshot and never holds the page title, because you type the credential in the window. The note holds:

- `host`, `screenshot: skipped (assist)`, `states` and `steps` as before, and the `matched <key>` lines (table entries only);
- up to 30 changes of page state: `change N: <state> <host><path>`. It holds the URL host and path only. Never the query string, never a fragment. `changes dropped: N` shows if older changes fell off;
- for the keys `username`, `password`, `submit`, `login_error`, `twofa`, `send_code`, `accept`, `logout`: `count at login <key>` and `count at accept <key>`. They give, for each candidate in the `SELECTORS` table, the number of visible matches on the page when the page first showed the log on form, and again when it first showed the Accept page. Numbers only.

The note never holds page text, field values, the verifier, cookies or HTML. Use it to fix the `SELECTORS` table for the automatic flow.

### Failure contract

Any login failure: nothing on stdout, exit 8, one JSON line on stderr. `steps` lists how far the flow went. It holds names only, never page text. Names, in order: `browser_started` (the browser started; `browser_restarted` for the second try of `auto`), `navigation_failed` and `fallback_hidden` (`auto` only), `window_visible` (headed only), `opened`, `error_text_before_submit` (an error candidate was visible before anything was typed: static text, so a later error text cannot prove a rejection), `typed`, `submitted`, `busy_seen`, `twofa_seen`, `send_code_clicked`, `accept_clicked`.

```
{"ok": false, "error": "login_failed", "reason": "E*TRADE rejected the username or password", "steps": ["opened", "typed", "submitted"]}
```

`steps` shows if the credential was typed and submitted. A reason like `login form not found (page changed?)` with `"steps": ["opened"]` means nothing was typed.

| Reason | Meaning |
|---|---|
| `login form not found (page changed?)` | the first page has no log on form |
| `E*TRADE rejected the username or password` | after the submit only: an error text on 2 polls in a row. Never given when `steps` has no `submitted`, and never when `steps` has `error_text_before_submit` |
| `login form still shown 15 s after submit (rejected or page changed)` | the log on form stays 15 s after the submit, not busy (slow path; also the only way to fail when `error_text_before_submit` is in `steps`) |
| `login still processing 90 s after submit (E*TRADE did not answer; bot check?)` | the form stayed busy (disabled button or spinner) for 90 s after the submit |
| `browser window is not visible on the desktop (start the command from your own PowerShell)` | a headed or assist run: no browser window is visible on a monitor. Exit 8 before E*TRADE opens |
| ``2FA needed (SMS code): run `woden-etrade login --headed` one time and type the code in the window`` | a headless run met the 2FA step. It sends no SMS |
| `2FA: SMS code not entered in the browser window before the timeout of N s` | a headed run waited in the 2FA step until the deadline |
| `Accept button not found` | the authorize page has no Accept button |
| `verifier not found on page` | no single verifier on the page 30 s after the Accept click |
| `page after login not recognised (page changed?)` | a page the table does not know |
| `token exchange failed: ...` | E*TRADE rejected the verifier, or the reply was bad |
| `browser could not start (msedge)` | the browser is not installed, or Playwright failed |
| `browser error (ClassName: message)` | a browser or driver error. The message is the first line only, with every URL cut to scheme, host and path (no query, no fragment), every registered secret scrubbed, white space collapsed, at most 160 characters. Example: `browser error (Error: Page.goto: net::ERR_HTTP2_PROTOCOL_ERROR at https://us.etrade.com/e/t/etws/authorize)` |
| `timeout after N s` | the deadline passed |
| `assist: no verifier before the timeout of N s` | an assist run got no verifier before the deadline |
| `assist: the browser window was closed` | you closed the assist window |

The other exit codes of the core stay: 9 (secret or config), 5 (E*TRADE not available), 7 (network). A failed login never changes or deletes a stored token: the core writes the token only after E*TRADE accepts the verifier.

### Selectors

E*TRADE changes its pages without notice (note 22, section 6.6). All selectors and URL patterns are in one table at the top of `src/woden_etrade/login.py` (`SELECTORS`, `AUTHORIZE_PATH`, `LOGOUT_URLS`). Each step has several candidates (by name, label, role, id, button text). **No live run has happened yet. The table is a first guess.** After the first live run, fix a selector in that one place. The logout URLs are guesses; a wrong one gives the warning `web logout failed`.

`--debug`: on failure, `login` saves a note (`.txt`) and a screenshot (`.png`) to `var/login-debug/` (gitignored). Never the page HTML. The note holds facts only, no secret:

- `host`, and `title` (scrubbed);
- `screenshot: saved`, `skipped (after Accept)` or `skipped (2FA code page)`: no screenshot after the Accept click (the verifier can be on the page) and none once the SMS code page shows (a typed code can be on the page);
- `states`: the last 10 page states seen (one entry per change);
- `steps`: the steps that ran (same names as in the stderr line);
- `busy seconds`: how long the page was busy after the submit (only if it was);
- `matched <key>: <kind> <value>`: for each selector key, the `SELECTORS` table entry that matched. It is a table entry, never page text and never a field value. Keys: `username`, `password` (step `typed`), `submit` (`submitted`), `twofa` (`twofa_seen`), `send_code` (`send_code_clicked`), `accept` (`accept_clicked`), `login_error`, `verifier`.

**Page structure after Accept.** If a run fails after the Accept click, the note also holds up to 60 lines `element: <tag> id=<id> name=<name> class=<class> length=<n> shape=<shape>` for the visible elements with no child element and for the `input` and `textarea` fields. `id`, `name` and `class` are cut to 40 characters. `length` is the length of the text or value. `shape` has at most 12 characters: a letter is `A`, a digit is `9`, any other character is `-`. **It holds no text and no value**, so the verifier never reaches a file. Use it to fix the `SELECTORS` table or the tiers after one failed run.

**Progress screenshots.** With `--debug`, between the submit and the Accept click (and before the SMS code page shows), the tool also saves a screenshot every 10 s: `<stamp>-s<NN>.png`, NN = seconds after the submit. It never saves one after Accept and never in assist mode. At most 12 files per run: 10 progress screenshots, the note and the final screenshot (the three share one `<stamp>`).

**The screenshots of a log on page can show the typed user name** (the password field is masked). Do not share `var/login-debug/`. Off by default.

### Time limits and processes

- Deadline: 180 s unattended (headless, hidden, auto; both tries share it), 300 s headed. `--timeout N` changes it. The reason is `timeout after N s`.
- A watchdog thread ends the run 10 s after the deadline (`LOGIN_WATCHDOG_GRACE`) if the flow hangs. It kills the child process tree (Playwright driver, browser and helpers) and exits with 8 and the same reason. The 10 s leave time for the web logout and the browser close.
- After every run (success, failure, timeout) no browser or driver process stays. Proof: `uv run python scripts/proof_browser_cleanup.py` (manual script, not part of pytest). It starts the same driver class with a temp profile, opens `about:blank`, closes, and lists the processes before and after. A second case forces the watchdog.

### Schedule (Windows Task Scheduler, text only)

This repo does not create a task. Times are PC local time (Central). Use "Run only when user is logged on": the Credential Manager and a headed window need the user session. A task runs only while the PC is awake.

```
:: login at 07:35 on weekdays
schtasks /Create /TN "woden-etrade-login" /SC WEEKLY /D MON,TUE,WED,THU,FRI /ST 07:35 ^
  /TR "cmd /c cd /d C:\Users\you\Documents\dev\code\woden-tools && uv run woden-etrade login"

:: renew every 75 minutes, 08:50 to 15:30 on weekdays
schtasks /Create /TN "woden-etrade-renew" /SC WEEKLY /D MON,TUE,WED,THU,FRI /ST 08:50 /RI 75 /ET 15:30 ^
  /TR "cmd /c cd /d C:\Users\you\Documents\dev\code\woden-tools && uv run woden-etrade renew --timeout 45"
```

- Login exit 0: the token is live until midnight New York time. Exit 8: send the reason to Telegram.
- Renew exit 3: the token is dead. Run `login` (it renews first, then logs in).
- The renew example in "Schedule `renew`" above also works. After you create a task, check it with `schtasks /Query /TN <name> /V`.

### Library hook

`login` is built on three core functions:

```python
from woden_etrade import oauth

request_token, request_secret, authorize_url = oauth.get_request_token(deadline)
stored = oauth.exchange_verifier(request_token, request_secret, verifier, deadline)  # saves the token
oauth.renew(deadline)
```

Errors are `woden_etrade.errors.ETradeError` subclasses with `.name`, `.reason` and `.exit_code`. Print them with `woden_etrade.output.write_error(error.name, error.reason)`; it scrubs known secrets.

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

### Scale check for `login`

Estimates use the 0.4 s E*TRADE round trip from note 22 and the limits in the code. **No live run yet:** the browser times are estimates. The first live run must confirm them.

| Path | E*TRADE API requests | Browser page loads | Typical time | Worst case |
|---|---|---|---|---|
| `renew` succeeds | 1 | 0 | about 0.5 s | 4 attempts at 500/100: about 10 s |
| browser login | 2 (`request_token`, `access_token`) | about 5 to 8 (authorize, log on, 2FA if any, Accept, verifier, logout) | about 20 to 40 s | see below |

- Typing: 2 strings of about 15 keys at 40 ms = about 1.2 s.
- The flow checks the deadline every 0.5 s. One browser action stops after 10 s at most. So the flow ends at most 10 s after the deadline.
- Limits inside the flow: unknown page 10 s, log on form still shown after submit 15 s, no page change after Accept 10 s.
- Clean up after the deadline: web logout 8 s at most, then the close. The watchdog ends the run at deadline + 10 s. So the worst case is **190 s headless and 310 s headed** (deadline 180 s or 300 s).
- Load: 2 API requests per day for `login`, plus 1 per 75 minutes for `renew` (about 6 per day). The hourly API limits are far away.

## woden-data

`woden-data` is the second tool in this repo. It gives the Woden bot free market data. It needs no API key and holds no secret.

- Commands in this version: `bars`, `technicals`, `scan`. More commands (earnings, fundamentals, news, sentiment, macro, chart) are added as files in `src/woden_data/commands/`. See `docs/woden-data-core.md`.
- Every command starts, does its job and exits. There is no daemon. The only state is the SQLite file `var/data.sqlite`.
- The HTTP client sends GET only, over https, to a fixed list of 14 hosts. Any other host raises before a socket opens.
- Source today: the Yahoo chart endpoint (unofficial). The source name is in every data block (`"source": "yahoo_chart"`). A source can be replaced with one new file and an env setting (see "Source switch").

```
uv run woden-data bars GME --range 1y
uv run woden-data technicals GME
uv run woden-data scan --symbols-file watchlist.txt
```

### woden-data: insiders

`insiders --days 7` returns raw insider transactions from SEC Form 4 (all transaction codes) with a named backup (OpenInsider, then Finviz) when the SEC path fails. Optional flags `--code`, `--min-value`, `--symbol`; no hidden filter. It adds two hosts (`openinsider.com` over plain http, `finviz.com`). See `docs/woden-data-insiders.md`.

### woden-data: unusual-volume, news-scan

`unusual-volume` lists the Finviz Unusual Volume symbols with measured values (backup: Yahoo bars for `--symbols`). `news-scan` returns Yahoo search headlines with keyword catalyst labels and ApeWisdom mention counts for symbols you give (backup: Yahoo/Nasdaq RSS). Neither ranks or filters by default. `fundamentals` also returns net income, operating cash flow, capex and free cash flow (TTM). See `docs/woden-data-unusual-volume.md`, `docs/woden-data-news-scan.md`.

### woden-data: unusual-options

`unusual-options --symbols A,B` returns per-contract volume, open interest, vol/OI, IV and delta from the E*TRADE chains (read only, active token needed), with per-expiry call/put totals. It does not pick contracts. See `docs/woden-data-unusual-options.md`.

### woden-data: quote (Yahoo crumb)

`quote A,B,C` returns current quote fields for up to 100 symbols from Yahoo v7 (backup: E*TRADE quotes). The HTTP client now handles the Yahoo cookie + crumb (`Client.get_crumbed`), which also unlocks Yahoo quoteSummary and options. Adds host `fc.yahoo.com`. See `docs/woden-data-quote.md`.

### woden-data: scanner (stage 1)

`universe`, `earnings-window` and `screen` rank the optionable market in code, with no model and no key: the symbols that report soon, then a plain score v1 with every input shown. They add one host to the allowlist (`www.nasdaqtrader.com`). See `docs/woden-data-scanner.md`.

### woden-data: card

`card SYM` is one command and one envelope for a research card: price, technicals, score v1, earnings (Nasdaq date cross-checked with the E*TRADE `nextEarningDate`, never resolved), news and fast sentiment (Reddit skipped unless `--reddit`). About 7,000 characters and 1 tool call. It adds no host. See `docs/woden-data-card.md`.

## woden-data: output

Success: one JSON object on stdout, exit 0.

```
{"ok": true, "command": "bars", "asOf": "2026-10-10T12:00:00-04:00", "data": ..., "warnings": []}
```

Failure: nothing on stdout. One JSON line on stderr and a non-zero exit code.

```
{"ok": false, "error": "usage", "reason": "unknown symbol ZZZZ"}
```

Partial data (for example `scan` with one bad symbol): stdout holds the envelope with `"ok": false, "complete": false, "missing": [...]`, and the exit code is 10. The rows that worked are still in `data`.

Rules for `data`:

- Every number sits in a block with `source` and `asOf` (the last bar date, or the fetch time).
- A value that is stale or cannot be computed is a warning. It is never a silent default and never 0. A missing value is `null`.
- Prices are rounded to 4 decimals and ratios and percents to 2, in the output only.
- Where data goes through the cache, the block has `"cache": {"hit": true|false, "fetchedAt": "..."}`.

## woden-data: exit codes

Defined once, in `src/woden_data/config.py`.

| Code | Meaning |
|---|---|
| 0 | ok |
| 2 | usage error (bad argument, unknown symbol) |
| 4 | rate limited by a source (HTTP 429 or a rate-limit reply, after 2 retries; or the pacing wait does not fit in the deadline) |
| 5 | source not available (HTTP 5xx or maintenance, after 2 retries) |
| 6 | source error or changed shape (not JSON, field missing, other HTTP 4xx), or a broken command module |
| 7 | network error or timeout (including the command deadline) |
| 9 | config missing (for example `WODEN_DATA_SEC_CONTACT`) |
| 10 | partial data (`complete: false`) |

## woden-data: commands

All commands take `--timeout SECONDS` (hard deadline for the whole command, default 60; 120 for `scan`) and `--no-cache` (fetch fresh data, skip the cache read; the fresh data is still stored).

### `bars SYM [--range 1y|2y]`

Daily bars (open, high, low, close, adjusted close, volume). The tool always fetches 2 years and cuts to the range (default `2y`).

```
data: {symbol, source, asOf, range, count, firstDate, lastDate,
       meta{currency, exchangeName, instrumentType, regularMarketPrice, regularMarketTime, exchangeTimezoneName},
       bars[{date, open, high, low, close, adjClose, volume, partial?}], cache{hit, fetchedAt}}
```

- The symbol must match `^[A-Za-z0-9.^=-]{1,12}$`. The tool upper-cases it.
- A bar date is the exchange-local date. Rows with a null price are dropped and counted in a warning.
- `"partial": true` on the last bar means its session was not finished when the bars were fetched. The session ends at 16:00 New York time. Holidays and half days are not modelled.
- Warnings: fewer bars than expected for the range, a last bar older than 4 calendar days (stale), a partial last bar, dropped rows.
- An unknown symbol is a usage error (exit 2).

### `technicals SYM`

Indicators computed locally from the 2-year daily bars. Pure Python, no extra library. One function per formula in `src/woden_data/indicators.py`, each with its exact definition in the docstring.

All values use the last finished session. If the last bar is partial, the tool computes on the finished bars and says so in a warning. `lastPrice` is the source live price with its own time.

The JSON shape is the same for every symbol, with these keys in this order:

```
symbol, source, asOf, basis ("last finished session"), basisDate, close,
lastPrice{value, time},
sma{"20","50","200"}, ema{"9","21"}, rsi14,
macd{line, signal, histogram}, atr14, atrPct,
bollinger{upper, middle, lower, percentB},
volume{last, avg20, ratio},
range52w{high, highDate, low, lowDate, pctFromHigh, pctFromLow},
levels{support[], resistance[]}      each level {price, date, touches}
trend{aboveSma50, aboveSma200, sma50AboveSma200, lastCross{type: golden|death|null, date}, label},
breakout{flag, close, high20, volumeRatio},
bars{count, firstDate, lastDate}, cache{hit, fetchedAt}
```

| Value | Definition |
|---|---|
| `sma` | mean of the last N closes |
| `ema` | seed = SMA of the first N closes, then k = 2/(N+1) |
| `rsi14` | Wilder smoothing (first average = mean of 14 changes, then (prev × 13 + now) / 14) |
| `macd` | line = EMA12 − EMA26; signal = EMA9 of the line; histogram = line − signal |
| `atr14`, `atrPct` | Wilder ATR (first = mean of 14 true ranges); `atrPct` = ATR / close × 100 |
| `bollinger` | SMA20 ± 2 × population standard deviation; `percentB` = (close − lower) / (upper − lower) |
| `volume` | `avg20` = mean of the 20 sessions before the basis session; `ratio` = last / avg20 |
| `range52w` | highest high and lowest low of the last 365 days; `pctFromHigh` and `pctFromLow` use the close |
| `levels` | pivots (a bar higher or lower than the 5 bars on each side) from the last 120 bars; prices within 1 % merge; nearest 3 below the close (support) and nearest 3 at or above it (resistance) |
| `trend.label` | `uptrend` = close > SMA50 > SMA200; `downtrend` = close < SMA50 < SMA200; `mixed` = other; `unknown` = SMA50 or SMA200 is null |
| `trend.lastCross` | latest change of side between SMA50 and SMA200: `golden` (SMA50 above) or `death`; date of the first bar on the new side |
| `breakout.flag` | close above the highest high of the 20 sessions before the basis session AND volume ratio > 1.5 |

A value that needs more bars than exist is `null` plus a warning (for example SMA 200 on a new listing).

### `scan --symbols-file PATH`

Runs `technicals` for each symbol in one process. The file has one symbol per line. Blank lines and `#` comments are skipped. Text after the symbol is ignored.

```
data: {source, asOf, count, rows[{symbol, close, rsi14, sma20, sma50, sma200, atrPct, volumeRatio,
       pctFromHigh52w, trendLabel, breakout, lastCross{type, date}, basisDate}],
       requests, cacheHits, seconds}
```

- A symbol that fails goes to `missing` as `{"symbol", "reason"}`. Then `complete` is false and the exit code is 10. The working rows are still printed.
- If the deadline passes or a source rate-limits, the run stops and the symbols not yet run go to `missing` with the reason `not run: ...`.
- If no symbol works, the command fails with the error of the first symbol.
- Pacing: 0.5 s between two Yahoo requests. The default deadline is 120 s.

## woden-data: cache

- File: `var/data.sqlite` (gitignored). Env `WODEN_DATA_DB` sets another path. The folder and the tables are created on first use. Two processes can use the file at the same time (busy timeout 10 s).
- Tables: daily bars per symbol, a generic response cache (key, source, fetched_at, body; the caller chooses the TTL), and the rate table.
- Bars rule: stored bars are used when they are younger than 15 minutes, or when the market is closed now and the bars were fetched after the last session close. Bars fetched before a close that has passed since are never used.
- The minimum gap between two requests to one host holds across processes (the last request time per host is in the SQLite file). If the wait is longer than the time left in the deadline, the command fails at once with exit 4. It does not sleep past the deadline.

## woden-data: config

`config.setting(NAME)` reads env `WODEN_DATA_<NAME>`, then the key `NAME` in `var/woden-data.json` (gitignored), else nothing. No setting has a default in the repo and no setting is a secret.

| Setting | Use |
|---|---|
| `DB` (env only: `WODEN_DATA_DB`) | path of the SQLite file |
| `BARS_SOURCE` | which bars source to use (default `yahoo`) |
| `SEC_CONTACT` | an email for the SEC user agent (`woden-tools/<version> (<contact>)`). Needed only by the SEC sources. Missing = exit 9 with the reason "set WODEN_DATA_SEC_CONTACT (an email) for the SEC user agent" |

### Source switch

`sources.get("bars")` returns the selected bars source. Today only `yahoo` exists. A new source is one file in `src/woden_data/sources/` with `KIND`, `NAME`, `SOURCE` and `fetch(ctx, symbol)`. Select it with `WODEN_DATA_BARS_SOURCE=<NAME>`. No caller changes.

## woden-data: errors and retries

| Case | Retries | Result |
|---|---|---|
| HTTP 429, or a 200 reply that says "too many requests" | 2, exponential backoff with jitter (a `Retry-After` header sets a minimum) | rate limited (4) |
| HTTP 5xx | 2, same backoff | not available (5) |
| network error or timeout | 1 | network (7) |
| HTTP 404 | none | `not_found` (a source error, 6); `bars` turns it into an unknown symbol (2) |
| 200 reply that is not JSON when JSON was asked | none | source error (6) |

Request timeouts: connect 10 s, read 20 s. A backoff that would pass the deadline is not slept: the error is raised at once. A watchdog thread stops the process at deadline + 3 s as a backstop. It is stopped and joined before exit.

## woden-data: add a command

Add one file to `src/woden_data/commands/` with `NAME`, `HELP`, `add_arguments(parser)` and `run(args, ctx)`. Nothing else changes. The full interface is in `docs/woden-data-core.md`.

## woden-data: scale check

Measured on this PC, 2026-10-10, live Yahoo, empty cache for the cold run.

| Run | Requests | Time |
|---|---|---|
| `scan` of 15 symbols, cold cache | 15 | 7.1 s (0.5 s pacing × 14 + round trips) |
| `scan` of 15 symbols, warm cache | 0 | 0.05 s |
| `bars` or `technicals`, one symbol, cold | 1 | 0.5 s (process start included) |

The cold time is about 0.5 s per symbol. A 120 s deadline fits about 200 symbols.
