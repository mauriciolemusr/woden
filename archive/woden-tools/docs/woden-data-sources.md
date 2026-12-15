# woden-data: catalyst and sentiment commands

Five commands: `earnings`, `fundamentals`, `news`, `sentiment`, `macro`. All sources are free. No API key. No secret.
Every command follows the core envelope and exit codes (`docs/woden-data-core.md`).

Rules that hold for all five:

- Every data block has `source` and `asOf`. A missing value is `null` plus a warning, never `0`.
- A failed sub-source makes the result partial: `ok: false`, `complete: false`, `missing`, exit 10. The other sub-sources are still in `data`.
- If every sub-source fails, the command fails with the exit code of the first error.
- A reply is cached only after its shape was checked (`sources/_util.py: fetch_checked`). A changed shape is exit 6 and is never stored.
- XML (RSS, Atom) is parsed with the standard library. A document with `<!DOCTYPE` or `<!ENTITY` is refused before parsing.
- Rounding in the output only: ratios and percents 2 decimals, prices as given.

## earnings

`woden-data earnings [--from YYYY-MM-DD] [--to YYYY-MM-DD] [--symbols A,B,...]`

- Source: `https://api.nasdaq.com/api/calendar/earnings?date=D`. One request per weekday. Default timeout 90 s.
- Any range works in one call. The command loops over the weekdays and stitches the rows (sorted by date). The limit is 800 weekdays (about 3 years); more is exit 2.
- Default range: today (New York) to today + 10 days.
- Deadline rule: `--from` and `--to` raise the deadline to `weekdays x 2.5 s + 30 s` (the live pace is about 2 s per uncached day) when that is more than the current `--timeout`. The watchdog follows (deadline + 3 s). An explicit `--timeout` after `--from`/`--to` on the command line replaces the sized value; before them, the larger value wins. Example: 18 months (about 390 weekdays) gets about 1000 s.
- If the deadline comes near (less than 3 s left), the command stops starting new days. The days done are returned. The rest go to `missing` with `status: "deadline"` (exit 10). The days done are cached, so a second call carries on.
- Cache per day: a day more than 7 days in the past is settled, and its reply lives 30 days. A recent or a future day lives 6 hours. A reply stored before its day settled (day + 7 days) does not get the long life.
- Row: `symbol, name, date, time, epsEstimate, numEstimates, lastYearEps, fiscalQuarter, marketCap, source`.
  - `time`: `time-pre-market` is `BMO`, `time-after-hours` is `AMC`, anything else is `unknown`.
  - Money strings: `$1.23` is 1.23, `($0.45)` is -0.45, `N/A` and empty are `null`.
- `--symbols` keeps these symbols (upper-case) from ALL days of the range, so a ticker's report history over months comes back in date order. `notInRange` lists asked symbols with no row. If a day failed, a warning says `notInRange` may be incomplete.
- Data keys: `source, asOf` (oldest fetch time), `from, to, daysRequested, daysFetched, symbols, count, rows, notInRange, skippedRows, requests` (sockets opened, retries included), `seconds`, `cache` (`hit, daysFromCache, daysFetched, oldestFetchedAt`).
- `missing` entries: `{date, source, status, reason}`. `status` is `error` (the day failed after the retries), `shape` (the reply changed shape) or `deadline` (not requested).
- A changed shape never crashes the call:
  - A row with no symbol or a wrong type is skipped. `skippedRows` is `{date: count}` and a warning names the count. The day stays.
  - A day with no `data` block, `rows` that is not a list, or a reply that is not JSON goes to `missing` with `status: "shape"`. Other days still return. Such a reply is never cached.
  - If EVERY day has a changed shape, the call prints the envelope with `rows: []`, `complete: false` and `missing` (exit 10), not exit 6.
  - If no day worked and at least one failure is network, rate limit or 5xx, the first of those errors is raised as before. That is not a shape problem.

## fundamentals

`woden-data fundamentals SYM`

