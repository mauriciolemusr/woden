# woden-data chart

`woden-data chart SYM [--days 120] [--out PATH]` writes one PNG of the daily chart and prints one JSON envelope.

## Use

```
woden-data chart GME
woden-data chart NVDA --days 250
woden-data chart GME --days 60 --out C:/temp/gme.png
```

| Option | Meaning |
|---|---|
| `SYM` | The symbol. Same rules as the other commands. |
| `--days N` | Sessions to draw. Whole number, 20 to 500. Default 120. |
| `--out PATH` | The file to write. The name must end with `.png` (any case). The parent folder is made when it is missing. |
| `--timeout`, `--no-cache` | From the core. Default deadline 60 s. |

Default file: `<repo root>/var/charts/<SYM>-<YYYYMMDD-HHMMSS>.png` (New York time). `var/` is gitignored.
The tool writes to `<file>.png.tmp` first, then renames it. A failed run leaves no file.

## What the picture shows

Size: 1600 x 900 pixels (16 x 9 in at 100 dpi), white background.

- **Top panel.** Candlesticks (green up, red down, drawn with lines and rectangles). SMA 20, 50 and 200 lines with a legend above the panel (right side). Dashed lines for the support (green, `S`) and resistance (red, `R`) levels, each with its price at the right edge. The title: `SYM  daily  <first date> to <last date>  close <price>`.
- **Bottom panel.** Volume bars in the candle colours, a 20-day average volume line, and its last value (`avg20`) at the right edge.
- **X axis.** One slot per session, so weekends leave no gap. A label at the first session of each month (`Jan 2026` for January, `Feb` for the others). A window of 45 sessions or fewer has a label every 5 sessions (`Oct 05`).
- **Footer.** `source: <bars source>, generated <ISO time, New York>`.

## Rules the data follows

- The moving averages and the 20-day volume average use the FULL series (about 2 years). The command then cuts them to the window. The lines are correct at the left edge.
- The formulas come from `indicators.py` (`sma`, `levels`). The chart has no formula of its own.
- Levels come from `indicators.levels` on the finished sessions, as in `technicals`. A level outside the price range of the window is not drawn. It stays in `data.levels`. A warning gives the count.
- A partial last bar (the session is not finished) is drawn. The title ends with `(session open)`. `data.partialLastBar` is `true`.
- A new listing: with fewer than 200 bars the SMA 200 line is left out, with a warning. SMA 50 and SMA 20 follow the same rule.
- Fewer than 20 bars: exit 2, `only N bars for SYM; a chart needs at least 20`.
- More `--days` than bars: the chart shows all bars, with a warning.
- A bar without volume is drawn without a volume bar, with a warning.

## Envelope

```json
{"ok": true, "command": "chart", "asOf": "...", "data": {
  "symbol": "GME",
  "path": "C:\\...\\var\\charts\\GME-20261010-165840.png",
  "bytes": 101515, "width": 1600, "height": 900,
  "days": 120, "firstDate": "2026-04-21", "lastDate": "2026-10-09", "lastClose": 26.56,
  "partialLastBar": false,
  "levels": {"support": [{"price": 25.25, "date": "2026-09-24", "touches": 1}], "resistance": []},
  "source": "yahoo_chart", "asOf": "2026-10-09",
  "cache": {"hit": false, "fetchedAt": "2026-10-10T16:58:40-04:00"}},
 "warnings": []}
```

- `path` is absolute and the file exists when the command ends. This is the value to send to Telegram.
- `width` and `height` are read from the PNG header of the written file.
- `days` is the number of sessions drawn (can be less than `--days`).
- `levels` has all levels from the core (up to 3 each side), also those not drawn.

## Errors

| Case | Exit | Output |
|---|---|---|
| Unknown symbol | 2 | The core error `unknown symbol X`. |
| `--days` outside 20..500, `--out` without `.png`, fewer than 20 bars | 2 | `usage` error. |
| Drawing or file write fails | 6 | `{"ok": false, "error": "chart_failed", "reason": "chart drawing failed (<ExceptionClass>)"}`. No trace, no message text. |
| Source or network errors | 4, 5, 6, 7 | From the core. |

## Implementation notes

- `src/woden_data/commands/chart.py`: arguments, data, envelope. It does not import matplotlib at module level.
- `src/woden_data/charting.py`: the drawing. It sets `matplotlib.use("Agg")` before `pyplot` is imported. No window, no GUI. The fonts are the DejaVu fonts inside matplotlib: no download.
- The command imports `charting` inside `run`. `woden-data bars --help` does not load matplotlib (a test checks this).
- The figure is closed in a `finally` block. No thread or process stays after the command.
- matplotlib keeps a font cache in its own config folder (`MPLCONFIGDIR`, default `~/.matplotlib`) the first time it runs. This is the only file it writes outside the repo.
- A `PYTHONPATH` that holds the `site-packages` of another Python (for example 3.14) can put a foreign Pillow in front of this venv's copy. `chart` drops those folders from `sys.path` before it imports matplotlib
  (`drop_foreign_pythonpath`; the repo `src` and this interpreter's own folders stay). If the import still fails, the command exits 9 with a message that names `env -u PYTHONPATH -u PYTHONHOME`.
- Dependency: `matplotlib` (BSD-style licence) with `numpy`, `pillow`, `contourpy`, `cycler`, `fonttools`, `kiwisolver`, `packaging`, `pyparsing`, `python-dateutil`, `six`.
