"""GET-only HTTP client: host allowlist, policy per host, retries, pacing, deadline.

One `request` method sends every call. It accepts GET only, https only, and only
hosts in `HOSTS`. Redirects are followed by hand and only to a host in `HOSTS`.
It never logs, and no exception text holds a URL, a header or a response body:
reasons are built from fixed words plus the host name and the HTTP status.

Pacing holds across processes: the last request time per host lives in the SQLite
file (see `cache.Cache.reserve_slot`).
"""

import json
import re
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

import requests

from . import __version__, clock, config
from .cache import Cache
from .deadline import Deadline
from .errors import (
    HostNotAllowed,
    NetworkError,
    NotFound,
    RateLimited,
    SourceError,
    Unavailable,
)

BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"
)

YAHOO_COOKIE_URL = "https://fc.yahoo.com/"
YAHOO_CRUMB_URL = "https://query1.finance.yahoo.com/v1/test/getcrumb"
JSON_ACCEPT = "application/json, text/plain, */*"
FEED_ACCEPT = "application/rss+xml, application/atom+xml, application/xml, text/xml, */*"
CSV_ACCEPT = "text/csv, text/plain, application/json, */*"


@dataclass(frozen=True)
class HostPolicy:
    ua: str  # "browser" or "sec"
    accept: str
    min_gap: float  # seconds between two requests to the host, across processes
    retries_rate: int = config.RETRIES_RATE_LIMIT
    retries_server: int = config.RETRIES_SERVER
    retries_network: int = config.RETRIES_NETWORK
    scheme: str = "https"  # "http" only for a host that has no https (OpenInsider); GET of public pages only


# The only hosts this tool can reach. Any other host raises before a socket opens.
HOSTS: dict[str, HostPolicy] = {
    "query1.finance.yahoo.com": HostPolicy("browser", JSON_ACCEPT, 0.5),
    "query2.finance.yahoo.com": HostPolicy("browser", JSON_ACCEPT, 0.5),
    "feeds.finance.yahoo.com": HostPolicy("browser", FEED_ACCEPT, 0.5),
    "api.nasdaq.com": HostPolicy("browser", JSON_ACCEPT, 1.0),
    "www.nasdaq.com": HostPolicy("browser", FEED_ACCEPT, 1.0),
    "www.sec.gov": HostPolicy("sec", JSON_ACCEPT, 0.2),  # 5 requests a second at most (lane news, 11/06)
    "data.sec.gov": HostPolicy("sec", JSON_ACCEPT, 0.2),
    "apewisdom.io": HostPolicy("browser", JSON_ACCEPT, 1.0),
    "api.stocktwits.com": HostPolicy("browser", JSON_ACCEPT, 1.0),
    "www.reddit.com": HostPolicy("browser", FEED_ACCEPT, 65.0),
    "cdn.cboe.com": HostPolicy("browser", CSV_ACCEPT, 0.5),
    "cdn-api.cboe.com": HostPolicy("browser", CSV_ACCEPT, 0.5),  # redirect target of cdn.cboe.com
    "www.cboe.com": HostPolicy("browser", "text/html, */*", 1.0),  # daily put/call page (free, read only; geass 11/24)
    "home.treasury.gov": HostPolicy("browser", CSV_ACCEPT, 1.0),
    "www.nasdaqtrader.com": HostPolicy("browser", "text/plain, */*", 1.0),
    "openinsider.com": HostPolicy("browser", "text/html, */*", 1.0, scheme="http"),  # backup for `insiders`; no https
    "finviz.com": HostPolicy("browser", "text/html, */*", 1.0),  # backup for `insiders`; needs browser UA
    "fc.yahoo.com": HostPolicy("browser", "*/*", 0.5),  # answers 404 and sets the cookie for the Yahoo crumb
    # T8 calendar hosts. BLS refuses a browser UA (403) and accepts a plain bot UA with a contact: use the "sec" UA.
    "www.bls.gov": HostPolicy("sec", "text/calendar, text/plain, */*", 1.0),
    "www.federalreserve.gov": HostPolicy("browser", "text/html, */*", 1.0),
    "www.bea.gov": HostPolicy("browser", "text/html, */*", 1.0),
    "nfs.faireconomy.media": HostPolicy("browser", JSON_ACCEPT, 1.0),  # ForexFactory week JSON; unofficial backup
    # company-news / market-headlines: Google News RSS search and the PR Newswire feed (no key; browser UA)
    "news.google.com": HostPolicy("browser", FEED_ACCEPT, 1.0),
    "www.prnewswire.com": HostPolicy("browser", FEED_ACCEPT, 1.0),
    "efts.sec.gov": HostPolicy("sec", JSON_ACCEPT, 0.25),  # EDGAR full-text search; at most 4 requests per second
    # lane scF (2026-11-09): FINRA Reg SHO daily short volume + bi-monthly short interest files (public CDN, browser UA)
    "cdn.finra.org": HostPolicy("browser", "text/plain, text/csv, */*", 0.5),
    # lane earnloop (2026-12-01): Earnings Whispers week page (plain GET, browser UA; the API and stock pages need a browser)
    "www.earningswhispers.com": HostPolicy("browser", "text/html, */*", 1.0),
}