- Sources: `https://www.sec.gov/files/company_tickers.json` (ticker to CIK, cache 7 days) and `https://data.sec.gov/api/xbrl/companyfacts/CIK##########.json` (cache 1 day).
- A contact is required: `WODEN_DATA_SEC_CONTACT` or `var/woden-data.json`. No contact is exit 9, before any request. The client builds the SEC user agent and keeps under 10 requests per second.
- The cache keeps only the concepts this tool reads, not the whole facts file (it can be several MB).
- Each value: `{value, unit, periodEnd, filed, form, accession, concept, source: "sec_companyfacts"}`.
  - `cash`: `CashAndCashEquivalentsAtCarryingValue` or `CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents`: the concept whose latest value has the newest period end (a tie takes the first name). A stale concept does not win over a current one.
  - `debt`: from the latest period end of `LongTermDebt`, or of `LongTermDebtNoncurrent` + `LongTermDebtCurrent` (the later period end wins; a tie takes `LongTermDebt`). `ShortTermBorrowings` and `CommercialPaper` are added only when they have a value for the same period end (else a warning). `parts` lists each concept used. No concept at all: `null` plus a warning.
  - `sharesOutstanding`: `dei:EntityCommonStockSharesOutstanding`, latest.
  - `revenueTtm`: built for each of `RevenueFromContractWithCustomerExcludingAssessedTax`, `Revenues`, `SalesRevenueNet` that has a full fiscal year (10-K, 350 to 380 days); the result with the newest period end wins (a tie takes the first name). `basis: "TTM"` = last fiscal year + year-to-date of the newest 10-Q (starts the day after the year end) - the same year-to-date one year earlier (dates within 7 days). `periods` shows the three periods used. If the year-ago value is missing: the fiscal year, `basis: "FY"`, plus a warning. If no 10-Q is newer than the 10-K: the fiscal year, `basis: "FY"` (it is the trailing twelve months).
- "Latest" is by period end, then filed date. Only `USD` and `shares` units. A warning appears when the filing is older than 200 days.
- No CIK, no company facts (HTTP 404, as for a fund) or no `us-gaap` block: exit 0, `applicable: false`, a `reason`, all values `null`.
- `netIncomeTtm` (`NetIncomeLoss`, else `ProfitLoss`), `operatingCashFlowTtm` (`NetCashProvidedByUsedInOperatingActivities`, else the `...ContinuingOperations` tag) and `capexTtm` (`PaymentsToAcquirePropertyPlantAndEquipment`, else `PaymentsToAcquireProductiveAssets`) use the same TTM rule as `revenueTtm` (same `basis`, `periods`, `periodEnd`, `accession`).
- `freeCashFlowTtm` = `operatingCashFlowTtm - capexTtm` (`formula` is in the item). It is `null` with a warning when capex is missing or the two values cover different periods. It is never guessed and operating cash flow is never shown as free cash flow.
- Every value also has `asOf` (the period end) and `stale` (filing older than 200 days).
- More `debt` recipes (the latest period end wins, a tie takes the earlier): `LongTermDebtAndCapitalLeaseObligations` + `DebtCurrent` (XOM), `LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities` (CVX), `LongTermNotesPayable` (GME).
- Periods (T7, changed 2026-11-06): each field keeps its own newest `periodEnd`. No field is back-dated to match another (MNST: cash 2026-09-30 stays, even when the debt tag ends 2025-03-31). When `cash` and `debt` differ in `periodEnd`, both items get `periodMismatch: true` and `periodEnds: {cash, debt}`, and a warning names the older one. Otherwise `periodMismatch: false`.
- Successor registrant (T7): `PREDECESSOR_CIKS` in `sources/sec.py` maps a new CIK to its old CIK (XOM: 2115436 -> 34088). The facts of both are united, so the old 10-K and the new 10-Q give the TTM. `predecessorCiks` lists the CIKs used. SEC `submissions` has `formerNames` (names only, no CIK), so no rule can find a predecessor. A US GAAP filer with no 10-K in its facts gets a warning to add a row.
- Foreign filer (T7): a filer with `ifrs-full` facts and no `us-gaap` facts is read from 20-F / 40-F annual filings only (`ifrs-full:` concepts, `basis: "FY"`, one currency for all items: USD if revenue and cash have USD, else the main currency). `taxonomy` is `ifrs-full`. No usable fact: `applicable: false` with a reason. `sharesOutstanding` is the `dei` ordinary-share count (not ADS) or `null`. SEC companyfacts can lag the newest 20-F (TSM shows FY2024): `stale` says so.
- `forwardPe` (T7): Yahoo `forwardPE` through the quote crumb path, `{value, unit: "ratio", source: "yahoo_quote", asOf, stale}`. `null` plus a warning when Yahoo fails or has no value. A Yahoo failure never fails the SEC values.
- Data keys: `symbol, cik, entityName, source, asOf` (newest `filed`), `applicable, reason, cash, debt, sharesOutstanding, revenueTtm, netIncomeTtm, operatingCashFlowTtm, capexTtm, freeCashFlowTtm, forwardPe, taxonomy, predecessorCiks, cache` (`tickers` and `facts`).

