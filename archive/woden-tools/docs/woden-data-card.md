# woden-data card

One command, one envelope, everything a research card needs. It replaces about 17 tool calls (and 25 to 30K characters) per ticker.
No new dependency, no new host. It follows `docs/woden-data-core.md`.

```
uv run woden-data card SYM [--news-days 7] [--news-limit 10] [--reddit] [--chart] [--no-etrade] [--timeout 120] [--no-cache]
```

| Flag | Meaning |
|---|---|
| `--news-days N` | Headlines of the last N days (default 7, 1 to 90). |
| `--news-limit N` | At most N headlines (default 10, 1 to 200). |
| `--reddit` | Also read Reddit. It uses the cached feeds and fetches one only if the 65 s limit allows it now. It **never waits**. |
| `--chart` | Also write the PNG chart (`var/charts/`). matplotlib loads only with this flag. |
| `--no-etrade` | Do not ask E*TRADE. `earnings.etrade` is `skipped` / `not_requested`. |

Default deadline 120 s. The hosts run side by side, one thread each (bars, Nasdaq API, news feeds, ApeWisdom, StockTwits, E*TRADE).

## Envelope

`data` keys, in this order: `symbol`, `asOf`, `price`, `technicals`, `score`, `earnings`, `news`, `sentiment`, `chart` (only with `--chart`), `footprint`.

Every block has `source`, `asOf` and its own `status`: `ok`, `partial` (some part is missing), `skipped` or `error`.
A block with `error` or `partial` also puts an entry in `missing` (`{block, source, reason}`). Then the envelope is partial: `ok: false`, `complete: false`, exit 10.
The other blocks still come back. If **no** block works, the command fails like the other commands (nothing on stdout, a JSON line on stderr).
A `skipped` part (Reddit by default, E*TRADE without a live token) is **not** partial.

| Block | Content | Reused code |
|---|---|---|
| `price` | last finished close, previous close, change %, date, `lastPrice`, 52 week range with distance. **No bar list.** | `bardata.load` |
| `technicals` | the full `techcalc` shape (the same as the `technicals` command) | `techcalc.compute` |
| `score` | score v1: `total`, `maxAvailable`, `components`, `inputs` | `scoring.score`, same inputs as `screen` |
| `earnings` | see below | |
| `news` | merged, deduped headlines: `title`, `publisher`, `published`, `link` (no query string). `counts`: per feed, `merged`, `returned`, `news3d`. | `commands/news.run` |
| `sentiment` | `apewisdom` (rank, mentions, baseline), `stocktwits` (counts), `reddit` | `mentions.read_all`, `stocktwits.read`, `reddit.read` |
| `chart` | PNG path, size, days | `commands/chart.run` |

`score` is computed from the bars, the ApeWisdom board, the mention baseline and the 3 day news count, with the same rules as `screen`
(`not_available` for a missing input, news floor rule). The card **never writes** the mention store: only `screen` does.
If the bars fail, `score.status` is `error` (the score needs them) and there is no second `missing` entry.

## Earnings

```
earnings: { source, status, asOf,
            nasdaq:     { status, source, method, asOf, date, time, epsEstimate, numEstimates, fiscalQuarter, estimated, note, cache },
            lastReport: { status, source, asOf, date, fiscalQuarterEnd, eps, epsConsensus, surprisePct, note, cache },
            etrade:     { status, source, asOf, date, quoteStatus, note }  |  { status: "skipped", reason, ... },
            agree: true | false | null,  disagreement: { nasdaq, etrade, days }   (only when agree is false) }
```

`earnings.status` is the status of the Nasdaq part. An E*TRADE error does not change it: it is in `etrade.status` and in `missing`.

**Nasdaq next date.** `method` says how it was found.
1. `symbol_endpoint` (tried first): `https://api.nasdaq.com/api/analyst/{SYM}/earnings-date`. The host is already on the allowlist. It works (probed live).
   The date comes from the `announcement` line (`Nov 18, 2026`), else from the `reportText`. `time` is `BMO` / `AMC` only when the text says so, else `unknown`.
   `epsEstimate` and `numEstimates` come from the text. `estimated: true` means the text says the date is "derived from an algorithm" (not confirmed).
   When the vendor gives no date (for example GME today), `date` and `time` are `null` and `note` says so. The card does **not** scan the calendar then: the answer is "none".