_REDIRECTS = (301, 302, 303, 307, 308)
_RATE_BODY = re.compile(r"too many requests|rate limit", re.I)


def host_of(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


def check_allowed(method: str, url: str) -> HostPolicy:
    """Raise unless this is a GET over https to a host in `HOSTS`. Return the host policy."""
    if method != "GET":
        raise HostNotAllowed("only GET requests are allowed")
    parts = urlsplit(url)
    policy = HOSTS.get((parts.hostname or "").lower())
    if parts.scheme not in ("https", "http") or (parts.scheme == "http" and (policy is None or policy.scheme != "http")):
        raise HostNotAllowed("only https requests are allowed")
    port_ok = (None, 80) if parts.scheme == "http" else (None, 443)
    if policy is None or parts.username or parts.password or parts.port not in port_ok:
        raise HostNotAllowed(f"host {parts.hostname or '?'} is not on the allowlist")
    return policy


def user_agent(policy: HostPolicy) -> str:
    if policy.ua == "sec":
        return f"woden-tools/{__version__} ({config.sec_contact()})"
    return BROWSER_UA


def backoff_delay(attempt: int) -> float:
    return min(config.BACKOFF_CAP, config.BACKOFF_BASE * 2 ** (attempt - 1)) * clock.jitter()


def make_session() -> requests.Session:
    return requests.Session()  # cookies live in memory only


class Client:
    def __init__(self, deadline: Deadline, cache: Cache, session: requests.Session | None = None):
        self.deadline = deadline
        self.cache = cache
        self.session = session or make_session()
        self.requests_made = 0  # sockets opened for a request, retries included
        self._crumb: str | None = None

    def close(self) -> None:
        self.session.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # ---- pacing --------------------------------------------------------

    def may_call(self, host: str) -> bool:
        """True when a request to `host` is allowed right now. Does not wait, takes no slot."""
        policy = HOSTS.get(host.lower())
        if policy is None:
            raise HostNotAllowed(f"host {host} is not on the allowlist")
        return self.cache.peek_wait(host.lower(), policy.min_gap, clock.now().timestamp()) <= 0

    def wait_needed(self, host: str) -> float:
        """Seconds until the next request to `host` is allowed (0 = now)."""
        policy = HOSTS.get(host.lower())
        if policy is None:
            raise HostNotAllowed(f"host {host} is not on the allowlist")
        return self.cache.peek_wait(host.lower(), policy.min_gap, clock.now().timestamp())

    def _pace(self, host: str, policy: HostPolicy) -> None:
        wait = self.cache.reserve_slot(
            host, policy.min_gap, clock.now().timestamp(), self.deadline.remaining()
        )
        if wait is None:
            raise RateLimited(f"the minimum gap for {host} does not fit in the time left")
        if wait > 0:
            self.deadline.sleep(wait)

    # ---- the one request method ----------------------------------------

    def request(
        self,
        method: str,
        url: str,
        params: dict | None = None,
        *,
        accept: str | None = None,
        expect: str = "json",
    ):
        """Send one GET. `expect` is "json" (return parsed JSON) or "text" (return the body)."""
        policy = check_allowed(method, url)
        retries = {"rate": 0, "server": 0, "network": 0}
        limits = {
            "rate": policy.retries_rate,
            "server": policy.retries_server,
            "network": policy.retries_network,
        }
        hops = 0

        def retry(kind: str, final: Exception, minimum: float = 0.0) -> None:
            if retries[kind] >= limits[kind]:
                raise final
            retries[kind] += 1
            delay = max(backoff_delay(retries[kind]), minimum)
            if delay >= self.deadline.remaining():
                raise final  # the wait would pass the deadline
            clock.sleep(delay)

        while True:
            policy = check_allowed(method, url)
            host = host_of(url)
            self.deadline.check()
            self._pace(host, policy)
            headers = {"User-Agent": user_agent(policy), "Accept": accept or policy.accept}
            left = max(self.deadline.remaining(), 0.1)
            self.requests_made += 1
            try:
                resp = self.session.get(
                    url,
                    params=params,
                    headers=headers,
                    timeout=(min(config.CONNECT_TIMEOUT, left), min(config.READ_TIMEOUT, left)),
                    allow_redirects=False,
                )
            except requests.RequestException:
                retry("network", NetworkError(f"network error or timeout talking to {host}"))
                continue

            status = resp.status_code
            if status in _REDIRECTS:
                target = resp.headers.get("Location")
                hops += 1
                if not target or hops > config.MAX_REDIRECTS:
                    raise SourceError(f"too many or empty redirects from {host}")
                url = urljoin(resp.url or url, target)
                params = None
                check_allowed(method, url)  # a redirect off the list raises here
                continue
            if status == 429:
                retry("rate", RateLimited(f"{host} rate limit (HTTP 429)"), _retry_after(resp))
                continue
            if status >= 500:
                retry("server", Unavailable(f"{host} not available (HTTP {status})"))
                continue
            if status == 404:
                raise NotFound(f"HTTP 404 from {host}")
            if status != 200:
                raise SourceError(f"HTTP {status} from {host}")
            try:
                return self._parse_ok(resp, host, expect)
            except RateLimited as limited:
                retry("rate", limited)

    @staticmethod
    def _parse_ok(resp: requests.Response, host: str, expect: str):
        body = resp.text
        if expect == "text":
            return body
        try:
            return json.loads(body)
        except ValueError:
            pass
        if _RATE_BODY.search(body[:400]):
            raise RateLimited(f"{host} rate limit (reply body)")
        raise SourceError(f"HTTP 200 reply from {host} is not JSON")

    def get(self, url: str, params: dict | None = None, **kwargs):
        return self.request("GET", url, params, **kwargs)

    # ---- Yahoo cookie + crumb (v7 quote, v10 quoteSummary, v7 options) ------------------

    def yahoo_crumb(self, refresh: bool = False) -> str:
        """The Yahoo crumb for this session. Two requests once per run: the cookie page, then the crumb.

        The cookie lives in this session only (memory). The crumb is never logged or printed.
        """
        if self._crumb and not refresh:
            return self._crumb
        if refresh:
            self.session.cookies.clear()
        try:
            self.get(YAHOO_COOKIE_URL, expect="text")
        except NotFound:
            pass  # fc.yahoo.com answers 404 on purpose; its Set-Cookie header is what we need
        crumb = self.get(YAHOO_CRUMB_URL, expect="text").strip()
        if not crumb or len(crumb) > 40 or re.search(r"[\s<>{}]", crumb):
            raise SourceError("Yahoo crumb reply has a different shape")
        self._crumb = crumb
        return crumb

    def get_crumbed(self, url: str, params: dict | None = None, **kwargs):
        """GET with the Yahoo crumb. One refresh and one retry when Yahoo answers 401 or 403."""
        for attempt in (0, 1):
            crumb = self.yahoo_crumb(refresh=attempt == 1)
            try:
                return self.get(url, {**(params or {}), "crumb": crumb}, **kwargs)
            except SourceError as error:
                if attempt == 1 or isinstance(error, NotFound) or not re.search(r"HTTP 40[13]", error.reason):
                    raise


def _retry_after(resp: requests.Response) -> float:
    value = resp.headers.get("Retry-After", "")
    try:
        return max(0.0, min(float(value), config.BACKOFF_CAP))
    except ValueError:
        return 0.0
