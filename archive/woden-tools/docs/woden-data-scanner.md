# woden-data scanner (stage 1)

Stage 1 of the scanner funnel. Code only: no model, no key, no secret. It uses free sources.
Three commands: `universe`, `earnings-window`, `screen`. Stage 2 (subagents that research the top N) is not in this repo.

```
uv run woden-data universe
uv run woden-data earnings-window --days 10 --symbols-out w10.txt > w10.json
uv run woden-data screen --from-list w10.json > screen10.json
```

All commands follow `docs/woden-data-core.md`: one JSON envelope, the same exit codes, `source` and `asOf` in every block,
a missing value is `null` plus a warning (never 0), partial data is `complete: false` plus `missing` plus exit 10.

## `universe [--count-only] [--no-cache]`

The optionable universe: the unique underlying symbols of `https://www.nasdaqtrader.com/dynamic/SymDir/options.txt`.

- The file is pipe-delimited, one row per option contract (about 1.7 million rows, about 90 MB). The tool reads it as a stream
  (`stream=True`, `iter_lines`) and keeps only a set of symbols. It never holds the file in memory.
- The columns are found by header name (`Underlying Symbol`), not by position. Today the header is
  `Root Symbol|Options Closing Type|Options Type|Expiration Date|Explicit Strike Price|Underlying Symbol|Underlying Issue Name|Pending`.
  The file has **no test-flag column** today. If a header name with "test" appears, rows with Y/T/1 in it are skipped and counted.
- The footer line `File Creation Time: MMDDYYYYHH:MM` (New York time) gives `asOf`. If it cannot be read, `asOf` is the fetch time and a warning says so.
- The derived sorted list (not the raw file) is stored in SQLite (table `universe`). TTL 7 days. `--no-cache` refreshes at once.
  The last 2 lists are kept. `added` and `removed` are counts against the list before (null for the first list).
- Sanity: fewer than 2,000 or more than 10,000 symbols is a source error (exit 6). The list is not stored; the old list stays.
  More than 1% of rows with too few columns is also a source error (the shape changed).
- Output: `source`, `asOf`, `fetchedAt`, `count`, `added`, `removed`, `bytes`, `seconds`, `symbols` (not with `--count-only`), `cache`.
  `bytes` (decoded) and `seconds` are of the download that made the stored list, also on a cache hit.
- Default deadline 120 s. New host on the allowlist: `www.nasdaqtrader.com` (1.0 s gap).

## `earnings-window [--days 10] [--from YYYY-MM-DD] [--optionable-only | --all] [--symbols-out PATH]`

Who reports in the next N **trading days** (weekdays; holidays are not modelled), joined with the universe.

- `--days` 1 to 25. The first day is `--from` (default today, New York). A weekend start moves to the next weekday.
  Today counts as day 1 when it is a weekday.
- One request per calendar day to the Nasdaq calendar (same source, same 6 h cache as `earnings`).
- One row per symbol. The earliest date wins. Later dates go to `otherDates`.
- The universe comes from the cache (7 day TTL). The tool downloads it only when none is stored or it is old. If that refresh fails,
  it uses the old list and warns. `--no-cache` does **not** re-download the universe file.
- Default `--optionable-only`: only symbols in the universe. `--all` keeps all and marks each row `optionable`.
- Counts: `reporting` (unique symbols), `optionable`, `notOptionable`, `count` (rows printed).
- Row: `symbol, name, date, time (BMO/AMC/unknown), epsEstimate, numEstimates, marketCap, otherDates, source, optionable`.
  Sorted by date, then market cap (largest first, null last), then symbol.
- A failed day goes to `missing` (partial, exit 10). Rows of the other days are still printed.
- `--symbols-out PATH` writes the symbols, one per line, for `screen --from-list`. Deadline default 300 s.

## `screen --from-list PATH [--top N] [--no-cache]`

Reads a plain list (one symbol per line, `#` comments, first token) **or** the JSON file of `earnings-window` (the tool detects it and
reads `data.rows[].symbol`; `date` and `time` are shown in each row as `earnings`). For each symbol it collects:

