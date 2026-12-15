"""Error classes. Each class has one exit code and a short, safe reason."""

from . import config


class DataError(Exception):
    """Base error. `reason` is short and holds no URL, no body and no secret."""

    name = "source_error"
    exit_code = config.EXIT_SOURCE_ERROR

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason
        self.extra: dict = {}  # more keys for the stderr JSON line (safe values only)


class UsageError(DataError):
    name = "usage"
    exit_code = config.EXIT_USAGE


class RateLimited(DataError):
    name = "rate_limited"
    exit_code = config.EXIT_RATE_LIMITED


class Unavailable(DataError):
    name = "source_unavailable"
    exit_code = config.EXIT_UNAVAILABLE


class SourceError(DataError):
    """A source answered, but not as expected (wrong type, missing field, HTTP 4xx)."""

    name = "source_error"
    exit_code = config.EXIT_SOURCE_ERROR


class NotFound(SourceError):
    """HTTP 404. The caller decides what it means (for example an unknown symbol)."""

    name = "not_found"


class HostNotAllowed(SourceError):
    name = "host_not_allowed"


class NetworkError(DataError):
    name = "network"
    exit_code = config.EXIT_NETWORK


class DeadlineExceeded(DataError):
    name = "timeout"
    exit_code = config.EXIT_NETWORK


class ConfigError(DataError):
    name = "config"
    exit_code = config.EXIT_CONFIG


class PartialData(DataError):
    name = "partial_data"
    exit_code = config.EXIT_PARTIAL
