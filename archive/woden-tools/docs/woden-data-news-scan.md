# woden-data news-scan

Headlines, keyword labels and retail mention counts for symbols you name. No ranking. No hidden filter.

```
woden-data news-scan (--symbols A,B | --symbols-file PATH | --market-top N)
                     [--days 7] [--news-count 10] [--no-mentions] [--timeout 300] [--no-cache]
```

- Symbol set: `--symbols`, `--symbols-file`, and/or `--market-top N` (the N best ranked symbols on ApeWisdom are added). At least one is required. Max 300 symbols.
- News: Yahoo v1 search (`query2.finance.yahoo.com/v1/finance/search`, no crumb). One call per symbol, 0.5 s pace.
  Backup for that symbol when the search fails: Yahoo RSS, then Nasdaq RSS. A switch is named in `rows[].newsStatus.fallbackFrom`, in each headline's `source`, and in `warnings`.
  If all fail, the symbol goes to `missing` (exit 10) and its `news` is empty.
- The Yahoo search is fuzzy. Each headline keeps `relatedTickers` and `mentionsSymbol` (true/false/null) so you can see when it is about another company. No headline is dropped for that.
- The only time cut is `--days` (headlines older than N days). It is echoed in `data.filters`.
- Mentions: ApeWisdom, all pages read once per run. Per symbol: `onList`, `rank`, `mentions`, `mentions24hAgo`, `mentionsChangePct`, `mentionsRatio` (= mentions / mentions24hAgo),
  `spike3x` (`true` when the ratio is 3 or more; a flag, not a filter), `upvotes`, `source`, `asOf`. A symbol that is not on the list has `onList: false`.
  Today's counts are also stored in the local cache as the mention baseline used by `sentiment`.

## Catalyst labels

`catalysts[]` on each headline lists every rule whose pattern matches the headline text (case-insensitive).
It is a label, not a verdict. The exact patterns are in `data.catalystRules`. Labels: `upgrade`, `downgrade`, `guidance`, `contract`, `fda`, `merger_acquisition`, `buyback`.
Expect false positives (for example "Phase 3" in a non-drug story) and misses. Read the title.

## Output

`data.rows[]`: `symbol`, `newsStatus {source, asOf, fallbackFrom, found, kept}`, `news[] {title, link, publisher, published, relatedTickers, mentionsSymbol, catalysts, source, asOf}`, `mentions {...}`.
`data.counts`: symbols, headlines, withCatalyst, mentionSpike3x.
