# woden-data quote (and the Yahoo crumb)

Current quote fields for up to 100 symbols in one call. Values are passed as the source sends them.

```
woden-data quote AMD GME,MNST ... [--symbols-file PATH] [--timeout 60]   # space or comma separated
```

- Primary: Yahoo v7 quote (`query1.finance.yahoo.com/v7/finance/quote`). Yahoo needs a cookie and a "crumb" for this call.
  The HTTP client now does it: `Client.get_crumbed(url, params)` fetches the cookie (`fc.yahoo.com`, answers 404 and sets the cookie),
  then the crumb (`/v1/test/getcrumb`), then the real call with `crumb=...`. The cookie and crumb live in memory for one run only.
  On HTTP 401 or 403 it refreshes both once and retries once. The crumb is never printed or logged.
  The same helper works for Yahoo v10 `quoteSummary` and v7 `options`; no command uses them yet.
- Backup (named): E*TRADE quotes (read only, needs an ACTIVE token), 25 symbols per call, fewer fields (`null` = not provided).
  `data.source`, `data.fallback` and a `PRIMARY FAILED` warning name the switch. If both fail, the Yahoo error is the command error.
- Row fields: `symbol, name, exchange, marketState, price, change, changePct, open, dayHigh, dayLow, previousClose, volume, avgVolume3m,
  avgVolume10d, bid, ask, bidSize, askSize, marketCap, sharesOutstanding, fiftyTwoWeekHigh, fiftyTwoWeekLow, fiftyDayAverage,
  twoHundredDayAverage, trailingPE, forwardPE, epsTtm, epsForward, priceToBook, dividendYield, preMarketPrice, postMarketPrice,
  delayMinutes, quoteSource, priceTime, postMarketTime, preMarketTime, relativeVolume3m, source, asOf`.
  `relativeVolume3m` = `volume / avgVolume3m` is the only computed value (`null` when the average is 0 or missing).
- A symbol that the source does not return goes to `missing` (exit 10).
- Yahoo quotes can be delayed 15 to 20 minutes: see `delayMinutes` per row. A Yahoo run always prints a warning that says so.

## Barchart (unusual options page)

Not built. The page sits behind a bot wall (HTTP 202). The alternative that works today: `unusual-options` (E*TRADE chains).
Yahoo option chains are now reachable with the crumb helper and are the next candidate as a second source for `unusual-options`.
A headless browser was not added: it would be a new heavy dependency for one blocked page.
