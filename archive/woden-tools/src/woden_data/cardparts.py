"""Helpers for `card`: the Nasdaq earnings lookup, the date compare, the small blocks, the request counter.

Nothing here prints. The reuse rule: bars, technicals, news, mentions, StockTwits, Reddit and the
score are computed by the code that already does it. This module only adds what no command had yet.
"""

import re
import threading
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from urllib.parse import urlsplit

from . import output
from .core import CacheInfo, Context
from .errors import ConfigError, DataError, DeadlineExceeded, SourceError, UsageError
from .http import host_of
from .sources import nasdaq
from .sources._util import attempt, fetch_checked, parse_number

# ---- the Nasdaq per-symbol endpoints ----------------------------------------------------------

ENDPOINT_SOURCE = "nasdaq_earnings_date"
ENDPOINT_URL = "https://api.nasdaq.com/api/analyst/{symbol}/earnings-date"
SURPRISE_SOURCE = "nasdaq_earnings_surprise"
SURPRISE_URL = "https://api.nasdaq.com/api/company/{symbol}/earnings-surprise"
SURPRISE_TTL = 24 * 3600
SCAN_DAYS = 70  # calendar days ahead of today for the calendar scan
SCAN_MARGIN = 6.0  # seconds: below this, the scan starts no new day

_DATE_TEXT = re.compile(r"report earnings on\s+(\d{1,2}/\d{1,2}/\d{4})")
_ANNOUNCEMENT = re.compile(r":\s*([A-Z][a-z]{2} \d{1,2}, \d{4})\s*$")
_EPS = re.compile(r"consensus EPS forecast for the quarter is\s+(-?\(?\$?-?[\d,]+(?:\.\d+)?\)?)")
_ESTIMATES = re.compile(r"based on\s+(\d+)\s+analysts")
_QUARTER = re.compile(r"fiscal Quarter ending\s+([A-Za-z]{3,9}\s+\d{4})", re.I)
_NO_DATE = "hasn't provided us with the upcoming earnings report date"


class NotListed(SourceError):
    """Nasdaq answered that it does not know the symbol. A calendar scan would not help."""


def _message_code(reply) -> int | None:
    status = reply.get("status") if isinstance(reply, dict) else None
    messages = status.get("bCodeMessage") if isinstance(status, dict) else None
    if isinstance(messages, list) and messages and isinstance(messages[0], dict):
        code = messages[0].get("code")
        return code if isinstance(code, int) else None
    return None


def _us_date(text) -> date | None:
    try:
        return datetime.strptime(str(text).strip(), "%m/%d/%Y").date()
    except ValueError:
        return None


def parse_endpoint(reply) -> dict:
    """Read the reply of the earnings-date endpoint. Raise NotListed or ShapeError."""
    if not isinstance(reply, dict):
        raise nasdaq.ShapeError("earnings-date reply is not an object (the shape changed)")
    body = reply.get("data")
    if body is None:
        if _message_code(reply) == 1001:
            raise NotListed("Nasdaq does not know this symbol")
        raise nasdaq.ShapeError("earnings-date reply has no data block (the shape changed)")
    if not isinstance(body, dict) or not isinstance(body.get("reportText"), str):
        raise nasdaq.ShapeError("earnings-date reply has no reportText (the shape changed)")
    text = body["reportText"]
    announcement = body.get("announcement")
    found = _ANNOUNCEMENT.search(announcement) if isinstance(announcement, str) else None
    day = None
    if found:
        try:
            day = datetime.strptime(found.group(1), "%b %d, %Y").date()
        except ValueError:
            day = None
    if day is None:
        in_text = _DATE_TEXT.search(text)
        day = _us_date(in_text.group(1)) if in_text else None
    if day is None and _NO_DATE not in text:
        raise nasdaq.ShapeError("earnings-date text has no date and no 'not provided' note (the shape changed)")
    lower = text.lower()
    eps = _EPS.search(text)
    try:
        eps_value = parse_number(eps.group(1)) if eps else None
    except ValueError:
        eps_value = None
    estimates = _ESTIMATES.search(text)
    quarter = _QUARTER.search(text)
    return {
        "date": day,
        "time": None if day is None else "BMO" if "before market open" in lower else "AMC" if "after market close" in lower else "unknown",
        "epsEstimate": eps_value,
        "numEstimates": int(estimates.group(1)) if estimates else None,
        "fiscalQuarter": quarter.group(1) if quarter else None,
        "estimated": None if day is None else ("derived from an algorithm" in lower or " is estimated to" in lower),
    }


