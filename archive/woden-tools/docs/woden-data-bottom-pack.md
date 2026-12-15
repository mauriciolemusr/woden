# woden-data bottom-pack (lane bot, T6, 2026-11-06)

```
woden-data bottom-pack [--json] [--workspace DIR] [--levels-file F] [--basket-file F] [--refresh-breadth N]
                       [--record | --force-record] [--db FILE] [--no-etrade] [--force-fallback] [--timeout 120]
```

Raw data for the bottom-signal rows B1-B11. No verdict. No state call. Every row has `source`, `asOf` (CT), `age_sec`, `stale`.
Exit 10 (partial) when a row could not be built; the rows that worked are still in `data`.
Runtime on 2026-11-06: 4 s with a warm cache, 10 s with an empty cache (Yahoo charts for 12 symbols, 2 quote calls, Finviz, 1 E*TRADE quote call, 6 E*TRADE chain calls).

## Rows (`data`)

| Key | Content |
|---|---|
| `indexes[]` | SPY QQQ SMH IWM RSP: `price`, `pctToday`, `sma50`, `sma200`, `vsSma50Pct`, `vsSma200Pct`, `levels` |
| `drivers[]` | NVDA MSFT AAPL AMZN GOOGL META AVGO: `price`, `pctToday`, `sma200`, `vsSma200Pct`, `support{low20Close, sma50, vsLow20ClosePct, vsSma50Pct, belowLow20Close, belowSma50, rule}` |
| `breadth.rspSpy` | RSP price / SPY price now (`ratioToday`) against the mean of the daily close ratios of the last 20 completed sessions (`avg20Ratio`, `vsAvg20Pct`) |
| `breadth.basket` | share of the S&P 500 list (`workspace/regime/spdr-sector-map.json`, 515 names) above SMA50 and SMA200, from cached daily bars (below) |
| `breadth.market` | Finviz home page: advancing / declining, new high / new low, above / below SMA50 and SMA200, for all US issues (below) |
| `volumePace[]` | SPY and QQQ: `cumVolume`, `avg20Volume`, `sessionFraction`, `pace`, `recheck`, and `etradeCheck` (E*TRADE cumulative volume and the difference) |
| `vix` | VIX, VIX9D, VIX3M (`close`, `basis`, `asOf`, `age_sec`), `vixVix3m`, `vix9dVix`, `fallback` |
| `putCall[]` | SPY and QQQ: per expiry (2 nearest) call and put volume and open interest, `putCallVolume`, `putCallOpenInterest`, `topPutOiBelowPrice[3]`; `putWalls[3]` over both expiries |
| `crossAsset[]` | HYG, LQD, ^TNX, DX-Y.NYB `pctToday`; `HYG/LQD` ratio and its change |
| `levels` | `status: none` when `state/watch-levels.json` is missing (A3 file, W owns it). Each index row then has `levels: "none"` |
| `partial_signal_set`, `missing_signals` | always `true` today; lists B1/B3 (up/down volume) and B5 (Zweig, until 10 history rows exist) |
| `history` | what `--record` did (below) |
| `rules` | the definitions in words |

## Definitions

- A **completed session** is a daily bar dated before today, or dated today after 16:00 New York.
- SMA50, SMA200, avg20 volume and the 20 session low use completed sessions only. The price is the live Yahoo quote (15 minute delay on some indexes; `delayMinutes` is in `woden-data quote`).
- **Support** = lowest close of the last 20 completed sessions, and the SMA50. `belowLow20Close` is a fact, not a verdict.
- **Volume pace** = cumulative volume / (avg20 daily volume x session fraction). Fraction = minutes from 09:30 New York to the volume time / 390.
  After the close the fraction is 1 and `basis` is `last_session`. Half days are not modelled. `recheck: true` and a warning when pace > 5.
  Cumulative volume comes from the Yahoo quote. The E*TRADE quote volume is read as a cross-check (`etradeCheck.diffVsMainPct`).
- **Levels file** shapes accepted: `{"SPY": {"name": 739.51, ...}}` or `{"levels": {...}}`. Read only.
- **Put/call**: sums over the contracts of the 2 nearest expiries on or after today (E*TRADE chains, same code as `unusual-options`). The first expiry is usually today (0DTE).

## Basket breadth

- Reads the cached daily bars (`bars` table of the woden-data cache). It sends no request unless `--refresh-breadth N` is given.
- A symbol counts when its last cached bar is dated the newest session or the one before. Others are `staleExcluded`. Symbols with no bars are `noBars`
  (on 2026-11-06 these were 12 placeholder codes of the SPDR file such as `XASZ6`, `IXYZ6`). `Coverage` is in `coveragePct`; `stale: true` below 80%.
- The last cached close is the price. During the session that bar can be partial (fetched mid-session).
- `--refresh-breadth N` first fetches daily bars for up to N stale or missing symbols (about 1.6 per second; the Yahoo host gap is 0.5 s across processes).
  One run with `--refresh-breadth 480 --timeout 420` took 4 minutes on 2026-11-06 and moved coverage from 76% to 98%. `radar_scan` keeps the same cache fresh.
