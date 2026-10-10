"""Signed GET client: allowlist, error classes, backoff, pacing.

One `_request` function sends every call. It accepts GET only and only paths on
the fixed allowlist. It never logs, and no exception text holds a response
body, a URL or a header: reasons are built from fixed words plus the E*TRADE
error code and message field.
"""

import json
import re
from dataclasses import dataclass, replace
from urllib.parse import parse_qs, quote, urlencode

import requests

from . import clock, config, secrets, signing, tokens
from .deadline import Deadline
from .errors import (
    ApiError,
    LoginNeeded,
    NetworkError,
    RateLimited,
    Unauthorized,
    Unavailable,
)

# Read-only allowlist. Anything else raises before a socket opens.
ALLOWED_PATHS = [
    re.compile(p)
    for p in (
        r"/oauth/(request_token|access_token|renew_access_token)",
        r"/v1/accounts/list",
        r"/v1/accounts/[A-Za-z0-9_-]+/(balance|portfolio|transactions)",
        r"/v1/market/quote/[A-Za-z0-9.:,_^-]+",
        r"/v1/market/(optionchains|optionexpiredate)",
    )
]

_last_request: dict[str, float] = {}


def reset_pacing() -> None:
    _last_request.clear()


def check_allowed(method: str, path: str) -> None:
    if method != "GET":
        raise ApiError("only GET requests are allowed")
    if not any(p.fullmatch(path) for p in ALLOWED_PATHS):
        raise ApiError("request path is not on the allowlist")


def pace(path: str, deadline: Deadline) -> None:
    """At most 2 requests/s to accounts, 4 requests/s to market."""
    if path.startswith("/v1/accounts/"):
        bucket, gap = "accounts", config.PACE_ACCOUNTS
    elif path.startswith("/v1/market/"):
        bucket, gap = "market", config.PACE_MARKET
    else:
        return
    last = _last_request.get(bucket)
    if last is not None:
        wait = last + gap - clock.monotonic()
        if wait > 0:
            deadline.sleep(wait)
    _last_request[bucket] = clock.monotonic()  # debit after the wait


def backoff_delay(attempt: int) -> float:
    return min(config.BACKOFF_CAP, config.BACKOFF_BASE * 2 ** (attempt - 1)) * clock.jitter()


def as_list(value) -> list:
    """E*TRADE turns a one-element array into a bare object. Undo that."""
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]


@dataclass
class Reply:
    status: int
    text: str
    data: object | None  # parsed JSON; None for 204 or a text reply


def make_session() -> requests.Session:
    return requests.Session()


_TAGS = re.compile(r"<[^>]+>")


def _plain(body: str) -> str:
    return _TAGS.sub(" ", body)


def _api_error_fields(body: str) -> tuple[int | None, str]:
    """E*TRADE error code and message, from JSON or XML. No other body text."""
    try:
        data = json.loads(body)
        err = data.get("Error") if isinstance(data, dict) else None
        if isinstance(err, dict):
            code = err.get("code")
            return (int(code) if str(code).isdigit() else None), str(err.get("message", ""))[:160]
    except ValueError:
        pass
    code = re.search(r"<code>\s*(\d+)\s*</code>", body)
    message = re.search(r"<message>(.*?)</message>", body, re.S)
    return (
        int(code.group(1)) if code else None,
        (message.group(1).strip()[:160] if message else ""),
    )


