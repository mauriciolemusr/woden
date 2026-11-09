# woden-data: scouting data gaps 8, 10, 13, 16 (lane scF, 2026-11-09)

Free sources only. Every command ends by itself and prints the usual JSON envelope.

## short-interest (gap 8, angle `squeeze`)

`woden-data short-interest [--symbols A,B] [--min-si-pct 15] [--limit 50] [--force-fallback]`

| Source | URL | Gives | Posted |
|---|---|---|---|
| FINRA Reg SHO daily | `cdn.finra.org/equity/regsho/daily/CNMSshvol<YYYYMMDD>.txt` | `short_volume_ratio` = short volume / total volume of the session | after each close |
| FINRA short interest | `cdn.finra.org/equity/otcmarket/biweekly/shrt<YYYYMMDD>.csv` | shares short, `days_to_cover`, change %. **No float.** | the 15th and the month end; the file posts about 7 business days later |
| Finviz screener | `finviz.com/screener.ashx?v=152&f=sh_short_o15&o=-shortinterestshare&c=...,25,30,31` | `si_pct_float`, float, short ratio (used as `days_to_cover` only when FINRA has none) | live, can be delayed |

- Screen mode (no `--symbols`): Finviz lists the names (short float above `--min-si-pct`, default 15, high to low, at most `--limit`). The FINRA files add the ratio and days to cover.
- `--symbols`: one row per symbol. No default minimum. A symbol with no data at all gets `source: "none"` and a warning.
- Finviz down in screen mode: the names come from the FINRA short interest file (highest `days_to_cover`, average volume >= 200,000, shares short >= 1,000,000). `si_pct_float` is null, `--min-si-pct` cannot run, and a warning says so. Exit 10 (partial).
- `--force-fallback`: skips both FINRA files, reads Finviz only. `short_volume_ratio` is null.
- A file that is not posted yet answers 403 or 404. The tool walks back to the newest file (8 days for Reg SHO, 8 candidate settlement dates for short interest).
- Class shares: Finviz writes `BRK-B`, Reg SHO writes `BF/B`, the short interest file writes `BFB`. The tool tries all spellings.
- Row: `symbol, name, short_volume_ratio, short_volume, total_volume, si_pct_float, short_interest_shares, days_to_cover, days_to_cover_source, si_change_pct, float_shares, price, sector, source, asOf, asOfParts, stale, staleReasons`.
- `stale` = the short-volume day is more than 4 days old, or the FINRA settlement date is more than 31 days old. The normal mid-cycle gap is not stale.
- `short_volume_ratio` is not short interest. A ratio of 0.5 is normal for many names (market makers sell short to fill buys).
- New host row in `http.py`: `cdn.finra.org` (browser user agent, 0.5 s gap).

## recent-ipos and ipo-watch (gap 10, angle `ipo`)

**The "empty ipoCalendar" was not a bad call.** The Nasdaq call (`api.nasdaq.com/api/ipo/calendar?date=YYYY-MM`, browser UA) returns 200 with rows. `ipoCalendar` keeps only the rows of the **watched** names (Anthropic, Anduril), and none of them has a Nasdaq deal yet. `ipo-watch` now also returns:

- `ipoUpcoming`: every upcoming Nasdaq deal (this month and next).
- `ipoPricedRecent`: every deal priced in the last 30 days.
- `currentFilings`: the newest S-1, S-1/A, F-1, F-1/A and 424B4 of **any** company. Source: the EDGAR current-filings atom feed `www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&type=<FORM>&output=atom` (4 requests, SEC user agent). `watch` is set when a watched name matches. The feed holds only the latest filings (about 100 per form).

**The EDGAR full-text 403 was a wrong path.** The code called `efts.sec.gov/LatestSearch/rest/search-index`, which answers 403 for every user agent. The working path is `efts.sec.gov/LATEST/search-index` (200 on 2026-11-09). `edgar_fts.FTS_URL` now uses it. The submissions backup stays.

`woden-data recent-ipos [--months 12] [--include-spacs] [--limit N] [--force-fallback]`

- One Nasdaq request per month (13 calls for 12 months). A past month is cached for a day, the current month for an hour.
- Row: `symbol, name, pricedDate, ipoPrice, currentPrice, pctVsIpo, daysSinceListing, exchange, sharesOffered, amount, spac, priceSource, priceTime, priceStale, source, asOf`.
- `daysSinceListing` counts from the priced date. The first trade is usually the next session.
- Current price: Yahoo quote, 100 symbols per call. Backup: E*TRADE quotes (`--force-fallback` goes there). A row with no quote has null price fields and a warning.
- SPACs (company name holds acquisition / merger / blank check) are left out unless `--include-spacs`. The count is in `counts.spacsLeftOut`.
- `ipoPrice` is null when Nasdaq lists no single price (bank conversions, ranges).
- The calendar has no backup source. A failed month is in `missing` (exit 10); the other months still come. All months failed = error.

## insiders value check (gap 13)

`woden-data insiders` sets `value_suspect` on every row. A row is suspect when its value is above **$5 billion** or above the **market cap** of its company. Suspect rows also get `value_suspect_reasons` and `value_check` (`1,067,000,000 shares x $25.5000 = $27.20B; reported value $27.20B; market cap $300,000,000`). **No row is dropped and no value is changed.** The top-level `valueSuspectCount` and a warning say how many rows are suspect.

- Market cap: one Yahoo quote call for the symbols with a row value of $100 million or more (100 symbols per call).
- Yahoo fails: the $5 billion rule still runs. A warning says the market cap check did not run, and `value_check` says `market cap not available`.

## SEC user agent (gap 16): no change

The map says the scripts send `woden-research no-reply@woden.local` and woden-data sends `woden-tools/<ver> (<contact>)`. Both forms work, so the code stays as it is:

- SEC fair access asks for a user agent that names the requester and gives a contact. `woden-tools/0.1.0 (Woden research tool (no-reply@woden.local))` does both, and it adds the tool version.
- Live check 2026-11-09: `efts.sec.gov`, `data.sec.gov` and `www.sec.gov` answered 200 with the current form and with the exact `woden-research no-reply@woden.local` form. A **browser** UA got 403 on `www.sec.gov`. So the UA form is not the cause of any SEC 403.
- The R-P1 guard stays: the contact must be `@woden.local` and `test_no_real_email.py` stays green. A test (`test_scF_ipo.py`) pins the form.