## news

`woden-data news SYM [--days 7] [--limit 50]`

- Sources: `https://feeds.finance.yahoo.com/rss/2.0/headline?s=SYM&region=US&lang=en-US` (`yahoo_rss`) and `https://www.nasdaq.com/feed/rssoutbound?symbol=SYM` (`nasdaq_rss`). Cache 10 minutes.
- Item: `title, link, published` (ISO, New York), `source`, `sources`, `publisher` (when the feed gives one, else `null`). Titles have no HTML. Items without a readable date are dropped with a warning.
- Only items newer than `--days` (1 to 90). `--limit` 1 to 200.
- Dedupe by normalized link (lower-case host, path, no query, no fragment, no scheme) and by normalized title (lower-case, no punctuation). The oldest copy stays; `sources` lists every feed that had it.
- Newest first. Data keys: `symbol, days, asOf` (per source), `counts` (per source, `duplicatesRemoved`, `returned`), `cache` (per source), `items`.

## sentiment

`woden-data sentiment SYM [--reddit-wait | --no-reddit]`

Three separate blocks. There is no blended score. Each block has its own `source`, `asOf` and `cache`.

- `apewisdom`: `https://apewisdom.io/api/v1.0/filter/all-stocks/page/{n}`. Reads pages 1 to 3 until the symbol is found. Cache 15 minutes per page. Fields: `found, pagesRead, totalPages, rank, name, mentions, mentions24hAgo, mentionsChangePct, upvotes, rank24hAgo`. Not found is a valid result: `found: false`, fields `null`, a warning. A failure of page 1 fails the block; a failure of a later page goes to `missing`.
- `stocktwits`: `https://api.stocktwits.com/api/2/streams/symbol/{SYM}.json`. Cache 5 minutes. The last 30 messages: `messages, bullish, bearish, untagged, oldestMessageAt, newestMessageAt, messagesPerHour` (messages / hours between the oldest and the newest). `asOf` is the newest message. No message text, no user name is output.
- `reddit`: `https://www.reddit.com/r/{wallstreetbets,stocks,options}/new/.rss`. Cache 15 minutes per feed (the raw feed is cached, so a second symbol costs no request). Per sub: `status` plus, for `ok`, `posts, mentions, oldestPostAt, newestPostAt, asOf, cache`. `mentions` is the number of posts with at least one match in title or content. A match is the upper-case symbol as a whole word, or `$SYM`. No post text, no user name is output.
  - A symbol in the stoplist (common words such as A, IT, ALL, ON, ARE, FOR, GO, NOW, SO, BE; full list in `sources/reddit.py`) counts only the `$SYM` form. A warning says so, and `dollarOnly` is `true`.
  - Hard limit: one Reddit request per 65 s across all processes (core pacing table). Default mode: cached feeds are used; at most the feeds the limit allows now are fetched (usually one); every other feed is `skipped`.
  - `--reddit-wait` waits for the limit and reads all three feeds. It raises the deadline to 240 s (an explicit `--timeout` after the flag wins).
  - `--no-reddit` reads no feed: no Reddit request, no Reddit cache read. ApeWisdom and StockTwits run as usual. `--no-reddit` with `--reddit-wait` is a usage error (exit 2).
  - **Feed status.** Every feed in `data.reddit.subs[<sub>]` is an object with `status`:
    - `ok`: data is present (cache or fresh fetch).
    - `skipped`: NOT attempted. `reason` is `not_requested` (`--no-reddit`) or `limit_window` (no cached feed, the 65 s limit is closed now, no `--reddit-wait`). `limit_window` also has `retryInSeconds`.
    - `rate_limited`: a request WAS sent and the source refused it (HTTP 429 or a rate-limit reply), or `--reddit-wait` was given and the wait does not fit in the deadline (`reason: wait_exceeds_deadline`).
    - `error`: a request was sent and failed for another reason (network, 5xx, bad shape). `reason` is a safe error text.
  - **Block status.** `data.reddit.status` is `ok` (all feeds ok), `partial` (some ok), `skipped` (all skipped), or, when no feed is ok, `rate_limited` or `error` (`rate_limited` wins if both are present). `data.reddit.counts` is `{ok, skipped, rateLimited, error}`.
  - **Warnings.** One per kind, with the key word in capitals so a caller can grep: `reddit SKIPPED for <subs>: not attempted (<reason>); use --reddit-wait to read them` and `reddit RATE_LIMITED for <subs>: attempted and refused by the source`.
  - **Exit rule.** A `skipped` feed is NOT in `missing`: the call did what it was asked, so the exit code is 0 when everything else is ok. A `rate_limited` or `error` feed IS in `missing` as `{source, sub, status, reason}`, so the result is partial (exit 10). A caller that needs all three feeds must read `data.reddit.status`, or use `--reddit-wait`.

