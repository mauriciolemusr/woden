# woden-data insiders

Raw insider transactions. No ranking, no scoring, no hidden filter.

```
woden-data insiders [--days 7] [--code P[,S...]] [--min-value 100000] [--symbol ACME[,...]]
                    [--include-unlisted] [--store-db PATH] [--timeout 1800] [--no-cache]
```

## Sources (primary first)

| Role | Source | Notes |
|---|---|---|
| Primary | SEC Form 4: daily index + current Atom feed + each filing's ownership XML | All transaction codes (P, S, A, M, F, G ...), non-derivative and derivative lines |
| Backup 1 | OpenInsider screener (plain `http`, browser user agent) | Purchases and sales only (P, S). Max 1,000 rows. |
| Backup 2 | Finviz insider page (browser user agent, redirect followed) | Buys and sales only. Text `Buy`/`Sale`/`Option Exercise` is mapped to P/S/M. |

A backup runs only when the primary fails as a whole. The output then names it in
`data.source`, `data.fallback` (what failed, what was tried) and `warnings`.
If all three fail, the command exits with the primary error.
SEC requests use the user agent built from `WODEN_DATA_SEC_CONTACT`
(for this machine: `Woden research tool (no-reply@woden.local)` in `var/woden-data.json`).

## Output

`data.rows[]` (newest filing first). Every row has `source` and `asOf` (the SEC acceptance time, New York).

`symbol, issuer, issuerCik, insider, title, roles[], accession, filedAt, line, table (nonDerivative|derivative),
securityTitle, txnDate, code, acquiredDisposed, shares, price, value (shares x price), ownedAfter, ownership (D|I), url, source, asOf`

Backup rows add `transactionText` and have `null` for fields the page lacks.

- `data.counts`: `rowsBeforeFilters`, `rows`, `byCode`.
- `data.coverage` (SEC only): days with an index, days without one (with the reason), whether the current feed was used,
  filings listed / skipped / parsed / from cache / failed. A failed filing makes the result partial (exit 10).
- `data.filters`: the flags you gave. With no flag, no row is dropped.
- `data.stored`: result of `--store-db`, or `null`.

## Scope rule

A filing is parsed only when its issuer has a ticker in the SEC ticker file. The number skipped is in
`coverage.filingsSkippedNotInScope`. `--include-unlisted` parses them too. `--symbol` fetches only filings of those issuers.

## Flags

- `--code`: keep only these SEC transaction codes (`P` = open-market purchase).
- `--min-value`: keep rows with a value of at least this many dollars. Rows with no value are dropped.
- `--symbol`: issuer symbols.
- `--store-db PATH`: writes the SEC rows (all of them, not only the filtered ones) to table `insider_filings`
  (created if missing; same columns as the Woden `woden.db` table). `INSERT OR REPLACE` on `(accession, line)`.
  Backup rows are never stored.

## Time and cache

A cold 7-day run parses about 2,500 filings at the SEC pace of one request per 0.15 s: several minutes.
Each parsed filing is cached by accession for 60 days, so a rerun fetches only new filings.
If the deadline stops the run, the command returns the rows it has with exit 10 and says how many filings were not parsed.

## Limits

- Form 4/A (amendments) are not listed.
- The SEC daily index posts after the day ends. For the last 2 days the Atom feed fills the gap (about 2,000 entries).
