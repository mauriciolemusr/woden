"""One percent printer for the v2 messages. A move that rounds to zero prints "0.0%", never "-0.0%".

format_check rule negative_zero fails a message that holds "-0.0%". A value like -0.04 printed with `:+.1f` gives
"-0.0%". Every printer that feeds a message calls these helpers instead of formatting the number by hand.
"""
from __future__ import annotations


def pct_text(value, places: int = 1, signed: bool = True, missing: str = "MISSING") -> str:
    """"+0.3%", "-0.3%", "0.0%". None or a non-number gives `missing`. A zero after rounding has no sign."""
    if value is None or isinstance(value, bool):
        return missing
    try:
        number = round(float(value), places)
    except (TypeError, ValueError):
        return missing
    if number != number:  # NaN
        return missing
    if number == 0:
        number = 0.0  # drops the sign of -0.0
        return f"{number:.{places}f}%"
    return f"{number:+.{places}f}%" if signed else f"{number:.{places}f}%"
