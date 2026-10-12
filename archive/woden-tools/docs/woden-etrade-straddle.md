# woden-etrade: earnings straddle snapshots

Two read-only commands. They use `quotes`, `optionexpiredate` and `optionchains` only. They need a live E*TRADE token.
The token dies at midnight New York time, so call them in the daytime, while the token is alive.

## What the collector should call

Once per trading day, in the daytime (for example 10:30 New York). Take the earnings rows from `woden-data` and give the file to `straddles`:

```
uv run --project C:/Users/you/Documents/dev/code/woden-tools woden-data earnings --symbols <watchlist,comma,separated> --from <today> --to <today+25> > earnings.json
uv run --project C:/Users/you/Documents/dev/code/woden-tools woden-etrade straddles --from-file earnings.json --days 14 --store
```

* `earnings.json` is the output of `woden-data earnings` or `woden-data earnings-window`. Both have `data.rows[]` with `symbol`, `date`, `time`.
* A plain list works too: one line per row, `SYM YYYY-MM-DD [BMO|AMC]`. A `#` starts a comment.
* `--days N` keeps earnings dates from today up to N calendar days ahead (New York). Default 14.
* `--store` appends each snapshot to `var/etrade-snapshots.sqlite` (table `straddle_snapshots`). `--db PATH` picks another file.
* Default deadline is 300 s. A run of 20 symbols makes about 60 requests.
* Exit 0: all rows done. Exit 10: some symbols failed; the rest are in `data.rows` and `data.failed` lists the reasons. Exit 3: no live token.

For one symbol:

```
uv run woden-etrade straddle MSFT --earnings 2026-10-28 --time AMC
```

## Bracketing expiry rule

One pure function: `straddle.pick_expiry`.

| Earnings time | Rule | Why |
|---|---|---|
| `BMO` | first expiry on or after the earnings date | the move happens at the open of that day; an expiry that day holds it |
| `AMC` | first expiry strictly after the earnings date | the move happens after the close; an expiry that day misses it |
| `unknown` | same as `AMC` | safe choice: it holds the move in both cases |

* A weekend earnings date takes the next expiry after it.
* `expiry.previousExpiry` is the expiry before the chosen one. `expiry.daysAfterEarnings` is the day count from the earnings date.
* No expiry that fits: error `api_error` (exit 6) with the reason `no option expiry after <date>`.

## Straddle arithmetic

* Price: the last trade of the quote. `underlying.quoteStatus` shows `REALTIME`, `DELAYED`, `CLOSING` and so on. The tool warns when the status is not `REALTIME` during market hours.
* ATM strike: the strike nearest to the price. A tie gives the lower strike. `atm.strikeBelow` and `atm.strikeAbove` are the neighbours.
* Leg `mid` = (bid + ask) / 2. It is `null` (with a warning) when bid or ask is 0 or missing. It is never 0.
* Wide market warning: (ask - bid) / mid above 0.25 on a leg.
* `straddle.mid` = call mid + put mid. `straddle.ask` = call ask + put ask.
* `impliedMovePct` = `straddle.mid` / price * 100, two decimals.
* `breakevenLow` and `breakevenHigh` = strike - and + `straddle.mid`.
* If any needed number is `null`, the straddle numbers are `null`. After the close some strikes show bid 0 and ask 0; the next daytime run fixes it.

## Output

`straddle`: `data` = `{symbol, earnings{date,time}, underlying, expiry, atm, call, put, straddle, asOf}`.
Each block has `source` and `asOf`. `earnings.source` is `caller` because the date comes from the input, not from E*TRADE.

`straddles`: `data` = `{count, rows[], stored{path,rows}|null, requests, seconds, failed[]?}`.
Each row: `symbol, earnings, time, expiry, rule, underlying, strike, callMid, putMid, straddleMid, impliedMovePct, ivCall, ivPut, warnings`.

## Store

Table `straddle_snapshots` (append only): `taken_at, symbol, earnings_date, earnings_time, expiry, strike, underlying, straddle_mid, implied_move_pct, iv_call, iv_put, json`. The `json` column holds the full snapshot. A snapshot holds no account number and no token.