@dataclass
class Found:
    """Result of the Nasdaq next-date lookup."""

    part: dict
    warnings: list[str] = field(default_factory=list)
    infos: list[CacheInfo] = field(default_factory=list)
    error: DataError | None = None  # set when the part has status "error"


def _iso(day: date | None) -> str | None:
    return day.isoformat() if day else None


def _error_part(source: str, method: str, reason: str) -> dict:
    return {"status": "error", "source": source, "method": method, "asOf": None, "date": None, "reason": reason}


def _from_endpoint(symbol: str, parsed: dict, info: CacheInfo) -> dict:
    note = None
    if parsed["date"] is None:
        note = f"Nasdaq has no upcoming earnings date for {symbol} (its vendor gave none); the date is null, not unknown"
    return {
        "status": "ok",
        "source": ENDPOINT_SOURCE,
        "method": "symbol_endpoint",
        "asOf": output.iso_ny(info.fetched_at),
        "date": _iso(parsed["date"]),
        "time": parsed["time"],
        "epsEstimate": parsed["epsEstimate"],
        "numEstimates": parsed["numEstimates"],
        "fiscalQuarter": parsed["fiscalQuarter"],
        "estimated": parsed["estimated"],
        "note": note,
        "cache": info.to_dict(),
    }


def scan_calendar(ctx: Context, symbol: str, today: date) -> Found:
    """Read the Nasdaq calendar day by day from `today` up to SCAN_DAYS ahead. Stop at the first day with `symbol`.

    A day that is in the cache costs no request. A day that fails is skipped and counted.
    """
    last = today + timedelta(days=SCAN_DAYS)
    days = [d for d in (today + timedelta(days=i) for i in range(SCAN_DAYS + 1)) if d.weekday() < 5]
    infos: list[CacheInfo] = []
    warnings: list[str] = []
    failed: list[str] = []
    scanned = 0
    stopped = None
    first_error: DataError | None = None
    hit = None
    for day in days:
        if ctx.deadline.remaining() < SCAN_MARGIN:
            stopped = "the deadline was near"
            break
        got, error = attempt(nasdaq.fetch_day_detail, ctx, day)
        if error is not None:
            first_error = first_error or error
            if isinstance(error, DeadlineExceeded):
                stopped = "the deadline passed"
                break
            failed.append(day.isoformat())
            continue
        scanned += 1
        infos.append(got.info)
        warnings.extend(got.warnings)
        row = next((r for r in got.rows if r["symbol"] == symbol), None)
        if row is not None:
            hit = (day, row, got.info)
            break
    base = {"source": nasdaq.SOURCE, "method": "calendar_scan", "scanFrom": today.isoformat(), "scanTo": last.isoformat(),
            "daysScanned": scanned, "daysFailed": len(failed)}
    if hit is not None:
        day, row, info = hit
        if failed:
            warnings.append(
                f"earnings scan skipped {len(failed)} failed day(s) before {day.isoformat()}; "
                "the date could be earlier than shown"
            )
        part = {
            "status": "ok", **base, "asOf": output.iso_ny(min(i.fetched_at for i in infos)),
            "date": day.isoformat(), "time": row["time"], "epsEstimate": row["epsEstimate"],
            "numEstimates": row["numEstimates"], "fiscalQuarter": row["fiscalQuarter"], "estimated": None, "note": None,
            "cache": {"hit": all(i.hit for i in infos), "daysFromCache": sum(1 for i in infos if i.hit),
                      "daysFetched": sum(1 for i in infos if not i.hit)},
        }
        return Found(part, warnings, infos)
    if stopped or failed or scanned == 0:
        reason = f"calendar scan incomplete: {scanned} day(s) read, {len(failed)} failed"
        if stopped:
            reason += f", stopped because {stopped}"
        part = _error_part(nasdaq.SOURCE, "calendar_scan", reason)
        part.update(base)
        return Found(part, warnings, infos, first_error or DeadlineExceeded(reason))
    part = {
        "status": "ok", **base, "asOf": output.iso_ny(min(i.fetched_at for i in infos)), "date": None, "time": None,
        "epsEstimate": None, "numEstimates": None, "fiscalQuarter": None, "estimated": None,
        "note": f"{symbol} is not in the Nasdaq calendar from {today.isoformat()} to {last.isoformat()}; the date is null, not unknown",
        "cache": {"hit": all(i.hit for i in infos), "daysFromCache": sum(1 for i in infos if i.hit),
                  "daysFetched": sum(1 for i in infos if not i.hit)},
    }
    return Found(part, warnings, infos)


