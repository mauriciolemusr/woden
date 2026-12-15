"""Time, sleep and jitter in one place so tests can replace them."""

import random
import time
from datetime import datetime, timezone


def now() -> datetime:
    return datetime.now(timezone.utc)


def monotonic() -> float:
    return time.monotonic()


def sleep(seconds: float) -> None:
    if seconds > 0:
        time.sleep(seconds)


def jitter() -> float:
    return random.uniform(0.5, 1.5)


def uniform(low: float, high: float) -> float:
    """A random number between `low` and `high`. Typing delays use it."""
    return random.uniform(low, high)
