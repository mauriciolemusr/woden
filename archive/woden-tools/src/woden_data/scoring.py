"""Scanner score, version v1. One pure function, no I/O.

Five components. An input that is missing gives 0 points and the status `not_available`;
the component then does not count in `maxAvailable`. So a missing input never looks like a "no".

| name     | points | rule                                         |
|----------|--------|----------------------------------------------|
| breakout | 2      | the breakout flag is true                    |
| rsi      | 1      | 55 <= RSI 14 <= 75                           |
| volume   | 1      | volume ratio > 1.3                           |
| mentions | 1      | ApeWisdom mentions today > 30 day baseline   |
| news     | 1      | news count in the last 3 days >= 2           |

StockTwits bullish and bearish counts are shown in the output. They are not scored in v1.
"""

VERSION = "v1"

RSI_LOW = 55
RSI_HIGH = 75
VOLUME_RATIO_ABOVE = 1.3
NEWS_MIN = 2

COMPONENTS = (
    ("breakout", 2, "breakout flag is true"),
    ("rsi", 1, f"{RSI_LOW} <= RSI 14 <= {RSI_HIGH}"),
    ("volume", 1, f"volume ratio > {VOLUME_RATIO_ABOVE}"),
    ("mentions", 1, "ApeWisdom mentions today > baseline of the 30 days before today"),
    ("news", 1, f"news count in the last 3 days >= {NEWS_MIN}"),
)


def _breakout(inputs: dict):
    flag = inputs.get("breakout")
    return None if flag is None else (bool(flag), bool(flag))


def _rsi(inputs: dict):
    value = inputs.get("rsi14")
    return None if value is None else (value, RSI_LOW <= value <= RSI_HIGH)


def _volume(inputs: dict):
    value = inputs.get("volumeRatio")
    return None if value is None else (value, value > VOLUME_RATIO_ABOVE)


def _mentions(inputs: dict):
    today, baseline = inputs.get("mentions"), inputs.get("mentionsBaseline")
    return None if today is None or baseline is None else (today, today > baseline)


def _news(inputs: dict):
    value = inputs.get("news3d")
    return None if value is None else (value, value >= NEWS_MIN)


_TESTS = {"breakout": _breakout, "rsi": _rsi, "volume": _volume, "mentions": _mentions, "news": _news}


def score(inputs: dict) -> dict:
    """Score one symbol.

    `inputs` keys: breakout (bool or None), rsi14, volumeRatio, mentions, mentionsBaseline, news3d
    (numbers or None). A key that is absent counts as None.
    Return {total, maxAvailable, scoredComponents, components: [{name, points, max, value, rule, status}]}.
    """
    components = []
    for name, weight, rule in COMPONENTS:
        outcome = _TESTS[name](inputs)
        if outcome is None:
            components.append(
                {"name": name, "points": 0, "max": weight, "value": None, "rule": rule, "status": "not_available"}
            )
            continue
        value, passed = outcome
        components.append(
            {"name": name, "points": weight if passed else 0, "max": weight, "value": value, "rule": rule, "status": "scored"}
        )
    scored = [c for c in components if c["status"] == "scored"]
    return {
        "total": sum(c["points"] for c in components),
        "maxAvailable": sum(c["max"] for c in scored),
        "scoredComponents": len(scored),
        "components": components,
    }


def rank_key(row: dict):
    """Sort key for a ranked list: smaller sorts first.

    1. total, high first
    2. total / maxAvailable, high first (0 when maxAvailable is 0)
    3. volume ratio, high first (a missing ratio sorts last)
    4. symbol, A to Z
    """
    total, available = row["total"], row["maxAvailable"]
    share = total / available if available else 0.0
    ratio = row.get("volumeRatio")
    return (-total, -share, ratio is None, -(ratio or 0.0), row["symbol"])
