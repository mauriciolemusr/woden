"""Draw the daily chart PNG. Loaded only by the `chart` command: it imports matplotlib.

The backend is Agg (no window, no GUI). Layers are drawn in the sequence they should
appear: grid, wicks, bodies, moving averages, level lines. Nothing here computes an
indicator: `chart.py` passes the series in.
"""

import math
import os
from dataclasses import dataclass, field
from datetime import date

import matplotlib

matplotlib.use("Agg")  # before pyplot is imported

import matplotlib.pyplot as plt  # noqa: E402

from .errors import SourceError  # noqa: E402

WIDTH_IN, HEIGHT_IN, DPI = 16, 9, 100  # 1600 x 900 pixels

UP = "#26a69a"
DOWN = "#ef5350"
TEXT = "#222222"
MUTED = "#666666"
GRID = "#e6e6e6"
SMA_STYLE = {
    10: ("#00897b", "SMA 10"),
    20: ("#1976d2", "SMA 20"),
    40: ("#8e24aa", "SMA 40"),
    50: ("#f9a825", "SMA 50"),
    200: ("#8e24aa", "SMA 200"),
}
GAP = "#ffb300"
SUPPORT = "#2e7d32"
RESISTANCE = "#c62828"
VOLUME_AVG = "#444444"
BODY_WIDTH = 0.65
LABEL_GAP = 0.034  # smallest distance of two level labels, as a share of the price range


class ChartError(SourceError):
    """The drawing or the file write failed. The reason names the exception class only."""

    name = "chart_failed"


@dataclass
class ChartInput:
    symbol: str
    dates: list[str]  # the window, oldest first
    opens: list[float]
    highs: list[float]
    lows: list[float]
    closes: list[float]
    volumes: list[float | None]
    smas: dict[int, list[float | None]]  # period -> series cut to the window
    volume_avg: list[float | None]
    support: list[float]
    resistance: list[float]
    source: str
    partial: bool
    generated: str  # ISO time, New York
    warnings: list[str] = field(default_factory=list)
    timeframe: str = "daily"  # "daily" or "weekly": the title and the unit of the bars
    gaps: list[tuple[float, float, int]] = field(default_factory=list)  # (lo, hi, index of the gap bar) open gaps
    volume_avg_label: str = "avg20"


def _nan(values):
    return [math.nan if v is None else v for v in values]


def _month_ticks(dates: list[str]) -> tuple[list[int], list[str]]:
    """Tick positions and labels: the first session of each month, or every 5 sessions in a short window."""
    if len(dates) <= 45:
        pos = list(range(0, len(dates), 5))
        return pos, [date.fromisoformat(dates[i]).strftime("%b %d") for i in pos]
    pos, labels = [], []
    for i in range(1, len(dates)):
        if dates[i][:7] != dates[i - 1][:7]:
            pos.append(i)
            day = date.fromisoformat(dates[i])
            labels.append(day.strftime("%b %Y") if day.month == 1 else day.strftime("%b"))
    if not pos or pos[0] > 12:  # name the start of the window too
        pos.insert(0, 0)
        labels.insert(0, date.fromisoformat(dates[0]).strftime("%b %Y"))
    return pos, labels


def _spread(prices: list[float], gap: float) -> dict[float, float]:
    """Label heights: the price, moved apart where two labels would touch."""
    placed: dict[float, float] = {}
    last = None
    for price in sorted(prices):
        y = price if last is None else max(price, last + gap)
        placed[price] = y
        last = y
    return placed


def price_limits(lows: list[float], highs: list[float]) -> tuple[float, float]:
    """The price axis range of the top panel: the window range plus a margin."""
    low, high = min(lows), max(highs)
    pad = (high - low) * 0.06 or max(abs(high) * 0.02, 0.01)
    return low - pad, high + pad


def _title(data: ChartInput) -> str:
    text = f"{data.symbol}  {data.timeframe}  {data.dates[0]} to {data.dates[-1]}  close {data.closes[-1]:.2f}"
    if data.partial:
        text += "  (week to date)" if data.timeframe == "weekly" else "  (session open)"
    return text


def draw(data: ChartInput, tmp_path: str, final_path: str) -> None:
    """Draw the chart to `tmp_path`, then rename it to `final_path`. Raise ChartError on failure."""
    fig = None
    try:
        fig = _build(data)
        fig.savefig(tmp_path, format="png", dpi=DPI, facecolor="white")
        os.replace(tmp_path, final_path)
    except Exception as error:
        raise ChartError(f"chart drawing failed ({type(error).__name__})") from None
    finally:
        if fig is not None:
            plt.close(fig)
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


