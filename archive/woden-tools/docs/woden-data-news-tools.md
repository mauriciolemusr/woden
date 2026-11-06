# woden-data news tools (lane news, 2026-11-06)

`company-news`, `sec-filings`, `earnings-results`, `market-headlines`. All print times in Central Time, name `source` and `asOf`
per row or per source, and carry `--force-fallback` (T9). Text from feeds is data: no tool follows an instruction found in it.
Every `data.sources[]` row has `age_sec` (age of the newest item) and `stale`. Zero rows from every source is an error (exit 10, `missing`).

## company-news SYM

```
woden-data company-news SYM [--days 5] [--limit 60] [--name "Company"] [--ir-feed URL ...] [--force-fallback]
```

| Source | What | `match` |
|---|---|---|
| `sec_submissions` (backup `sec_edgar_atom`) | filings of the CIK: 8-K with item numbers, 6-K, Form 4 with code/shares/price (max 8 read), 13D/G, S-1 family, 10-Q/10-K | `cik` |
| `yahoo_rss` (backup `yahoo_search`) | `feeds.finance.yahoo.com/rss/2.0/headline?s=SYM` | `ticker` |
| `google_news` | `"<Company>" stock when:Nd` (name from the SEC registered name, cleaned; `--name` overrides) | `name` (weaker) |
| `google_news_wires` | the same name limited to businesswire.com, prnewswire.com, globenewswire.com | `name` (weaker) |
| `prnewswire_rss` | the PR Newswire all-releases feed (about 20 items) kept when the company name is in it | `name` (weaker) |
| `ir_rss` | `--ir-feed URL`. The host must be in `http.HOSTS`. Dropped, with a warning, when the newest item is older than 30 days | `name` |

- Google items are kept only when the title names the company (Google also returns pages that name it in the body).
- Dedupe: by normalized URL and by normalized title (the ` - Publisher` tail of Google titles is cut first). A row lists every source that had it in `sources`; `match` is the strongest one.
- Row: `published_at` (CT), `fetched_at` (CT), `source`, `sources`, `kind` (`filing`|`news`), `url`, `title`, `publisher`, `match`,
  `title_names_company` (Yahoo RSS also sends sector items: this flag shows them), `after_move`, `move`, and for filings `form`, `items`, `accn`.
- `after_move`: `true` when the item was published 09:30 to 16:00 New York time on a session day whose close or open moved 3% or more
  from the prior close (`move: {date, pct}`). It explains a move that is already in the price. `null` when daily bars fail. The rule is in `data.afterMoveRule`.
- Business Wire has no stable public company feed (its RSS keys are per category), so it is reached only through Google News.
- AZN is a foreign filer: it files 6-K, not 8-K. 6-K rows are listed.

## sec-filings

```
woden-data sec-filings [--symbols A,B | --workspace DIR] [--cik N ...] [--days 7] [--form4-codes P,S] [--store-db PATH] [--force-fallback]
```

- Symbols: `--symbols`, else held names (`state/portfolio_state.json`) + plan names (`state/portfolio_plan.json`, cash-like skipped) + `state/ipo_watch.json` entries that have a CIK.
- Kept: 8-K with item 1.01, 2.02, 5.02, 7.01 or 8.01 (other 8-Ks are counted in `coverage[].other8kNotListed`); 6-K; Form 4 whose non-derivative lines hold a code in `--form4-codes`
  (row has `codes`, `insider`, `title`, `shares`, `value`); 13D/13G; S-1, F-1, S-3 and 424B forms; 10-Q, 10-K, 20-F, 40-F.
- Source: `data.sec.gov/submissions/CIK##########.json` (cached 10 min as parsed rows). Backup: the EDGAR company atom feed. `data.fallbacks` names each switch. EDGAR full-text search (`efts.sec.gov`) is not used here (it answered 403 on 2026-11-06).
- `--store-db PATH`: kept rows go to table `filings` (key `accn`; columns accn, symbol, cik, company, form, filed, accepted_at, items, codes, url, source, first_seen).
  `INSERT OR IGNORE`: a stored row is never changed. `rows[].new` tells which rows were new; `data.stored` has `inserted` and `existing`. Woden passes its `woden.db` path.
- SEC pace: 5 requests a second at most (`data.sec.gov` and `www.sec.gov` gap 0.2 s in `http.HOSTS`).

## earnings-results SYM [SYM ...]

```
woden-data earnings-results MNST [--held] [--workspace DIR] [--days 10] [--no-etrade] [--force-fallback]
```

Only for names you pass in, or `--held` (held + plan names). Nothing is pulled for all reporters.
Per symbol: `sec` (newest 8-K with item 2.02 in the window, link to exhibit 99.1 read from the filing index), `surprise` (Nasdaq EPS actual against consensus, `matchesFiling`),
`afterHours` (E*TRADE read-only quote: `lastTrade`, `ahFlag`; `afterHoursPct` against the regular close of the report date, only when `ahFlag` is true).
Backup under `--force-fallback`: EDGAR atom for SEC and the Nasdaq earnings calendar day for the consensus (`epsActual` null); E*TRADE is skipped.
A foreign filer has no item 2.02: `sec.note` says so.

## market-headlines

```
woden-data market-headlines [--limit 10] [--days 2] [--force-fallback]
```

Nasdaq RSS (markets feed), Yahoo RSS for SPY and ^GSPC, Google News `stock market`. At most 10 rows, round-robin by source, newest first inside each source, then sorted newest first.
Items titled "... Earnings Call Transcript" are dropped (counted in `droppedCallTranscripts`). Backup (all primaries fail, or `--force-fallback`): the PR Newswire financial-services feed.