| Block | Source | Fields | Cache |
|---|---|---|---|
| `technicals` | Yahoo chart bars, `techcalc` | close, RSI 14, volume ratio, breakout flag, SMA 20/50/200, ATR %, trend label, basis date | bars rule of `bardata` |
| `mentions` | ApeWisdom, all pages once per run | found, mentions, mentions24hAgo, rank, baseline | 15 min |
| `stocktwits` | StockTwits, last 30 messages | bullish, bearish, untagged, messagesPerHour (no text) | 30 min |
| `news` | Yahoo RSS + Nasdaq RSS, merged and deduped (`rss.merge`) | news3d (last 3 days), counts per source, duplicates removed | 30 min |

No Reddit. Reddit stays in the per-symbol `sentiment` command (stage 2).

Output: `scoreVersion`, `count`, `ranked`, `top`, `rows`, `apewisdom`, `requests` (per host), `requestsTotal`, `cacheHits`, `cacheMisses`, `seconds`.
Each row: `rank`, `inTop`, `symbol`, `total`, `maxAvailable`, `scoredComponents`, `components`, `inputs` (every score input as a number),
the four blocks (each with `source` and `asOf`), `earnings`, `warnings`, `missing`.
`top` is only a marker: rows below N are still printed.

A symbol whose bars fail has no rank. It is listed after the ranked rows with `error` and goes to `missing`.
If no symbol has bars, the command fails with that error (same as `scan`).

### ApeWisdom `found: false`