2. `calendar_scan` (only when the endpoint fails with a source error or a changed shape): the day by day Nasdaq calendar from today up to 70 calendar days
   ahead (weekdays only). It stops at the first day that lists the symbol. A cached day costs no request (the nightly `earnings-window` run warms the cache).
   A day that fails is counted. If the scan ends with failed days or a near deadline and no hit, the part is `error` (missing). If it ends with a clean pass and no hit, `date` is `null`.
   A rate limit, a network error or a deadline on the endpoint does **not** start a scan (the same host would fail again).

**Last report.** `https://api.nasdaq.com/api/company/{SYM}/earnings-surprise` (one request, cached 24 h): the latest `dateReported`. If it fails or has no record,
`date` is `null` plus a `note` or a warning. This never makes the card partial. The card does not scan history.

**E*TRADE cross-check** (through `etrade_bridge.py`, the only file that imports `woden_etrade`):
- The card reads the stored token state first (keyring only, no network). Only `ACTIVE` calls E*TRADE: one `quotes` call (`requireEarningsDate=true`), read `All.nextEarningDate` (format `MM/DD/YYYY`).
- No token, `DEAD` or `IDLE_RISK`: `etrade.status: "skipped"`, `reason: "no_live_token"`, `tokenState`, and a warning. **Not partial. No network call.** The card never calls `login` and never renews a dead token.
- `--no-etrade`: `skipped` / `not_requested`.
- Token `ACTIVE` but the call fails: `etrade.status: "error"` plus `missing` (partial, exit 10).

**Compare.** Both dates stay in the output. No field says which one is right.
- `agree: true`: the two ISO dates are equal.
- `agree: false`: `disagreement: {nasdaq, etrade, days}` (`days` is the absolute gap) and a warning with the word `DISAGREE`.
- `agree: null`: no compare is possible (E*TRADE skipped or failed, or one side has no date). `agreeNote` says why.

Live example (2026-10-12): NVDA `nasdaq.date` 2026-11-18 (`estimated: true`), `etrade.date` 2026-11-19, `agree: false`, `days: 1`.

## Sentiment (fast mode)

- ApeWisdom: one bulk read of all pages (`mentions.read_all`, 15 min cache), the same as `screen`. About 7 requests cold.
- StockTwits: counts of the last 30 messages (5 min cache).
- Reddit: **skipped by default**: `{"status": "skipped", "reason": "not_requested"}` and a warning with the word SKIPPED. A caller can tell "not asked" from "asked and cut off".
  With `--reddit`: cached feeds first; a feed that is not cached is fetched only if the limit allows it now; otherwise `skipped` / `limit_window` with `retryInSeconds`. A feed that was
  attempted and refused is `rate_limited` (missing). To wait for all feeds run `sentiment SYM --reddit-wait`.

## Footprint

`data.footprint`:

| Key | Meaning |
|---|---|
| `requests` | requests per host, E*TRADE included (`api.etrade.com`) |
| `requestsTotal` | sum of `requests` |
| `cacheHits`, `cacheMisses` | cache reads that hit or missed, over all blocks (E*TRADE is never cached) |
| `seconds` | run time of the command |
| `chars` | length of the printed JSON text **without `data.footprint` itself** and without the newline. For a partial result it includes the extra keys the command line adds (`complete`, `missing`, `error`, `reason`). |

The footprint is inside `data` (not a top-level key) because the command line prints only `data`, `warnings` and the partial keys for a partial result.
The printed text is `chars` plus the length of the footprint (about 340 characters) plus the newline.

## Size and cost (live, 2026-10-12, cold = `--no-cache`)

| | Trial (separate commands) | `card GME` cold | `card GME` warm | `card NVDA` cold | `card NVDA` warm |
|---|---|---|---|---|---|
| Tool calls | about 17 | **1** | **1** | **1** | **1** |
| Characters | 25,000 to 30,000 | 7,010 (7,351 printed) | 7,003 (7,208) | 7,475 (7,816) | 7,468 (7,673) |
| HTTP requests | n/a | 14 (7 ApeWisdom pages, 2 Nasdaq API, 1 E*TRADE, 4 others) | 1 (E*TRADE) | 14 | 1 (E*TRADE) |
| Seconds | n/a | 6.3 | 0.4 | 6.3 | 0.4 |

The target was under 12,000 characters. The card is about 7,000 to 7,800.
Block sizes for GME: `news` 2,584 (10 headlines), `technicals` 1,220, `score` 801, `earnings` 979, `sentiment` 686, `price` 398. `--news-limit` changes the `news` size.