- Result on 2026-11-06 13:25 CT: 503 of 515 used; 62.2% above SMA50, 58.6% above SMA200. The Finviz all-US figure at the same time was 37% and 38%: the S&P 500 list is not the whole market.

## Breadth probe (item 3, 45 minute box)

Goal: NYSE up/down volume (B1, B3), advance/decline, new highs/lows (B5), with the existing host policy, no headless browser, no paid source.

| Source | Result |
|---|---|
| WSJ Markets Diary `wsj.com/market-data/stocks/marketsdiary` | HTTP 200, 743 KB. The page holds the table layout only (Diaries, Breakdown of Volumes). The numbers load in the browser from `public.marketdatacenter.shdsvc.dowjones.io`, which answers HTTP 403 `Missing Authentication Token` without the page token and a route the page does not print. **Not usable without a browser.** |
| Barchart `$UVOL`, `%24UVOL`, `stocks/indices/nyse/nyse` | HTTP 202 with an empty body on all three (bot challenge that needs JavaScript). **Not usable.** |
| Stooq `q/?s=^advn` | HTTP 200, 796 bytes (a stub, no data). |
| MarketWatch `investing/index/advdec` | HTTP 401. |
| NYSE `market-data/real-time/advances-declines` | HTTP 404. |
| Investing.com `indices/nyse-adv-dec` | HTTP 403. |
| TradingView `symbols/USI-ADV/` | HTTP 200, 249 KB, JavaScript page; the value comes over a websocket. Not parsed. |
| **Finviz home page `finviz.com/`** | HTTP 200. Four `market-stats` bars: advancing / declining (counts and %), new high / new low, above / below SMA50, above / below SMA200. **Used** (`sources/finviz_breadth.py`, host already in `http.HOSTS`, cache 2 minutes). |

What Finviz gives: counts of **issues** for **all US listed stocks** (NYSE, Nasdaq, AMEX; about 5,600). It gives no volume and no NYSE-only split.

- B1 and B3 (NYSE up/down volume, 90% days): **still missing**. `missing_signals` lists them.
- New highs / new lows: now present (`breadth.market.newHigh`, `newLow`). Removed from the missing list.
- B5 Zweig thrust: `breadth.market.zweigEma10` is the 10 day EMA of advancers / (advancers + decliners) over the stored `bottom_history.adv_ratio` rows.
  It is `null` until 10 daily rows exist (`rows`, `needed` say how many). The ratio is all-US, not NYSE-only, so use it as a proxy. The flag `partial_signal_set` stays `true`.

## Daily history: table `bottom_history` (key `date`)

- `--record` writes one row only after 14:55 CT on a weekday. Before that, or on a weekend, `history.written` is `false` with the reason. `--force-record` writes at any time (use a test `--db`).
- Default `--db`: `<workspace>/data/woden.db` (the live Woden database; `workspace/woden.db` is an empty file). The table is created on first use; missing columns are added.
- A second run on the same date updates the row. A new `null` never replaces a stored value (`COALESCE`).
- Columns: `date`, `recorded_at`, `source`, `spy_price`, `qqq_price`, `{spy,qqq}_exp1`, `{spy,qqq}_pc_vol_1`, `{spy,qqq}_pc_oi_1`, the same `_2`, `vix`, `vix9d`, `vix3m`, `vix_basis`,
  `vix_vix3m`, `vix9d_vix`, `rsp_spy`, `rsp_spy_avg20`, `pct_above_sma50`, `pct_above_sma200`, `basket_used`, `spy_vol_ratio`, `qqq_vol_ratio`,
  `advancing`, `declining`, `adv_ratio`, `new_high`, `new_low`, `us_above_sma50_pct`, `us_above_sma200_pct`.
- Holidays are not modelled: `--record` on a market holiday after 14:55 CT writes a row.

## --force-fallback

- VIX, VIX9D, VIX3M come from the CBOE history files (`basis: prior_close`, `vix.fallback` names the switch). In an open session this is also a `missing` item.
- The E*TRADE chains are not read. `putCall` is empty, `putCallNote` says why, and `missing` has one named `put/call skipped: ...` item per symbol. Exit 10.
- Yahoo quotes and charts have no backup: if they fail, the command fails.
- The same named errors appear when the E*TRADE token is not ACTIVE (this tool never logs in) or with `--no-etrade`.

## ANT listing event (lane bot item 4)

`ipo-watch` and `calendar --write` build the event id of a Nasdaq IPO calendar row from the watch key:
`ANT_LISTING_<YYYY-MM-DD>` for a priced deal (date = priced date), `ANT_PRICING_<YYYY-MM-DD>` for an expected pricing date.
A filed deal or a row with no date keeps `ANT_IPOFILED_<deal>`. The memory register (MEM-0008/0009) matches `ANT_LISTING*`. Fixture test only: no live Anthropic listing exists.