class Client:
    def __init__(self, deadline: Deadline | None = None, session: requests.Session | None = None):
        self.deadline = deadline or Deadline()
        self.session = session or make_session()
        self._consumer: tuple[str, str] | None = None

    def close(self) -> None:
        self.session.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def consumer(self) -> tuple[str, str]:
        if self._consumer is None:
            self._consumer = secrets.consumer()
        return self._consumer

    # ---- the one request function -------------------------------------

    def _request(
        self,
        method: str,
        path: str,
        params: dict | None = None,
        *,
        token: str | None = None,
        token_secret: str | None = None,
        callback: str | None = None,
        verifier: str | None = None,
        expect: str = "json",
    ) -> Reply:
        check_allowed(method, path)
        url = config.BASE_URL + quote(path, safe="/:,._-^")
        if params:
            url += "?" + urlencode(params, quote_via=quote)
        key, secret = self.consumer()
        retries = {"busy": 0, "maintenance": 0, "rate": 0, "network": 0}

        def retry(kind: str, limit: int, final: Exception) -> None:
            if retries[kind] >= limit:
                raise final
            retries[kind] += 1
            self.deadline.sleep(backoff_delay(retries[kind]))

        while True:
            self.deadline.check()
            pace(path, self.deadline)
            headers = signing.sign_headers(
                url,
                consumer_key=key,
                consumer_secret=secret,
                token=token,
                token_secret=token_secret,
                callback=callback,
                verifier=verifier,
            )
            left = max(self.deadline.remaining(), 0.1)
            try:
                resp = self.session.get(
                    url,
                    headers=headers,
                    timeout=(min(config.CONNECT_TIMEOUT, left), min(config.READ_TIMEOUT, left)),
                    allow_redirects=False,
                )
            except requests.RequestException:
                retry("network", config.RETRIES_NETWORK, NetworkError("network error or timeout"))
                continue

            status = resp.status_code
            ctype = resp.headers.get("Content-Type", "").lower()
            body = resp.text if status != 204 else ""

            if status == 204:
                return Reply(204, "", None)
            if status == 200:
                return self._parse_ok(body, ctype, expect)
            if status == 401:
                raise Unauthorized("HTTP 401 from E*TRADE")
            if status == 500:
                code, _ = _api_error_fields(body)
                if code == 100:
                    retry(
                        "busy",
                        config.RETRIES_BUSY,
                        Unavailable("E*TRADE not available (error 100, try later)"),
                    )
                    continue
                if code == 670:
                    retry(
                        "maintenance",
                        config.RETRIES_MAINTENANCE,
                        Unavailable("E*TRADE is in maintenance (maintenance, error 670)"),
                    )
                    continue
                raise ApiError(f"HTTP 500 from E*TRADE (error {code})" if code else "HTTP 500 from E*TRADE")
            if status == 400:
                plain = _plain(body)
                if re.search(r"exceeded the rate limit", plain, re.I):
                    retry(
                        "rate",
                        config.RETRIES_RATE_LIMIT,
                        RateLimited("E*TRADE rate limit exceeded"),
                    )
                    continue
                problem = re.search(r"oauth_problem=([A-Za-z_]+)", plain)
                if problem:
                    code_name = problem.group(1).lower()
                    if code_name in ("token_expired", "token_rejected"):
                        raise LoginNeeded(f"E*TRADE rejected the token ({code_name}); login needed")
                    raise ApiError(f"E*TRADE oauth problem: {code_name}")
                code, message = _api_error_fields(body)
                detail = f" (error {code}: {secrets.scrub(message)})" if code else ""
                raise ApiError(f"HTTP 400 from E*TRADE{detail}")
            raise ApiError(f"HTTP {status} from E*TRADE")

    @staticmethod
    def _parse_ok(body: str, ctype: str, expect: str) -> Reply:
        if expect == "json":
            if "json" not in ctype:
                raise ApiError("HTTP 200 reply is not JSON")
            try:
                return Reply(200, "", json.loads(body))
            except ValueError:
                raise ApiError("HTTP 200 reply is not valid JSON") from None
        return Reply(200, body, None)

    # ---- authenticated data calls --------------------------------------

    def _signed(self, path: str, params: dict | None, token: tokens.StoredToken) -> Reply:
        return self._request(
            "GET",
            path,
            params,
            token=token.oauth_token,
            token_secret=token.oauth_token_secret,
        )

    def get_data(self, path: str, params: dict | None = None):
        """GET a data path. On 401 renew once and retry once. 204 returns None."""
        token = tokens.require_live()
        try:
            reply = self._signed(path, params, token)
        except Unauthorized:
            token = self.renew()
            try:
                reply = self._signed(path, params, token)
            except Unauthorized:
                raise LoginNeeded("E*TRADE rejected the token after a renew; login needed") from None
        return reply.data

    def renew(self) -> tokens.StoredToken:
        """Reset the idle timer. Write the store only after E*TRADE confirms."""
        token = tokens.require_live()
        try:
            reply = self._request(
                "GET",
                "/oauth/renew_access_token",
                token=token.oauth_token,
                token_secret=token.oauth_token_secret,
                expect="text",
            )
        except Unauthorized:
            raise LoginNeeded("E*TRADE refused the renew; login needed") from None
        if reply.status != 200 or "renew" not in reply.text.lower():
            raise ApiError("renew reply not recognised")
        updated = replace(token, last_renew_at=tokens.now_ny())
        tokens.save(updated)
        return updated


def parse_form(reply: Reply) -> dict[str, str]:
    """Parse an OAuth form-encoded reply (or a JSON object) into a flat dict."""
    fields = {k: v[0] for k, v in parse_qs(reply.text).items()}
    if "oauth_token" not in fields:
        try:
            data = json.loads(reply.text)
            if isinstance(data, dict):
                fields = {k: str(v) for k, v in data.items()}
        except ValueError:
            pass
    return fields
