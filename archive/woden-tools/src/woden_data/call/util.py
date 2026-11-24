"""Small shared helpers. No network."""

import math


def num(value):
    """A float, or None for a missing, empty, boolean or non-finite value."""
    if value is None or isinstance(value, bool):
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def r2(value):
    return None if value is None else round(value, 2)


def usd(value) -> str:
    """$1,234.50 for a number; the word MISSING for None. Never '-$0.00'."""
    if value is None:
        return "MISSING"
    value = round(value, 2)
    if value == 0:
        value = 0.0
    sign = "-" if value < 0 else ""
    return f"{sign}${abs(value):,.2f}"


def pct(value, digits: int = 1) -> str:
    if value is None:
        return "MISSING"
    value = round(value, digits)
    if value == 0:
        value = 0.0
    return f"{value:.{digits}f}%"


def stamp(value, source: str, as_of) -> dict:
    """A number with its source and time (contracts: every number carries asOf + source; missing = MISSING)."""
    return {"value": value if value is not None else "MISSING", "source": source, "asOf": as_of}