A symbol that is not on any ApeWisdom page has `found: false`, `mentions: null` and a note. This is data (the symbol is not on ApeWisdom's list),
not an unknown. The `mentions` component is then `not_available` (null is not a number to compare). If a later page failed, the answer
is `found: null` (unknown) plus a warning and a `missing` entry.

### Mention baseline (`mentions.py`)

- One ApeWisdom count per symbol per New York date, in the SQLite table `mention_daily`. The largest count of the day is kept.
- Every `screen` run writes today's count for **every ticker on the ApeWisdom pages**, not only the screened symbols.
  Only `screen` writes the store. A symbol that is not on the list on a day gets no row for that day.
- Baseline = mean of the stored counts of the 30 calendar days before today (today not included), **only if at least 20 days are stored**.
  Otherwise `baseline` is `null`, the row warns `mention baseline: N of 20 days stored; not scored`, and the `mentions` component is `not_available`.
- No baseline is invented. `mentions24hAgo` is never used as a baseline.
- Gap: a symbol is stored only on days it is on the list, so the mean is over the days it was seen. It can be higher than a mean over all days.
  The first scored baselines need at least 20 daily `screen` runs.

### Score v1 (`scoring.py`, one pure function `score(inputs)`)

| Component | Points | Rule |
|---|---|---|
| `breakout` | 2 | breakout flag is true |
| `rsi` | 1 | 55 <= RSI 14 <= 75 (both ends count) |
| `volume` | 1 | volume ratio > 1.3 (1.3 exactly does not count) |
| `mentions` | 1 | ApeWisdom mentions today > baseline |
| `news` | 1 | news3d >= 2 |

- Each component: `{name, points, max, value, rule, status}`. `status` is `scored` or `not_available`.
- A missing input gives `points: 0`, `status: not_available`, and its `max` is **not** counted in `maxAvailable`.
  So a missing input never looks like a "no". `total` = sum of points. `maxAvailable` = sum of `max` of scored components.
- Inputs are the values shown in the row (RSI and volume ratio rounded to 2 decimals by `techcalc`). The baseline is compared at full precision.
- News: if one feed failed, `news3d` is a floor (`news.complete: false`, a warning). It is scored only when the floor is already >= 2.
  Otherwise `news` is `not_available`.
- StockTwits bullish and bearish are shown. They are **not scored in v1**.

### Tie rule (pinned by a test)

Sort order for the ranked rows, first difference wins:

1. `total`, high first
2. `total / maxAvailable`, high first (0 when `maxAvailable` is 0)
3. volume ratio, high first (a missing ratio last)
4. symbol, A to Z

Ranks are 1, 2, 3 ... with no shared rank.

### Speed, threads, deadline

- One worker thread per host: Yahoo chart, StockTwits, Yahoo RSS, and one thread for the ApeWisdom pages. Nasdaq RSS has **two** workers
  (`NASDAQ_RSS_WORKERS`): a call takes about 2 s there, so one worker was the slowest part of the run (see the numbers below). The pacing
  table still allows one start per second for the host. Each worker goes through the
  symbol list in file sequence. Run time is about the slowest host, not the sum.
- Pacing per host is the core pacing table in SQLite: Yahoo chart and Yahoo RSS 0.5 s, Nasdaq RSS 1.0 s, StockTwits 1.0 s, ApeWisdom 1.0 s.
  `Cache` holds one SQLite connection per thread (busy timeout 10 s; the rate table is changed inside `BEGIN IMMEDIATE`).
- The requests per host are counted by a wrapper on the HTTP session (`requests` in the output).
- Deadline default 1,200 s (`--timeout`). With less than 10 s left, no worker starts a new symbol. Finished rows are printed.
  The rest is in `missing` with `not run: deadline near`. A rate-limited host stops only its own worker.

### Speed numbers (live, 2026-10-12, home network, empty bars cache for the cold runs)

| Run | Symbols | Wall-clock | Requests | Per host | Missing |
|---|---|---|---|---|---|
| `universe` (cold) | 4,219 symbols | 5.2 s download, 90.5 MB | 1 | nasdaqtrader 1 | 0 |
| `universe` (cache hit) | 4,219 | 0.4 s | 0 | | 0 |
| `earnings-window --days 10` | 406 reporting, 312 optionable | 22 s | 10 | api.nasdaq.com 10 | 0 |
| `earnings-window --days 20` | 2,916 reporting, 2,359 optionable | 21 s | 20 | api.nasdaq.com 20 | 0 |
| `screen`, 10-day list, 1 Nasdaq RSS worker | 312 | 658 s | 1,224 | 306 per host + 7 ApeWisdom (cached) | 4 |
| `screen`, 10-day list, 2 Nasdaq RSS workers, `--no-cache` | 312 | **374 s** | 1,255 | 312 per host + 7 ApeWisdom | 4 |
| `screen`, 20-day list, warm bars of 312 symbols | 2,359 | **2,530 s (42 min)** | 8,194 | StockTwits 2,048; Yahoo chart 2,047; Yahoo RSS 2,047; Nasdaq RSS 2,052 | 45 |

- Time per symbol at the slowest host: StockTwits 1.04 s (its 1.0 s gap), Nasdaq RSS about 2.2 s per call (so two workers), Yahoo chart 0.5 s, Yahoo RSS 0.5 s.
  The run time follows StockTwits: about **1.05 s per symbol**. Estimate: 300 symbols = 5 to 6 min, 2,400 symbols = 42 min.
- The `missing` items were `nasdaq_rss is not valid XML` (24 of 2,359 symbols) and `HTTP 404 from api.stocktwits.com` (21). No 429 was seen.
- A repeat `screen` run within the cache TTLs sends almost no request (bars: until the next session close; StockTwits and news: 30 min; ApeWisdom: 15 min).
- Disk: the bars of 2,359 symbols (2 years each) make the SQLite file grow by about 0.5 GB. Plan for it.


### Exit codes of `screen`

0 complete. 10 partial (any item in `missing`: a failed block of one symbol, a bad symbol, a deadline skip). 2 when no symbol has bars because of a usage error.
A failed StockTwits or news call for one symbol is a `missing` entry, so a big run can end with exit 10 and still hold a full table.

## Gaps

- Holidays are not modelled in the trading-day count. A holiday gives an empty Nasdaq day, not an error.
- Share-class symbols (for example `BRK.B`) can differ between sources (Yahoo uses `BRK-B`). They may fail in `screen` and land in `missing`.
- The universe file lists underlyings only. Ranking a symbol does not check that its options are liquid.
- The baseline needs 20 daily runs before the `mentions` component can score.
- StockTwits and Nasdaq RSS are the slow hosts (1.0 s gap each). A 2,000 symbol run is limited by them.
- ApeWisdom pages are fetched in sequence at 1.0 s each, before any symbol work that needs them (about 7 s today).
