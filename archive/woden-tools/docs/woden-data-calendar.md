# woden-data: calendar commands (T8)

Three commands: `econ-calendar`, `ipo-watch`, `calendar`. All sources are free. No key. No secret.
They follow the core envelope and exit codes (`docs/woden-data-core.md`). All times are **Central Time (CT)**.

Rules that hold for all three:

- Every row has `source` and `asOf` (CT, ISO). A source that fails goes to `missing` (exit 10). The rest of the data still prints.
- Each source has a named backup and a `--force-fallback` path (see below). Tests: `tests/data/test_calendar.py`.
- The SEC hosts and BLS get the placeholder user agent `woden-tools/<ver> (<WODEN_DATA_SEC_CONTACT>)`. The contact must be at `@woden.local` (the guard in `config.sec_contact` refuses anything else). SEC pacing is at most 4 requests per second (`efts.sec.gov` gap 0.25 s; `www.sec.gov` and `data.sec.gov` keep the older 0.15 s row, and these commands send a handful of requests).
- A reply is cached only after its shape was checked. A changed shape is exit 6 for that source.

## Sources and live status (2026-11-06)

| Source | URL | Use | Live |
|---|---|---|---|
| BLS `bls.ics` | `www.bls.gov/schedule/news_release/bls.ics` | CPI, PPI, jobs (Employment Situation), JOLTS | 200. A **browser user agent gets 403** (Akamai). The bot user agent with a contact gets 200. The host uses the `sec` user agent. |
| BEA schedule | `www.bea.gov/news/schedule` | GDP estimates, Personal Income and Outlays (PCE) | 200 |
| Fed FOMC page | `www.federalreserve.gov/monetarypolicy/fomccalendars.htm` | decision (1:00 pm CT) and minutes | 200 |
| ForexFactory | `nfs.faireconomy.media/ff_calendar_thisweek.json` | consensus and prior; backup rows. **Unofficial. Current week only.** | 200 |
| EDGAR full-text | `efts.sec.gov/LatestSearch/rest/search-index` | primary for `ipo-watch` | **403 from this PC on 2026-11-06 (any user agent)**. The backup answered. The parser was built from the documented reply shape and tested on a synthetic fixture. |
| SEC submissions | `data.sec.gov/submissions/CIK##########.json` | backup (CIK known) | 200 |
| EDGAR company search | `www.sec.gov/cgi-bin/browse-edgar?...&output=atom` | backup (CIK unknown) | 200 |
| Nasdaq IPO calendar | `api.nasdaq.com/api/ipo/calendar?date=YYYY-MM` | priced / upcoming / filed | 200 |
| Nasdaq earnings | `api.nasdaq.com/api/calendar/earnings?date=D` | earnings dates (used by `calendar`) | 200 |

## econ-calendar

`woden-data econ-calendar [--from D] [--to D] [--force-fallback]`

- Default range: today (CT) to today + 30 days.
- Row: `date, time_ct, event, source, asOf`, plus `event_id` (`CPI_2026-11-10`), `kind`, and extras.
- Kinds: `CPI`, `PPI`, `JOBS`, `JOLTS` (BLS); `GDP`, `PCE` (BEA); `FOMC` (decision), `FOMC_MIN` (minutes) (Fed).
- Times: the sources give New York wall clock. The tool converts to CT with the real DST rules.
- FOMC decision: last day of the meeting, 2:00 pm ET = 13:00 CT. Minutes: the printed release date; when the page has none (future meetings) the row is `estimated: true` (decision + 21 days) and the event text says so.
- Consensus: when ForexFactory has a US event of the same kind and date, the official row gets `consensus: [{title, forecast, previous}]` and `consensusSource: "forexfactory (unofficial)"`. Consensus is a convenience. It is never an official number.
- A failed official source: `missing` entry, exit 10, and its kinds are filled from ForexFactory (`source: "forexfactory"`, `unofficial: true`) when ForexFactory has them. Those rows exist only for the current week.
- `--force-fallback`: skips BLS, Fed and BEA. Uses ForexFactory only. A warning says `FORCED FALLBACK`.

## ipo-watch

`woden-data ipo-watch [--watch-file F] [--workspace DIR] [--since D] [--force-fallback]`

