# woden-data core: how to add a command

This file is the whole interface for a new command. You add files. You do not edit any
file of the core (`cli.py`, `http.py`, `cache.py`, `core.py`, `bardata.py`, `sources/__init__.py`).

## 1. Add a command

Create `src/woden_data/commands/<name>.py` with four names:

```python
from ..core import Context, Result

NAME = "earnings"                 # the sub-command: `woden-data earnings`
HELP = "Earnings calendar."       # one line for --help

def add_arguments(parser):        # an argparse sub-parser; add your own arguments
    parser.add_argument("--from", dest="start")

def run(args, ctx: Context) -> Result:
    ...
    return Result(data, warnings)
```

- `cli.py` finds every module in `woden_data.commands` by itself (`pkgutil.iter_modules`). There is no list.
- A module whose file name starts with `_` is a helper and is skipped.
- A module that fails to import, or lacks one of the four names, breaks only its own command. `woden-data <that command>` prints one JSON error line (`command_unavailable`) and exits 6. The other commands work.
- `cli.py` adds `--timeout SECONDS` and `--no-cache` to every command. Do not add them again.
- Optional: `DEFAULT_TIMEOUT = 120.0` in your module sets the default deadline (the default is 60 s).
- Shared code for several of your commands goes in a module with a `_` prefix, or outside `commands/`.
- Do not use the words `order`, `preview` or `cancel` in code or comments (also inside longer words). One test greps `src` for them.

## 2. What `ctx` gives you

| Name | What it is |
|---|---|
| `ctx.deadline` | `Deadline`. `remaining()`, `check()`, `sleep(s)`. The client checks it before every request and every sleep. |
| `ctx.http` | The GET-only `Client` (section 3). |
| `ctx.cache` | The SQLite `Cache` (section 4). |
| `ctx.no_cache` | True when the user gave `--no-cache`. |
| `ctx.now()` | The current time, UTC, timezone-aware. Use this, not `datetime.now()`. Tests replace it. |
| `ctx.fetch(...)` | GET plus response cache in one call (section 4). |
| `ctx.clock` | The `woden_data.clock` module (`now`, `monotonic`, `sleep`). |

Use `output.iso_ny(moment)` to print a time in New York time. Use `output.NY` for the zone.

## 3. Call the HTTP client

```python
data = ctx.http.get("https://api.nasdaq.com/api/calendar/earnings", {"date": "2026-10-12"})   # parsed JSON
text = ctx.http.get(url, expect="text")           # the body as text (CSV, RSS, XML)
data = ctx.http.get(url, accept="application/json")  # a different Accept header
```

- GET only. https only. The host must be in the table `HOSTS` in `http.py` (14 hosts, each with a policy: user agent kind, `Accept`, minimum gap in seconds). Any other host, a non-GET method, or a redirect to another host raises `HostNotAllowed` before a socket opens.
- To add a host, add one row to `HOSTS`. That is a change of the security model: ask the main first.
- Pacing is automatic and holds across processes (the last request time per host is in the SQLite file). You do not sleep yourself.
- Retries are automatic: HTTP 429 or a "too many requests" body: 2 retries with backoff, then `RateLimited` (exit 4). HTTP 5xx: 2 retries, then `Unavailable` (exit 5). Network error or timeout: 1 retry, then `NetworkError` (exit 7). A 200 that is not JSON when you asked for JSON: `SourceError` (exit 6). HTTP 404: `NotFound` (a `SourceError`, exit 6): catch it if 404 has a meaning for you (for example an unknown symbol).
- SEC hosts need a contact. The client builds the user agent from `config.sec_contact()`. If the setting is missing it raises `ConfigError` (exit 9, reason "set WODEN_DATA_SEC_CONTACT for the SEC user agent: use the @woden.local placeholder, never a personal email"). Do not catch it.
- Ask without waiting: `ctx.http.may_call("www.reddit.com")` is True when a call is allowed now. `ctx.http.wait_needed(host)` gives the seconds to wait. Neither takes a slot. Reddit has a 65 s gap: a command can skip Reddit when `may_call` is False and add a warning.
- `ctx.http.requests_made` counts the requests sent (retries included).

