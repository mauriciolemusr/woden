# woden-data unusual-options

Per-contract option volume, open interest and IV, as E*TRADE reports them. The tool picks nothing.
You decide what is unusual (for example volume >= 3x open interest and >= 500 contracts): the fields to test are in each row.

```
woden-data unusual-options (--symbols A,B | --symbols-file PATH) [--expiries 3] [--max-dte D]
                           [--min-volume N] [--min-ratio X] [--summary-only] [--iv-history-db PATH] [--timeout 300]
```

- Source: E*TRADE `optionexpiredate` + `optionchains` (read only). Needs an ACTIVE token. The tool never logs in or renews;
  with a dead token it exits 5 and names the state. Per symbol: 1 + N requests (N = `--expiries`). At most 100 symbols per run.
- Expiries: the first `--expiries` expiries on or after today (default 3), optionally within `--max-dte` days.
- `rows[].expiries[]`: `expiry, dte, expiryType, contracts, callVolume, putVolume, callOpenInterest, putOpenInterest,
  putCallVolumeRatio, callVolumeShare, atm {strike, callIvPct, putIvPct, meanIvPct}, quoteType, chainTime`.
- `rows[].contracts[]`: `expiry, type, strike, osi, volume, openInterest, volOiRatio, oiZero, bid, ask, mid, spreadPct, lastPrice,
  ivPct, delta, inTheMoney, strikeVsPricePct, quoteTime`. `volOiRatio` is `null` when open interest is 0 (`oiZero: true`).
- Optional cuts: `--min-volume`, `--min-ratio` cut the contract rows only (rows with zero open interest drop under `--min-ratio`).
  Totals and `contractsRead` always cover the whole chain. `--summary-only` returns no contract rows.
- `--iv-history-db PATH`: adds `ivHistory` per symbol = the raw newest 60 rows of table `iv_history` in that SQLite file (read only):
  `date, atmIvPct, expiry, dte, eventInExpiry, asOf`. No percentile or score is computed.
- `quoteType` other than REALTIME (market closed) triggers a warning. `asOf` per row is the fetch time; `chainTime` is E*TRADE's own time stamp.
- Failure: a symbol whose chains cannot be read goes to `missing` with the E*TRADE reason (exit 10); other symbols stay.
  There is no backup source yet: Yahoo option chains need a crumb (open item 6).
