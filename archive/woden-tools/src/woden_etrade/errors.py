"""Error classes. Each class has one exit code and a short, safe reason."""

from . import config


class ETradeError(Exception):
    """Base error. `reason` is safe to send to Telegram: it holds no secret."""

    name = "api_error"
    exit_code = config.EXIT_API_ERROR

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason
        self.extra: dict = {}  # more keys for the stderr JSON line (safe values only)


class UsageError(ETradeError):
    name = "usage"
    exit_code = config.EXIT_USAGE


class LoginNeeded(ETradeError):
    name = "login_needed"
    exit_code = config.EXIT_LOGIN_NEEDED


class LoginFailed(ETradeError):
    """The browser login failed. `reason` is short and safe for a Telegram message."""

    name = "login_failed"
    exit_code = config.EXIT_LOGIN_FAILURE


class RateLimited(ETradeError):
    name = "rate_limited"
    exit_code = config.EXIT_RATE_LIMITED


class Unavailable(ETradeError):
    name = "etrade_unavailable"
    exit_code = config.EXIT_UNAVAILABLE


class ApiError(ETradeError):
    name = "api_error"
    exit_code = config.EXIT_API_ERROR
    api_code: int | None = None  # E*TRADE error code, when the reply had one
    api_message = ""  # E*TRADE error message (scrubbed), when the reply had one
    ambiguous = False  # True when the server may have acted on the request (5xx, bad 200 body)


class NetworkError(ETradeError):
    name = "network"
    exit_code = config.EXIT_NETWORK


class DeadlineExceeded(ETradeError):
    name = "timeout"
    exit_code = config.EXIT_NETWORK


class ConfigError(ETradeError):
    name = "config"
    exit_code = config.EXIT_CONFIG


class PartialData(ETradeError):
    name = "partial_data"
    exit_code = config.EXIT_PARTIAL


class Unauthorized(ETradeError):
    """HTTP 401 inside the HTTP layer. The caller renews once, then retries."""

    name = "unauthorized"
    exit_code = config.EXIT_LOGIN_NEEDED
