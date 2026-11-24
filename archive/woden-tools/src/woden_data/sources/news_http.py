"""GET-only HTTP fetcher for the news watcher (lane v2-L4).

`woden_data.http.HOSTS` is not edited by this lane, so the watcher has its own small client with its own
allowlist. Rules: GET only, https only, a host must be in `ALLOWED_HOSTS` (also after a redirect), a hard timeout,
no log, no URL in any error text. The SEC user agent uses the placeholder contact (`config.sec_contact`), never a
real email. Pacing: one minimum gap per host inside one process; the command runs once and ends, so no state is kept.
"""

from __future__ import annotations

import threading
import time
from urllib.parse import urljoin, urlsplit

import requests

from .. import __version__, config

BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"
)

# host -> (user agent kind, min gap in seconds between two requests to the host)
ALLOWED_HOSTS: dict[str, tuple[str, float]] = {
    "www.sec.gov": ("sec", 0.2),
    "data.sec.gov": ("sec", 0.2),
    "www.financialjuice.com": ("browser", 0.5),
    "financialjuice.com": ("browser", 0.5),
    "t.me": ("browser", 1.0),
    "www.nasdaqtrader.com": ("browser", 1.0),
    "www.nyse.com": ("browser", 1.0),
    "www.whitehouse.gov": ("browser", 0.5),
    "www.prnewswire.com": ("browser", 0.5),
    "public.api.bsky.app": ("browser", 0.3),
    "news.google.com": ("browser", 1.0),
    "www.federalreserve.gov": ("browser", 1.0),
    "query1.finance.yahoo.com": ("browser", 0.3),
    # company newsroom feeds (one host each)
    "nvidianews.nvidia.com": ("browser", 0.5),
    "www.apple.com": ("browser", 0.5),
    "news.microsoft.com": ("browser", 0.5),
    "about.fb.com": ("browser", 0.5),
    "blog.google": ("browser", 0.5),
    "investor.gamestop.com": ("browser", 0.5),
    "ir.amd.com": ("browser", 0.5),
    "www.intc.com": ("browser", 0.5),
    "ir.netflix.net": ("browser", 0.5),
}

TIMEOUT = (6.0, 12.0)  # connect, read
MAX_BYTES = 6_000_000
_REDIRECTS = (301, 302, 303, 307, 308)


class FetchError(Exception):
    """A fetch failed. The text holds the host and a fixed reason only: never a URL, a header or a body."""


def check_url(url: str) -> str:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or host not in ALLOWED_HOSTS or parts.username or parts.password or parts.port not in (None, 443):
        raise FetchError(f"host {host or '?'} is not allowed")
    return host


def user_agent(kind: str) -> str:
    if kind == "sec":
        return f"woden-tools/{__version__} ({config.sec_contact()})"
    return BROWSER_UA


class Fetcher:
    """One run's fetcher. `get_text(url)` returns the body text; raises FetchError."""

    def __init__(self, session: requests.Session | None = None, sleep=time.sleep, monotonic=time.monotonic):
        self.session = session or requests.Session()
        self._sleep, self._mono = sleep, monotonic
        self._last: dict[str, float] = {}
        self._lock = threading.Lock()
        self.requests_made = 0

    def _pace(self, host: str, gap: float) -> None:
        with self._lock:
            now = self._mono()
            ready = max(now, self._last.get(host, 0.0) + gap)
            self._last[host] = ready
        if ready > now:
            self._sleep(ready - now)

    def get_text(self, url: str, accept: str = "*/*") -> str:
        for _hop in range(4):
            host = check_url(url)
            kind, gap = ALLOWED_HOSTS[host]
            self._pace(host, gap)
            self.requests_made += 1
            try:
                resp = self.session.get(
                    url, headers={"User-Agent": user_agent(kind), "Accept": accept}, timeout=TIMEOUT,
                    allow_redirects=False,
                )
            except requests.RequestException:
                raise FetchError(f"network error or timeout talking to {host}") from None
            if resp.status_code in _REDIRECTS and resp.headers.get("Location"):
                url = urljoin(url, resp.headers["Location"])
                continue
            if resp.status_code != 200:
                raise FetchError(f"HTTP {resp.status_code} from {host}")
            if len(resp.content) > MAX_BYTES:
                raise FetchError(f"reply from {host} is too large")
            return resp.content.decode("utf-8-sig", errors="replace")
        raise FetchError("too many redirects")
