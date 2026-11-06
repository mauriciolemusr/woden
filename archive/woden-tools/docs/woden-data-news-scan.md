# woden-data news-scan

Headlines, keyword labels and retail mention counts for symbols you name. No ranking. No hidden filter.

```
woden-data news-scan (--symbols A,B | --symbols-file PATH | --market-top N)
                     [--days 7] [--news-count 10] [--no-mentions] [--no-filings] [--force-fallback] [--timeout 300] [--no-cache]
```

- Symbol set: `--symbols` (alias `--symbol`), `--symbols-file`, and/or `--market-top N` (the N best ranked symbols on ApeWisdom are added). At least one is required. Max 300 symbols.
- News: Yahoo RSS `feeds.finance.yahoo.com/rss/2.0/headline?s=SYM` is the primary (company items by ticker; the newest `--news-count`). One call per symbol, 0.5 s pace.
  Backup for that symbol when it fails: Yahoo v1 search, then Nasdaq RSS. `--force-fallback` skips the primary. A switch is named in `rows[].newsStatus.fallbackFrom`, in each headline's `source`, and in `warnings`.
  If all fail, the symbol goes to `missing` (exit 10) and its `news` is empty.
- Company rows (not with `--market-top` or `--no-filings`): SEC filings of the CIK (8-K with a watch item, 6-K, S-1 family; `kind: "filing"`, `form`, `items`) and Google News items whose title names the company
  (`kind: "name_search"`, at most `--news-count`, no copy of a row already there). A failure here is a warning, not a missing symbol. This is what catches a company event that Yahoo RSS leaves out (AZN 11/04).
- The Yahoo search backup is fuzzy. Each headline keeps `relatedTickers` and `mentionsSymbol` (true/false/null) so you can see when it is about another company. No headline is dropped for that.
- The only time cut is `--days` (headlines older than N days). It is echoed in `data.filters`.
- Mentions: ApeWisdom, all pages read once per run. Per symbol: `onList`, `rank`, `mentions`, `mentions24hAgo`, `mentionsChangePct`, `mentionsRatio` (= mentions / mentions24hAgo),
  `spike3x` (`true` when the ratio is 3 or more; a flag, not a filter), `upvotes`, `source`, `asOf`. A symbol that is not on the list has `onList: false`.
  Today's counts are also stored in the local cache as the mention baseline used by `sentiment`.

## Catalyst labels

`catalysts[]` on each headline lists every rule whose pattern matches the headline text (case-insensitive).
It is a label, not a verdict. The exact patterns are in `data.catalystRules`. Labels: `upgrade`, `downgrade`, `guidance`, `contract`, `fda`, `merger_acquisition`, `buyback`.
Expect false positives (for example "Phase 3" in a non-drug story) and misses. Read the title.

## Output

`data.rows[]`: `symbol`, `newsStatus {source, asOf, fallbackFrom, found, filings, nameSearch, kept}`, `news[] {title, link, publisher, published, relatedTickers, mentionsSymbol, catalysts, source, asOf}`, `mentions {...}`.
`data.counts`: symbols, headlines, withCatalyst, mentionSpike3x.