def next_report(ctx: Context, symbol: str, today: date) -> Found:
    """The next report date from Nasdaq: the symbol endpoint first, the calendar scan when the endpoint fails."""
    try:
        parsed, info = fetch_checked(
            ctx, ENDPOINT_URL.format(symbol=symbol), None, source=ENDPOINT_SOURCE, ttl=nasdaq.TTL, parse=parse_endpoint
        )
    except (ConfigError, UsageError):
        raise
    except NotListed as error:
        return Found(_error_part(ENDPOINT_SOURCE, "symbol_endpoint", error.reason), error=error)
    except SourceError as error:  # the endpoint is gone or its shape changed: the calendar still works
        found = scan_calendar(ctx, symbol, today)
        found.warnings.insert(0, f"nasdaq symbol endpoint failed ({error.reason}); the calendar scan was used")
        return found
    except DataError as error:  # rate limit, network, deadline: the same host would fail again
        return Found(_error_part(ENDPOINT_SOURCE, "symbol_endpoint", error.reason), error=error)
    return Found(_from_endpoint(symbol, parsed, info), infos=[info])


def parse_surprise(reply) -> list[dict]:
    """The reported quarters of the earnings-surprise reply, or [] for `No record found`."""
    if not isinstance(reply, dict):
        raise nasdaq.ShapeError("earnings-surprise reply is not an object (the shape changed)")
    body = reply.get("data")
    if body is None:
        if _message_code(reply) == 1002:
            return []
        raise nasdaq.ShapeError("earnings-surprise reply has no data block (the shape changed)")
    table = body.get("earningsSurpriseTable") if isinstance(body, dict) else None
    rows = table.get("rows") if isinstance(table, dict) else None
    if not isinstance(rows, list):
        raise nasdaq.ShapeError("earnings-surprise reply has no rows (the shape changed)")
    return [r for r in rows if isinstance(r, dict)]


def last_report(ctx: Context, symbol: str) -> tuple[dict, CacheInfo | None]:
    """The latest past report date from the earnings-surprise endpoint. A failure gives status error, never raises."""
    try:
        rows, info = fetch_checked(
            ctx, SURPRISE_URL.format(symbol=symbol), None, source=SURPRISE_SOURCE, ttl=SURPRISE_TTL, parse=parse_surprise
        )
    except (ConfigError, UsageError):
        raise
    except DataError as error:
        return {"status": "error", "source": SURPRISE_SOURCE, "asOf": None, "date": None, "reason": error.reason}, None
    dated = [(d, r) for r in rows if (d := _us_date(r.get("dateReported"))) is not None]
    part = {"status": "ok", "source": SURPRISE_SOURCE, "asOf": output.iso_ny(info.fetched_at), "cache": info.to_dict()}
    if not dated:
        return {**part, "date": None, "note": f"Nasdaq has no report history for {symbol}; the date is null, not unknown"}, info
    day, row = max(dated, key=lambda pair: pair[0])
    return {
        **part,
        "date": day.isoformat(),
        "fiscalQuarterEnd": row.get("fiscalQtrEnd"),
        "eps": row.get("eps"),
        "epsConsensus": _number(row.get("consensusForecast")),
        "surprisePct": _number(row.get("percentageSurprise")),
        "note": None,
    }, info


def _number(value):
    try:
        return parse_number(value)
    except ValueError:
        return None


# ---- the E*TRADE compare ---------------------------------------------------------------------


