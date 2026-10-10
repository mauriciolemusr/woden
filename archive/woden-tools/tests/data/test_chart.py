"""`chart` end to end with scripted Yahoo replies. No pixel compare: the file is checked by its header."""

import os
import re
import subprocess
import sys

from woden_data import config
from woden_data import indicators as ind
from woden_data.commands import chart as chart_cmd

from .conftest import R, chart_json, rising_rows

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
DATA_KEYS = [
    "symbol", "path", "bytes", "width", "height", "days", "firstDate", "lastDate", "lastClose",
    "partialLastBar", "levels", "source", "asOf", "cache",
]


def png_size(path):
    with open(path, "rb") as handle:
        head = handle.read(24)
    assert head[:8] == PNG_SIGNATURE
    assert head[12:16] == b"IHDR"
    return int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")


def script(web, count=330, **kwargs):
    web.add("chart/TST", chart_json(rising_rows(count, **kwargs)))


def test_writes_a_png_1600_by_900_and_the_envelope(yahoo, run, tmp_path):
    target = tmp_path / "gme.png"
    code, out, err = run("chart", "gme", "--out", str(target))
    assert code == 0 and err is None and out["ok"] is True and out["command"] == "chart"
    data = out["data"]
    assert list(data) == DATA_KEYS
    assert os.path.isabs(data["path"]) and os.path.exists(data["path"])
    assert data["path"] == str(target) and data["symbol"] == "GME"
    assert png_size(target) == (1600, 900) and (data["width"], data["height"]) == (1600, 900)
    assert data["bytes"] == target.stat().st_size > 5000
    assert data["days"] == 120 and data["lastDate"] == data["asOf"] == "2026-10-09"
    assert data["source"] == "yahoo_chart" and data["cache"]["hit"] is False
    assert set(data["levels"]) == {"support", "resistance"}
    assert out["warnings"] == []
    assert not list(tmp_path.glob("*.tmp"))


def test_days_sets_the_window_and_the_limits(yahoo, run, tmp_path):
    _, wide, _ = run("chart", "GME", "--out", str(tmp_path / "a.png"))
    _, short, _ = run("chart", "GME", "--days", "30", "--out", str(tmp_path / "b.png"))
    _, longest, _ = run("chart", "GME", "--days", "500", "--out", str(tmp_path / "c.png"))
    assert (wide["data"]["days"], short["data"]["days"], longest["data"]["days"]) == (120, 30, 330)  # the fixture holds 330 bars
    assert any("only 330 bars exist" in w for w in longest["warnings"])
    assert short["data"]["firstDate"] > wide["data"]["firstDate"] > longest["data"]["firstDate"]
    assert short["data"]["lastClose"] == wide["data"]["lastClose"]
    _, low, _ = run("chart", "GME", "--days", "20", "--out", str(tmp_path / "d.png"))
    assert low["data"]["days"] == 20
    for bad in ("19", "501", "abc"):
        code, out, err = run("chart", "GME", "--days", bad, "--out", str(tmp_path / "e.png"))
        assert code == 2 and out is None and err["error"] == "usage"


def test_out_path_must_end_in_png_and_the_folder_is_made(yahoo, run, tmp_path):
    code, out, err = run("chart", "GME", "--out", str(tmp_path / "x.jpg"))
    assert code == 2 and err["reason"] == "--out must be a file path that ends with .png"
    assert not (tmp_path / "x.jpg").exists()
    deep = tmp_path / "one" / "two" / "chart.PNG"
    code, out, _ = run("chart", "GME", "--out", str(deep))
    assert code == 0 and deep.exists() and out["data"]["path"] == str(deep)


def test_default_path_is_var_charts_symbol_and_time(yahoo, run, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "ROOT", tmp_path)
    code, out, _ = run("chart", "nvda")
    assert code == 0
    path = out["data"]["path"]
    assert re.fullmatch(r"NVDA-20261010-120000\.png", os.path.basename(path))
    assert os.path.dirname(path) == str(tmp_path / "var" / "charts") and os.path.exists(path)


def test_new_listing_without_200_bars_still_draws_and_warns(web, run, tmp_path):
    script(web, count=150)
    target = tmp_path / "new.png"
    code, out, _ = run("chart", "TST", "--out", str(target))
    assert code == 0 and png_size(target) == (1600, 900)
    assert any("SMA 200 is left out" in w for w in out["warnings"])
    assert not any("SMA 20 " in w or "SMA 50 " in w for w in out["warnings"])