## macro

`woden-data macro`

- `vix`, `vix9d`, `vix3m`: live `^VIX`, `^VIX9D`, `^VIX3M` from the Yahoo v7 quote (crumb; one call; no cache; the feed is 15 min late). Each block has `asOf` (time of the quote, New York), `basis` (`live` = session open and quote fresh; else `prior_close`), `previousClose`, `marketState`, `delayMinutes`, `ageMinutes`.
- Fail loud: in an open session (09:30-16:00 ET, Yahoo `marketState` REGULAR) a quote older than 30 min goes to `missing` (exit 10, `ok:false`, data still printed with `basis: prior_close`). If Yahoo fails, the named backup is the CBOE history files (`https://cdn.cboe.com/api/global/us_indices/daily_prices/{VIX,VIX9D,VIX3M}_History.csv`, cache 1 hour, `basis: prior_close` always). In an open session the backup also exits 10, because a prior close is not live.
- Root cause of the 11/05 miss (VIX shown 16.61, live 28.18): `macro` read only the CBOE history file. That file ends at the prior session close (11/04 = 16.61). The output had no `asOf` time and no `basis`, and the only stale check was 5 days, so nothing warned.
- `vixRegime`: `ratio` = VIX / VIX3M, only when both dates are equal (else `null` plus a warning). `regime` is `backwardation` when the ratio is above 1, else `contango`. `ratio9dVix` = VIX9D / VIX. `basis` is `live` only when both are live.
- `treasury`: the daily par yield curve CSV of the current year from `https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/{year}/all?type=daily_treasury_yield_curve&field_tdr_date_value={year}&page&_format=csv`. Cache 6 hours. If the file has no rows (early January), the last year is used. `y2`, `y10`, `spread10y2y` (percentage points), `date`.
- A warning appears when a value is dated more than 5 calendar days ago.

## Known gaps

- `cdn.cboe.com` redirects to `cdn-api.cboe.com`; both hosts are in the core table (`http.HOSTS`). If CBOE changes the redirect target, `vix` and `vix3m` go to `missing` and `macro` exits 10.
- `fundamentals` live proof (2026-11-03, GILD and AAPL) is in the Woden notes. The tests use fictional companies.
- ApeWisdom `upvotes` can be 0 for a name that has mentions; the source says so, the tool does not correct it.
- StockTwits tags only part of the messages: `untagged` is often large. Counts are of the last 30 messages, not of a time window.
- Reddit counts only the 25 newest posts of each feed. On a busy day that is a short time window (see `oldestPostAt`).
- Nasdaq `time-not-supplied` becomes `unknown`. EPS estimates are `null` for names without analysts.
- `debt` counts only the concepts listed above. Convertible notes and finance leases that a company reports under other concepts are not in the total, so the value can be understated. `parts` shows what was used.
- Facts from SEC are as filed: a company that changes its XBRL concept can show an old value. The 200 day warning catches the worst cases.
