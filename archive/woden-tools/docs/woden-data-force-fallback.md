# `--force-fallback` on the source tools (T9)

`--force-fallback` skips the primary source and uses the named backup. Use it to prove the backup path works.
Every tool prints `fallback` (`from`, `reason`, `to`) and a first warning `PRIMARY <source> skipped (--force-fallback); ... backup source <name>`.
A tool with no backup exits non-zero with `no backup source`. It never passes silently.
Tests: `tests/data/test_force_fallback.py` (offline; the primary route answers 503 and gets no request).

| Tool | Primary | Backup under `--force-fallback` | Notes |
|---|---|---|---|
| `macro` | `yahoo_quote` (live VIX) | `cboe_vix_history` (prior close) | Treasury yields have no backup: read as usual, warning says so. In an open session the result is exit 10 (not live). |
| `quote` | `yahoo_quote` | `etrade_quotes` (read only) | Fewer fields. E*TRADE token not ACTIVE or no rows = exit 5. |
| `insiders` | `sec_form4` | `openinsider`, then `finviz` | `--store-db` is skipped. Both backups failing = exit 6. |
| `fundamentals` | live SEC facts + Yahoo forward P/E | cached SEC facts of any age | No network call. `stale: true`, `forwardPe` null. No cache = exit 5 `no backup source`. |
| `bars`, `technicals` | `yahoo_chart` | stored bars of any age (local cache) | `stale: true`. No stored bars = exit 5 `no backup source`. |
| `sentiment` | `apewisdom` | `stocktwits` + `reddit_rss` | `apewisdom` block is null. `--no-reddit` leaves StockTwits only. |
| `unusual-volume` | `finviz_screener` | `yahoo_bars` for `--symbols` | Needs `--symbols`, else exit 2 `no backup source`. |
| `unusual-options` | `etrade_chains` | none | Always exit 5 `no backup source`. |
| `earnings` | `nasdaq_earnings` | `etrade_quotes` next earnings date per symbol | Needs `--symbols`, else exit 2. Date only: `time`, estimates null. Dates outside the range go to `notInRange`. |