def test_fewer_than_20_bars_is_an_error_and_exactly_20_draws(web, run, tmp_path):
    script(web, count=19)
    code, out, err = run("chart", "TST", "--out", str(tmp_path / "a.png"))
    assert code == 2 and out is None and err["error"] == "usage"
    assert err["reason"] == "only 19 bars for TST; a chart needs at least 20"
    assert not (tmp_path / "a.png").exists()
    web.routes.clear()
    script(web, count=20)
    code, out, _ = run("chart", "TST", "--out", str(tmp_path / "b.png"), "--no-cache")
    assert code == 0 and out["data"]["days"] == 20 and (tmp_path / "b.png").exists()


def test_unknown_symbol_gives_the_core_error(web, run, tmp_path):
    web.add("chart/ZZZZ", R(404, '{"chart": {"result": null, "error": {"code": "Not Found"}}}'))
    code, out, err = run("chart", "ZZZZ", "--out", str(tmp_path / "z.png"))
    assert code == 2 and err["reason"] == "unknown symbol ZZZZ"
    assert not (tmp_path / "z.png").exists()


def test_sma_is_computed_on_the_full_series_then_cut(web, run, tmp_path, monkeypatch):
    from woden_data import charting

    seen = {}

    def fake_draw(data, tmp, final):
        seen["data"] = data
        with open(final, "wb") as handle:
            handle.write(PNG_SIGNATURE)

    monkeypatch.setattr(charting, "draw", fake_draw)
    monkeypatch.setattr(chart_cmd, "_png_size", lambda path: (1600, 900))
    rows = rising_rows(330)
    web.add("chart/TST", chart_json(rows))
    code, _, _ = run("chart", "TST", "--out", str(tmp_path / "s.png"))
    assert code == 0
    data = seen["data"]
    full = ind.sma([r[4] for r in rows], 200)
    assert len(data.dates) == 120 and data.smas[200] == full[-120:]
    assert data.smas[200][0] is not None  # a line at the left edge, not a gap
    assert data.volume_avg == ind.sma([float(r[5]) for r in rows], 20)[-120:]
    assert set(data.smas) == {20, 50, 200}


def test_partial_last_bar_is_drawn_and_named(web, run, tmp_path, fake_clock, monkeypatch):
    from woden_data import charting

    fake_clock.t = 2 * 86400 - 2 * 3600  # Monday 2026-10-12 10:00 New York, market open
    web.add("chart/TST", chart_json(rising_rows(260, end="2026-10-12")))
    seen = {}
    real_draw = charting.draw

    def spy(data, tmp, final):
        seen["data"] = data
        real_draw(data, tmp, final)

    monkeypatch.setattr(charting, "draw", spy)
    code, out, _ = run("chart", "TST", "--out", str(tmp_path / "p.png"))
    assert code == 0 and out["data"]["partialLastBar"] is True and out["data"]["lastDate"] == "2026-10-12"
    title = charting._title(seen["data"])
    assert title.startswith("TST  daily  ") and title.endswith("(session open)")
    assert png_size(tmp_path / "p.png") == (1600, 900)


def test_agg_backend_is_in_use(yahoo, run, tmp_path):
    import matplotlib

    run("chart", "GME", "--out", str(tmp_path / "g.png"))
    assert matplotlib.get_backend().lower() == "agg"


def test_a_draw_error_exits_6_with_the_class_name_and_leaves_no_file(yahoo, run, tmp_path, monkeypatch):
    from matplotlib.figure import Figure

    def broken(self, *args, **kwargs):
        raise ValueError("secret detail https://example.test/x")

    monkeypatch.setattr(Figure, "savefig", broken)
    target = tmp_path / "bad.png"
    code, out, err = run("chart", "GME", "--out", str(target))
    assert code == 6 and out is None
    assert err == {"ok": False, "error": "chart_failed", "reason": "chart drawing failed (ValueError)"}
    assert not target.exists() and not list(tmp_path.glob("*.tmp"))


def test_matplotlib_is_not_imported_by_the_other_commands(tmp_path):
    code = (
        "import sys\n"
        "from woden_data import cli\n"
        "for argv in (['bars', '--help'], ['technicals', '--help'], ['--help']):\n"
        "    try:\n"
        "        cli.main(argv)\n"
        "    except SystemExit:\n"
        "        pass\n"
        "print('matplotlib' in sys.modules)\n"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=tmp_path, timeout=60)
    assert done.stdout.strip().splitlines()[-1] == "False", done.stderr
