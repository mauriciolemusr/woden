"""`chart SYM [--days 120] [--out PATH]`: a PNG with candles, volume, SMA 20/50/200 and levels.

matplotlib is imported inside `run` only, so the other commands (and `--help`) stay fast.
"""

import argparse
import importlib
import os
import sys
from pathlib import Path

from .. import bardata, config, output
from .. import indicators as ind
from ..core import Context, Result
from ..errors import ConfigError, UsageError

NAME = "chart"
HELP = "PNG chart: candles, volume, SMA 20/50/200, support and resistance."

MIN_BARS = 20
MIN_DAYS, DEFAULT_DAYS, MAX_DAYS = 20, 120, 500
SMA_PERIODS = (20, 50, 200)
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _days(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError("use a whole number") from None
    if not MIN_DAYS <= value <= MAX_DAYS:
        raise argparse.ArgumentTypeError(f"use a number from {MIN_DAYS} to {MAX_DAYS}")
    return value


def add_arguments(parser) -> None:
    parser.add_argument("symbol", metavar="SYM")
    parser.add_argument(
        "--days", type=_days, default=DEFAULT_DAYS, help=f"sessions to draw, {MIN_DAYS} to {MAX_DAYS} (default %(default)s)"
    )
    parser.add_argument("--out", metavar="PATH", help="output file, must end with .png (default var/charts/SYM-<time>.png)")


def drop_foreign_pythonpath() -> list[str]:
    """Remove PYTHONPATH `site-packages` folders of another Python from `sys.path` before matplotlib loads.

    A PYTHONPATH that points at the site-packages of another Python (for example 3.14) puts its Pillow or numpy in
    front of this venv's copy. The compiled files do not fit this Python and the import fails. A folder inside this
    interpreter's own prefix, and any folder without `site-packages` in its name (the repo `src`), stays. Return what was removed.
    """
    own = [os.path.normcase(os.path.abspath(p)) for p in {sys.prefix, sys.base_prefix, sys.exec_prefix}]
    from_env = {os.path.normcase(os.path.abspath(p)) for p in os.environ.get("PYTHONPATH", "").split(os.pathsep) if p}
    removed = []
    for entry in list(sys.path):
        if not entry:
            continue
        norm = os.path.normcase(os.path.abspath(entry))
        if norm in from_env and "site-packages" in norm and not any(norm.startswith(prefix) for prefix in own):
            sys.path.remove(entry)
            removed.append(entry)
    if removed:
        importlib.invalidate_caches()
    return removed


def _target(args, symbol: str, ctx: Context) -> Path:
    if args.out:
        if not args.out.lower().endswith(".png"):
            raise UsageError("--out must be a file path that ends with .png")
        return Path(os.path.abspath(os.path.expanduser(args.out)))
    stamp = ctx.now().astimezone(output.NY).strftime("%Y%m%d-%H%M%S")
    return config.ROOT / "var" / "charts" / f"{symbol}-{stamp}.png"


def _png_size(path: Path) -> tuple[int, int]:
    """Width and height from the IHDR chunk."""
    with open(path, "rb") as handle:
        head = handle.read(24)
    if head[:8] != PNG_SIGNATURE:
        raise UsageError("the written file is not a PNG")  # not expected: the drawing code wrote it
    return int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")


def _r4(value):
    return round(value, 4)


def run(args, ctx: Context) -> Result:
    symbol = bardata.check_symbol(args.symbol)
    target = _target(args, symbol, ctx)
    loaded = bardata.load(ctx, symbol)
    rows = loaded.rows
    if len(rows) < MIN_BARS:
        raise UsageError(f"only {len(rows)} bars for {symbol}; a chart needs at least {MIN_BARS}")
    warnings = list(loaded.warnings)

    # Indicators on the FULL series, then cut to the window: correct lines at the left edge.
    closes = [r["close"] for r in rows]
    volumes = [r["volume"] for r in rows]
    smas = {k: ind.sma(closes, k) for k in SMA_PERIODS}
    shown = min(args.days, len(rows))
    if shown < args.days:
        warnings.append(f"only {len(rows)} bars exist; the chart shows {shown} of the {args.days} days asked")
    cut = len(rows) - shown
    window = rows[cut:]
    window_smas = {}
    for k, series in smas.items():
        part = series[cut:]
        if all(v is None for v in part):
            warnings.append(f"SMA {k} is left out: it needs {k} bars, the series has {len(rows)}")
        else:
            window_smas[k] = part
    if any(v is None for v in volumes[cut:]):
        warnings.append("some bars have no volume: they are drawn without a volume bar")
    volume_avg = ind.sma([float("nan") if v is None else v for v in volumes], 20)[cut:]

    # Levels as `technicals` does: from the finished sessions only.
    done = rows[:-1] if loaded.partial else rows
    dates_done = [r["date"] for r in done]
    levels = ind.levels(dates_done, [r["high"] for r in done], [r["low"] for r in done], done[-1]["close"])

    ignored = drop_foreign_pythonpath()
    try:
        from .. import charting  # imports matplotlib
    except (ImportError, OSError) as error:
        hint = f" (ignored PYTHONPATH entries: {len(ignored)})" if ignored else ""
        raise ConfigError(
            f"chart cannot import matplotlib ({type(error).__name__}){hint}. A PYTHONPATH or PYTHONHOME of another Python is the usual cause: "
            "run with `env -u PYTHONPATH -u PYTHONHOME woden-data chart ...`"
        ) from None

    ymin, ymax = charting.price_limits([r["low"] for r in window], [r["high"] for r in window])
    inside = {side: [lv["price"] for lv in levels[side] if ymin <= lv["price"] <= ymax] for side in levels}
    hidden = sum(len(levels[side]) for side in levels) - sum(len(v) for v in inside.values())
    if hidden:
        warnings.append(f"{hidden} level line(s) lie outside the price range of the {shown} day window and are not drawn")

    chart = charting.ChartInput(
        symbol=symbol,
        dates=[r["date"] for r in window],
        opens=[r["open"] for r in window],
        highs=[r["high"] for r in window],
        lows=[r["low"] for r in window],
        closes=[r["close"] for r in window],
        volumes=[r["volume"] for r in window],
        smas=window_smas,
        volume_avg=volume_avg,
        support=inside["support"],
        resistance=inside["resistance"],
        source=loaded.source,
        partial=loaded.partial,
        generated=output.iso_ny(ctx.now()),
    )
    ctx.deadline.check()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise charting.ChartError(f"cannot create the output folder ({type(error).__name__})") from None
    tmp = target.with_name(target.name + ".tmp")
    charting.draw(chart, str(tmp), str(target))
    ctx.deadline.check()
    width, height = _png_size(target)

    data = {
        "symbol": symbol,
        "path": str(target),
        "bytes": target.stat().st_size,
        "width": width,
        "height": height,
        "days": shown,
        "firstDate": window[0]["date"],
        "lastDate": window[-1]["date"],
        "lastClose": _r4(window[-1]["close"]),
        "partialLastBar": loaded.partial,
        "levels": {
            side: [{"price": _r4(lv["price"]), "date": lv["date"], "touches": lv["touches"]} for lv in levels[side]]
            for side in ("support", "resistance")
        },
        "source": loaded.source,
        "asOf": loaded.last_date,
        "cache": loaded.cache.to_dict(),
    }
    return Result(data, warnings)
