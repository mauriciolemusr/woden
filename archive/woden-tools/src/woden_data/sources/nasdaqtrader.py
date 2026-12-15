"""Nasdaq Trader `options.txt`: every listed option contract, one row each. We keep the unique underlyings.

The file is pipe-delimited with a header line and a footer line (`File Creation Time: ...`).
It has about 1.7 million rows. It is read as a stream, line by line, and never held in memory.
"""

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime
from urllib.parse import urljoin

import requests

from .. import config, http
from ..core import Context
from ..errors import NetworkError, NotFound, RateLimited, SourceError, Unavailable
from ..output import NY

SOURCE = "nasdaqtrader_options"
URL = "https://www.nasdaqtrader.com/dynamic/SymDir/options.txt"

MIN_SYMBOLS = 2000
MAX_SYMBOLS = 10000
SYMBOL_COLUMN = "underlying symbol"
FOOTER = "file creation time"
CHECK_EVERY = 20000  # lines between two deadline checks
MAX_BAD_SHARE = 0.01  # more short rows than this = the shape changed
_SYMBOL = re.compile(r"^[A-Z0-9.^=-]{1,12}$")
_TRUE = {"Y", "YES", "T", "TRUE", "1"}
_TIME_FORMATS = ("%m%d%Y%H:%M", "%m%d%Y %H:%M", "%m/%d/%Y %H:%M", "%m/%d/%Y %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M")


@dataclass
class Parsed:
    symbols: set[str] = field(default_factory=set)
    file_time: datetime | None = None
    rows: int = 0
    bytes: int = 0
    skipped_test: int = 0
    bad_symbols: int = 0
    short_rows: int = 0
    test_column: str | None = None


def parse_file_time(text: str) -> datetime | None:
    """The time in a footer such as `File Creation Time: 1010202613:05|||`. New York time. None if unreadable."""
    value = text.split(":", 1)[1] if ":" in text else ""
    value = value.split("|", 1)[0].strip()
    for fmt in _TIME_FORMATS:
        try:
            return datetime.strptime(value, fmt).replace(tzinfo=NY)
        except ValueError:
            continue
    return None


def parse_lines(lines: Iterable[bytes | str], check: Callable[[], None] | None = None) -> Parsed:
    """Read the header, the rows and the footer. Return the unique underlying symbols and counters.

    The columns come from the header names, not from a fixed position. `check` runs now and then
    (the caller passes the deadline check).
    """
    out = Parsed()
    column = test_column = None
    width = 0
    for number, raw in enumerate(lines):
        if check is not None and number % CHECK_EVERY == 0:
            check()
        line = raw.decode("latin-1") if isinstance(raw, bytes) else raw
        out.bytes += len(raw) + 1
        line = line.strip()
        if not line:
            continue
        if column is None:  # the header
            names = [n.strip().lower() for n in line.split("|")]
            if SYMBOL_COLUMN not in names:
                raise SourceError("options file header has no Underlying Symbol column (the shape changed)")
            column, width = names.index(SYMBOL_COLUMN), len(names)
            for i, name in enumerate(names):
                if "test" in name:
                    test_column = i
                    out.test_column = line.split("|")[i].strip()
            continue
        if line.lower().startswith(FOOTER):
            out.file_time = parse_file_time(line)
            continue
        parts = line.split("|")
        out.rows += 1
        if len(parts) < width:
            out.short_rows += 1
            continue
        if test_column is not None and parts[test_column].strip().upper() in _TRUE:
            out.skipped_test += 1
            continue
        symbol = parts[column].strip().upper()
        if symbol in out.symbols:
            continue
        if _SYMBOL.fullmatch(symbol):
            out.symbols.add(symbol)
        else:
            out.bad_symbols += 1
    if column is None:
        raise SourceError("options file is empty (the shape changed)")
    if out.rows and out.short_rows / out.rows > MAX_BAD_SHARE:
        raise SourceError("options file rows have too few columns (the shape changed)")
    return out


def _open(ctx: Context, url: str) -> requests.Response:
    """Open the stream. Same rules as the core client: GET, https, allowed hosts only, paced, deadline."""
    hops = 0
    retried = False
    while True:
        policy = http.check_allowed("GET", url)
        host = http.host_of(url)
        ctx.deadline.check()
        ctx.http._pace(host, policy)  # the same pacing table as every other request
        left = max(ctx.deadline.remaining(), 0.1)
        ctx.http.requests_made += 1
        try:
            resp = ctx.http.session.get(
                url,
                headers={"User-Agent": http.user_agent(policy), "Accept": policy.accept},
                timeout=(min(config.CONNECT_TIMEOUT, left), min(config.READ_TIMEOUT, left)),
                allow_redirects=False,
                stream=True,
            )
        except requests.RequestException:
            if retried:
                raise NetworkError(f"network error or timeout talking to {host}") from None
            retried = True
            continue
        status = resp.status_code
        if status in (301, 302, 303, 307, 308):
            target = resp.headers.get("Location")
            resp.close()
            hops += 1
            if not target or hops > config.MAX_REDIRECTS:
                raise SourceError(f"too many or empty redirects from {host}")
            url = urljoin(url, target)
            http.check_allowed("GET", url)
            continue
        if status == 200:
            return resp
        resp.close()
        if status == 429:
            raise RateLimited(f"{host} rate limit (HTTP 429)")
        if status >= 500:
            if retried:
                raise Unavailable(f"{host} not available (HTTP {status})")
            retried = True
            continue
        if status == 404:
            raise NotFound(f"HTTP 404 from {host}")
        raise SourceError(f"HTTP {status} from {host}")


def stream_symbols(ctx: Context, url: str = URL) -> Parsed:
    """Download `options.txt` as a stream and return the parsed counters and the symbol set."""
    resp = _open(ctx, url)
    try:
        try:
            return parse_lines(resp.iter_lines(chunk_size=1 << 16), ctx.deadline.check)
        except requests.RequestException:
            raise NetworkError(f"network error while reading from {http.host_of(url)}") from None
    finally:
        resp.close()