## 4. Cache

```python
data, info = ctx.fetch(url, params, source="nasdaq_earnings", ttl=3600)
# info.hit (bool), info.fetched_at (datetime, UTC), info.to_dict() -> {"hit": ..., "fetchedAt": "..."}
```

- `ttl` is in seconds and is your choice. A cached reply younger than `ttl` is used, unless `ctx.no_cache` is true. A fresh reply is always stored.
- Put `info.to_dict()` in your data as `"cache"`. The output must always say where the data came from.
- Lower level: `ctx.cache.get_response(key, ttl, ctx.now())` returns `(body, fetched_at)` or None; `ctx.cache.put_response(key, source, body, ctx.now())` stores a text body.
- The file is `var/data.sqlite` (gitignored). The env `WODEN_DATA_DB` changes the path (tests use a temp file). Two processes can use it at the same time.
- Daily bars: use `bardata.load(ctx, "GME")`. It returns a `Loaded` with `rows` (oldest first), `meta`, `source`, `cache`, `partial` and `warnings`. Do not call the Yahoo source yourself.
- A new source for bars: add a file in `woden_data/sources/` with `KIND = "bars"`, `NAME`, `SOURCE` and `fetch(ctx, symbol) -> BarSet`. Select it with env `WODEN_DATA_BARS_SOURCE=<NAME>`. Callers do not change.

## 5. Build a Result

```python
return Result(
    data,                      # a dict (or list). It goes to the envelope as "data".
    warnings=["text"],         # list of short strings. Stale or missing values go here.
    missing=[{"symbol": "X", "reason": "..."}],   # any item here makes the result partial
    extra={},                  # more top-level envelope keys (rare)
)
```

Rules for `data`:

- Every number sits in a block that has `source` (for example `"yahoo_chart"`) and `asOf` (the date or time the source data is from; the fetch time when the source gives none).
- A missing value is `null` plus a warning. Never `0`, never a silent default.
- Round in the output only: prices to 4 decimals, ratios and percents to 2. Compute on full precision.
- Add `"cache": info.to_dict()` where you read through the cache.

`cli.py` makes the envelope:

- `missing` empty: stdout `{"ok": true, "command", "asOf", "data", "warnings"}`, exit 0.
- `missing` not empty: stdout the same envelope with `"ok": false, "complete": false, "missing": [...], "error": "partial_data", "reason"`, exit 10. Your `data` is still printed. Never return partial data as complete.
- You raise an error from `woden_data.errors` when the whole command fails: nothing on stdout, one JSON line on stderr, the exit code of the class.

## 6. Errors and exit codes

Raise these from `woden_data.errors`. Each has a fixed exit code (defined once in `config.py`).

| Class | Exit | Use |
|---|---|---|
| `UsageError` | 2 | bad argument, unknown symbol |
| `RateLimited` | 4 | a source limits you (the client raises it for you) |
| `Unavailable` | 5 | source HTTP 5xx (the client raises it) |
| `SourceError` (`NotFound`, `HostNotAllowed`) | 6 | wrong type, field missing, shape changed, HTTP 4xx |
| `NetworkError`, `DeadlineExceeded` | 7 | network, timeout |
| `ConfigError` | 9 | a setting is missing |
| `PartialData` | 10 | `cli.py` raises it for you when `missing` is not empty |

The reason text must be short and safe. It must hold no URL, no response body and no secret.

## 7. Settings

`config.setting("NAME")` reads env `WODEN_DATA_NAME`, then the key `NAME` in `var/woden-data.json` (gitignored), else returns None. There is no default in the repo. No setting holds a secret in this tool.

## 8. Tests

- Put tests in `tests/data/`. The own `conftest.py` there gives you: a fake clock (Saturday 2026-10-10 12:00 New York, jitter 1.0), a temp SQLite file, blocked sockets, the fixture `web` (scripted replies: `web.add(url_regex, R(status, body, content_type), ...)`, replies are used in order and the last repeats), and `run(*argv)` that returns `(exit_code, stdout_json, stderr_json)`.
- Put recorded replies in `tests/fixtures/data/`.
- No network in the suite. The old E*TRADE tests must stay unchanged and green.