def compare(nasdaq_date: str | None, etrade_date: str | None, etrade_status: str) -> tuple[bool | None, dict | None, str | None]:
    """Return (agree, disagreement, note). Never picks a date: both stay in the output."""
    if etrade_status != "ok":
        return None, None, f"no compare: the E*TRADE part is {etrade_status}"
    if nasdaq_date is None or etrade_date is None:
        who = "Nasdaq" if nasdaq_date is None else "E*TRADE"
        return None, None, f"no compare: {who} gives no date"
    if nasdaq_date == etrade_date:
        return True, None, None
    days = abs((date.fromisoformat(etrade_date) - date.fromisoformat(nasdaq_date)).days)
    return False, {"nasdaq": nasdaq_date, "etrade": etrade_date, "days": days}, None


# ---- small blocks ----------------------------------------------------------------------------


def clean_link(link: str | None) -> str | None:
    """A link without the query string and without the fragment."""
    if not link:
        return None
    parts = urlsplit(link.strip())
    if not parts.scheme or not parts.netloc:
        return None
    return f"{parts.scheme}://{parts.netloc}{parts.path}"


def price_block(loaded, tech: dict) -> dict:
    """Last finished close, change %, 52 week range. No bar list."""
    rows = loaded.rows[:-1] if loaded.partial else loaded.rows
    close = rows[-1]["close"]
    prev = rows[-2]["close"] if len(rows) > 1 else None
    return {
        "source": loaded.source,
        "status": "ok",
        "asOf": rows[-1]["date"],
        "date": rows[-1]["date"],
        "close": round(close, 4),
        "prevClose": None if prev is None else round(prev, 4),
        "changePct": None if not prev else round((close / prev - 1) * 100, 2),
        "lastPrice": tech["lastPrice"],
        "range52w": tech["range52w"],
        "partialLastBar": loaded.partial,
        "cache": loaded.cache.to_dict(),
    }


def worst(statuses: list[str]) -> str:
    """ok when all ok, error when all error, skipped when all skipped, else partial. A skipped part is left out."""
    live = [s for s in statuses if s != "skipped"]
    if not live:
        return "skipped"
    if all(s == "ok" for s in live):
        return "ok"
    return "error" if all(s == "error" for s in live) else "partial"


# ---- jobs and request counts -----------------------------------------------------------------


class Tally:
    """Cache hits and misses of the whole card. Safe for threads."""

    def __init__(self):
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0

    def add(self, hit: bool, count: int = 1) -> None:
        with self._lock:
            if hit:
                self.hits += count
            else:
                self.misses += count


class CountingSession:
    """Counts the requests per host. Wraps the session of the HTTP client; safe for threads."""

    def __init__(self, inner):
        self._inner = inner
        self._lock = threading.Lock()
        self.counts: Counter = Counter()

    def get(self, url, **kwargs):
        with self._lock:
            self.counts[host_of(url)] += 1
        return self._inner.get(url, **kwargs)

    def __getattr__(self, name):  # hooks, close, mount: the same as the inner session
        return getattr(self._inner, name)

    @property
    def inner(self):
        return self._inner


class Outcome:
    """What a job gave: `value`, or `error` (a DataError, or the text of an unexpected one)."""

    def __init__(self, value=None, error: DataError | None = None, unexpected: str | None = None):
        self.value, self.error, self.unexpected = value, error, unexpected

    @property
    def ok(self) -> bool:
        return self.error is None and self.unexpected is None

    @property
    def reason(self) -> str | None:
        return self.error.reason if self.error is not None else self.unexpected


def guarded(call, *args) -> Outcome:
    """Run `call`. A source failure becomes an Outcome with an error. A bug becomes an Outcome with a safe text."""
    try:
        return Outcome(call(*args))
    except DataError as error:
        return Outcome(error=error)
    except Exception as error:  # the message may hold a URL
        return Outcome(unexpected=f"unexpected {type(error).__name__}")


def run_jobs(jobs: dict) -> dict[str, Outcome]:
    """Run each job in its own thread (one per host), wait for all, return name -> Outcome."""
    results: dict[str, Outcome] = {}

    def make(name, call):
        def work():
            results[name] = guarded(call)

        return work

    threads = [threading.Thread(target=make(name, call), name=f"card-{name}") for name, call in jobs.items()]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return results
