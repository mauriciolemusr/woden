"""Lane acc7 script fixes: iv_rank --help (item 4), ZoneInfo fallback in the continuity scripts (item 5). Offline."""
import subprocess
import sys

from _woden_scripts import need


def _run(script, *args):
    return subprocess.run([sys.executable, "-I", str(need(script)), *args], capture_output=True,
                          text=True, encoding="utf-8", timeout=60)


def test_iv_rank_help_prints_usage_and_exits_zero():
    p = _run("iv_rank.py", "--help")
    assert p.returncode == 0 and "usage: iv_rank.py" in p.stdout and "--force-fallback" in p.stdout
    assert "Traceback" not in p.stderr


def test_iv_rank_without_symbols_is_a_usage_error():
    p = _run("iv_rank.py")
    assert p.returncode == 2 and "usage: iv_rank.py" in p.stdout


# ---------------------------------------------------------------- item 5: America/Chicago without tzdata
import datetime as dt
import importlib.util

import pytest

UTC = dt.timezone.utc


@pytest.fixture(scope="module")
def ct():
    spec = importlib.util.spec_from_file_location("ct_zone_under_test", need("ct_zone.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m.CT


@pytest.mark.parametrize("utc,off,name", [
    ((2026, 3, 8, 7, 59), -6, "CST"), ((2026, 3, 8, 8, 0), -5, "CDT"),    # DST starts 2nd Sun March 02:00 CST
    ((2026, 11, 1, 6, 59), -5, "CDT"), ((2026, 11, 1, 7, 0), -6, "CST"),  # DST ends 1st Sun Nov 02:00 CDT
    ((2026, 7, 1, 12, 0), -5, "CDT"), ((2026, 1, 15, 12, 0), -6, "CST"),
])
def test_fallback_ct_follows_the_us_dst_rule(ct, utc, off, name):
    local = dt.datetime(*utc, tzinfo=UTC).astimezone(ct)
    assert local.utcoffset() == dt.timedelta(hours=off) and local.tzname() == name


def test_fallback_ct_matches_zoneinfo_every_hour_of_2026_and_2027(ct):
    zi = pytest.importorskip("zoneinfo")
    try:
        real = zi.ZoneInfo("America/Chicago")
    except Exception:
        pytest.skip("no tzdata here")
    t, end = dt.datetime(2026, 1, 1, tzinfo=UTC), dt.datetime(2028, 1, 1, tzinfo=UTC)
    while t < end:
        a, b = t.astimezone(ct), t.astimezone(real)
        assert (a.replace(tzinfo=None), a.utcoffset()) == (b.replace(tzinfo=None), b.utcoffset()), t
        t += dt.timedelta(hours=1)


def test_fallback_ct_wall_time_round_trip(ct):
    d = dt.datetime(2026, 11, 6, 14, 1, tzinfo=ct)
    assert d.utcoffset() == dt.timedelta(hours=-6) and d.astimezone(UTC).hour == 20
    d = dt.datetime(2026, 7, 6, 14, 1, tzinfo=ct)
    assert d.utcoffset() == dt.timedelta(hours=-5) and d.astimezone(UTC).hour == 19


@pytest.mark.parametrize("script", ["continuity_numbers.py", "scorekeeper.py"])
def test_scripts_import_with_no_tzdata(script):
    """zoneinfo made unavailable (sys.modules entry None): the script must still load and CT must work."""
    code = ("import sys,runpy; sys.modules['zoneinfo']=None; "
            "g=runpy.run_path(sys.argv[1], run_name='acc7_import'); "
            "import datetime as dt; print(dt.datetime(2026,7,1,12,tzinfo=dt.timezone.utc).astimezone(g['CT']).tzname())")
    p = subprocess.run([sys.executable, "-I", "-c", code, str(need(script))], capture_output=True,
                       text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    assert p.stdout.strip() == "CDT"

