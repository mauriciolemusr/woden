"""Daily and weekly chart images from the same analysis the levels file uses.

`charting` (matplotlib) is imported inside `draw_pair`, so importing this module stays cheap.
The support and resistance lines on the picture are the values written to the levels file.
"""

from pathlib import Path

from .. import indicators as ind
from .weekly import weekly_bars

DAILY_SESSIONS = 120
WEEKLY_BARS = 104
DAILY_SMAS = (20, 50, 200)
WEEKLY_SMAS = (10, 20, 40)


def _cut(series: list, shown: int) -> list:
    return series[len(series) - shown :]


def _input(charting, symbol, bars, timeframe, smas, analysis, source, generated, shown, avg_n, partial):
    closes = [b["close"] for b in bars]
    volumes = [b["volume"] for b in bars]
    shown = min(shown, len(bars))
    cut = len(bars) - shown
    window = bars[cut:]
    window_smas = {}
    for k in smas:
        part = ind.sma(closes, k)[cut:]
        if not all(v is None for v in part):
            window_smas[k] = part
    volume_avg = ind.sma([float("nan") if v is None else v for v in volumes], avg_n)[cut:]
    ymin, ymax = charting.price_limits([b["low"] for b in window], [b["high"] for b in window])
    index = {b["date"]: i for i, b in enumerate(window)}
    gaps = []
    for gap in analysis["gaps"]:
        if gap["hi"] < ymin or gap["lo"] > ymax:
            continue
        at = index.get(gap["date"])
        if at is None:  # a weekly picture: put the gap at the week that holds the gap day
            at = next((i for i, b in enumerate(window) if b["date"] >= gap["date"]), None)
        if at is not None:
            gaps.append((gap["lo"], gap["hi"], at))
    return charting.ChartInput(
        symbol=symbol,
        dates=[b["date"] for b in window],
        opens=[b["open"] for b in window],
        highs=[b["high"] for b in window],
        lows=[b["low"] for b in window],
        closes=[b["close"] for b in window],
        volumes=[b["volume"] for b in window],
        smas=window_smas,
        volume_avg=volume_avg,
        support=[p for p in analysis["support"] if ymin <= p <= ymax],
        resistance=[p for p in analysis["resistance"] if ymin <= p <= ymax],
        source=source,
        partial=partial,
        generated=generated,
        timeframe=timeframe,
        gaps=gaps,
        volume_avg_label=f"avg{avg_n}",
    )


def draw_pair(symbol: str, rows: list[dict], analysis: dict, folder: Path, source: str, generated: str) -> list[dict]:
    """Draw the daily and the weekly PNG into `folder`. Return [{"timeframe", "path", "bytes"}]."""
    from .. import charting

    weeks = weekly_bars(rows)
    stamp = analysis["asOf"].replace("-", "")
    folder.mkdir(parents=True, exist_ok=True)
    plans = [
        ("daily", rows, DAILY_SMAS, DAILY_SESSIONS, 20, False),
        ("weekly", weeks, WEEKLY_SMAS, WEEKLY_BARS, 10, not weeks[-1]["complete"]),
    ]
    out = []
    for timeframe, bars, smas, shown, avg_n, partial in plans:
        data = _input(charting, symbol, bars, timeframe, smas, analysis, source, generated, shown, avg_n, partial)
        target = folder / f"{symbol}-{timeframe}-{stamp}.png"
        charting.draw(data, str(target.with_name(target.name + ".tmp")), str(target))
        out.append({"timeframe": timeframe, "path": str(target), "bytes": target.stat().st_size})
    return out