- Watch list: `workspace/state/ipo_watch.json` (`{"watch": [{"name", "key", "cik"?}]}`). Created with Anthropic (key `ANT`, CIK 2130357) and Anduril (key `ANDURIL`) when missing. `--watch-file` reads another file.
- Forms: S-1, S-1/A, F-1, F-1/A, 424B4. Default `--since`: today - 120 days.
- Primary: EDGAR full-text search for the quoted company name. A hit counts only when the filer's display name holds the watched name (`match: "fts_company_name"`). A filing of another company that only mentions the name is counted in a warning and left out.
- Backup (on any primary failure, or `--force-fallback`): CIK known = submissions feed (`match: "cik"`). CIK unknown = company search to find CIKs by name, then submissions of up to 3 CIKs whose registered name holds the watched name (`match: "company_search"`). An unregistered company (Anduril today) gives no rows. That is a valid answer.
- Nasdaq IPO calendar (this month and next): rows whose company name holds a watched name, status priced / upcoming / filed. No backup: a failure is `missing`.
- Filing row: `form, filed, accn, url, company, cik, match`, plus `watch, key, source, asOf, event_id` (`ANT_S1A_0001628280-26-068676`).
- `--force-fallback` changes only the EDGAR path.

## calendar

`woden-data calendar [--write] [--days 30] [--ipo-lookback-days 14] [--symbols A,B] [--workspace DIR] [--force-fallback] [--skip-earnings] [--test-hit]`

- No `--write`: dry run. It prints `wouldAddLines` and writes nothing (it does not even create `ipo_watch.json`).
- Sources merged: `econ-calendar` rows (next `--days` days), IPO filings seen in the last `--ipo-lookback-days` days, Nasdaq IPO calendar rows, earnings dates.
- Earnings names: held names from `state/portfolio_state.json` (stock positions, option underlyings), watch names from `state/portfolio_plan.json` slots (cash-like symbols left out), plus `--symbols`. With no plan and no `--symbols`, only held names, with a warning. Nasdaq gives only BMO / AMC, so the time is nominal (`BMO` 07:00, `AMC` 15:30, unknown 08:00; `timeBasis: "nominal"`).
- `--write` writes:
  - `workspace/state/calendar.json`: `{schema, asOf, window, count, events, sources, failedSources}`. Each event has `event_id, kind, date, time_ct, event, source, asOf`. Atomic replace.
  - `workspace/actions/<date>.md`: one line per event.
- Event ids: `CPI_2026-11-10`, `FOMC_2026-12-09`, `FOMC_MIN_2026-11-18`, `ER_GME_2026-11-12`, `ANT_S1A_<accn>`, `ANDURIL_S1_<accn>`, `ANDURIL_IPOFILED_<dealId>`.
- A filing or an IPO calendar row that is already past lands in **today's** actions file (the day it is first seen), not in the old date file. A future dated event lands in its own day's file.
- Actions line: `- [ ] HH:MM | CAL <text> <!-- cal:EVENT_ID -->`.
- Actions safety:
  - **Append only.** Old bytes of a file stay as they are. Line endings (LF or CRLF) follow the file. If the last line has no newline, the tool ends it first.
  - **Backup** `<name>.md.bak-<today>` the first time a file is touched in a day. A new file has no backup.
  - **Idempotent.** An event id found in ANY `actions/*.md` is never added again. Run it twice: the second run adds 0.
  - It never edits or deletes a line that Woden wrote. A Woden line about the same event (for example a CPI line with no `cal:` comment) does not count as a match: the key is the event id only.
- A failed source: the command still writes the rest, keeps the old `calendar.json` rows of the failed source (`carriedOver: true`), and exits 10.
- `--test-hit`: plants a fake Anduril S-1 hit (a full-text fixture, parsed by the real parser), runs the write twice into a temp folder (or `--workspace`), with no network. Output: `itemAppears`, `actionsFile`, `runs` (second run adds 0). The live files are not touched.
- Default deadline 150 s (about 22 earnings requests for 30 days, 1 s apart; cached replies skip them).

## Cron (no model)

```
woden-data calendar --write
```

Suggested times (CT): Sunday 18:00 (weekly build), 07:00 and 16:45 on weekdays. See the lane report for the exact job text.