def _build(data: ChartInput):
    n = len(data.dates)
    x = list(range(n))
    fig = plt.figure(figsize=(WIDTH_IN, HEIGHT_IN), dpi=DPI, facecolor="white")
    grid = fig.add_gridspec(2, 1, height_ratios=[4, 1], hspace=0.05)
    left, right, top, bottom = 0.055, 0.925, 0.925, 0.075
    fig.subplots_adjust(left=left, right=right, top=top, bottom=bottom)
    ax = fig.add_subplot(grid[0])
    axv = fig.add_subplot(grid[1], sharex=ax)

    ymin, ymax = price_limits(data.lows, data.highs)
    ax.set_ylim(ymin, ymax)
    ax.set_xlim(-1, n)

    # layer 1: grid
    for axis in (ax, axv):
        axis.set_facecolor("white")
        axis.grid(True, color=GRID, linewidth=0.8)
        axis.set_axisbelow(True)
        for side in ("top", "right"):
            axis.spines[side].set_visible(False)
        for side in ("left", "bottom"):
            axis.spines[side].set_color("#bbbbbb")
        axis.tick_params(colors=MUTED, labelsize=10)

    # layer 1b: open gaps, a band from the gap bar to the right edge
    for i, (lo, hi, start) in enumerate(data.gaps):
        ax.fill_between(
            [max(start, 0) - 0.5, n], lo, hi, color=GAP, alpha=0.22, linewidth=0, label="open gap" if i == 0 else None
        )

    # layer 2: candle wicks, then candle bodies
    colors = [UP if c >= o else DOWN for o, c in zip(data.opens, data.closes)]
    ax.vlines(x, data.lows, data.highs, colors=colors, linewidth=1.1)
    tiny = (ymax - ymin) / 1500.0  # a flat candle still shows as a line
    bodies = [max(abs(c - o), tiny) for o, c in zip(data.opens, data.closes)]
    base = [min(o, c) for o, c in zip(data.opens, data.closes)]
    ax.bar(x, bodies, bottom=base, width=BODY_WIDTH, color=colors, linewidth=0)

    # layer 3: moving averages
    for period in sorted(data.smas):
        series = data.smas[period]
        color, label = SMA_STYLE[period]
        ax.plot(x, _nan(series), color=color, linewidth=1.5, label=label)

    # layer 4: support and resistance lines, with the price at the right edge
    levels = [(p, SUPPORT, "S") for p in data.support] + [(p, RESISTANCE, "R") for p in data.resistance]
    label_y = _spread([p for p, _, _ in levels], (ymax - ymin) * LABEL_GAP)
    edge = ax.get_yaxis_transform()  # x in axes fraction, y in price
    for price, color, tag in levels:
        ax.axhline(price, color=color, linestyle=(0, (6, 4)), linewidth=1.1, alpha=0.85)
        ax.text(
            1.006,
            label_y[price],
            f"{tag} {price:.2f}",
            transform=edge,
            color=color,
            fontsize=10,
            fontweight="bold",
            va="center",
            ha="left",
            clip_on=False,
        )

    if data.smas:
        ax.legend(
            loc="lower right",
            bbox_to_anchor=(1.0, 1.0),
            ncol=len(data.smas) + (1 if data.gaps else 0),
            frameon=False,
            fontsize=11,
        )
    ax.set_title(_title(data), loc="left", fontsize=15, fontweight="bold", color=TEXT, pad=12)
    ax.tick_params(labelbottom=False)
    ax.yaxis.set_major_formatter(lambda v, _pos: f"{v:,.2f}")

    # bottom panel: volume in the candle colours, with the 20-day average
    axv.bar(x, _nan(data.volumes), width=BODY_WIDTH, color=colors, linewidth=0, alpha=0.85)
    axv.plot(x, _nan(data.volume_avg), color=VOLUME_AVG, linewidth=1.3)
    axv.set_ylabel("Volume", color=MUTED, fontsize=10)
    last_avg = next((v for v in reversed(data.volume_avg) if v is not None), None)
    if last_avg is not None:
        axv.text(
            1.006,
            last_avg,
            f"{data.volume_avg_label} {_short_number(last_avg)}",
            transform=axv.get_yaxis_transform(),
            color=VOLUME_AVG,
            fontsize=10,
            va="center",
            ha="left",
            clip_on=False,
        )
    axv.yaxis.set_major_formatter(lambda v, _pos: _short_number(v))
    axv.set_ylim(bottom=0)
    pos, labels = _month_ticks(data.dates)
    axv.set_xticks(pos, labels)

    fig.text(
        0.01,
        0.012,
        f"source: {data.source}, generated {data.generated}",
        color=MUTED,
        fontsize=9,
        ha="left",
        va="bottom",
    )
    return fig


def _short_number(value: float) -> str:
    for size, suffix in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if abs(value) >= size:
            return f"{value / size:.3g}{suffix}"
    return f"{value:.3g}"
