"""Call ledger and weekly review (v2 lane L9).

One SQLite file (`var/ledger.sqlite`, or env `WODEN_LEDGER_DB`). Parts:
- `fills`: broker fills (woden-etrade transactions) -> normalised fill rows and cash flows.
- `trades`: one row per position, built from fills (buy = open, more buys = add, partial sell = cut, flat = close).
- `calls`: Woden's calls, taken or not. A call with no matching broker buy is a paper trade (owner decision 1).
- `exits`: each cut, close and hold past the cut level, with the 5/10/20-session follow.
- `shadow`: the account against a SPY shadow account that buys SPY with each deposit on the same day.
- `review`: the weekly tables. Code computes the tables; Woden writes the lessons.

Nothing here places a trade. The ledger reflects only holdings the broker reports (stale rows are marked `not_held`).
Every price and dollar figure carries an as-of date and a source. A missing value is the word MISSING, never 0.
"""

MISSING = "MISSING"
