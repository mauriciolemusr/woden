# woden-data unusual-volume

Raw list of symbols that the Finviz "Unusual Volume" signal shows, with the measured values.
The tool adds no filter and no rank. Rows keep the Finviz sequence (relative volume, high to low).

```
woden-data unusual-volume [--limit N] [--min-rel-volume X] [--min-price P] [--symbols A,B,C] [--timeout 120] [--no-cache]
```

- Source: `finviz.com/screener.ashx?v=152&s=ta_unusualvolume` (browser user agent, redirect followed, 20 rows per page, all pages read).
- Row fields: `symbol, company, sector, industry, country, marketCap, rsi, changeopen, gap, recom, averageVolume, relativeVolume, price, change, volume, targetPrice, earningsDate, ipoDate, source, asOf`.
  `change`, `gap`, `changeopen` are percent numbers. `-` in the page is `null`.
- `asOf` is the fetch time. Finviz free quotes can be delayed about 15 minutes (a warning says so).
- Optional flags are the only filters: `--limit` (also stops paging), `--min-rel-volume`, `--min-price`. Rows without the value are dropped by those two flags.
- Backup: if Finviz fails and `--symbols` is given, the tool reads Yahoo daily bars for those symbols:
  `relativeVolume` = last session volume / mean volume of the 20 sessions before it. `data.source = "yahoo_bars"`,
  `data.fallback` and a `PRIMARY FAILED` warning name the switch. The last bar can be an unfinished session (`barDate` is in the row).
  Without `--symbols`, a Finviz failure is the command error.
