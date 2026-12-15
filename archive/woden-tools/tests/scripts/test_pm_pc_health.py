"""pc_health.py (lane pm, T18): gap logic, event parsing, one-line output, alert-once. Offline (--no-system)."""
import datetime as dt
import importlib.util
import json
import pathlib
import subprocess
import sys

import pytest

from _woden_scripts import need

FIX = pathlib.Path(__file__).parent / "fixtures" / "pm_events.xml"


def D(s):
    return dt.datetime.fromisoformat(s)


@pytest.fixture(scope="module")
def pc():
    spec = importlib.util.spec_from_file_location("pc_health_under_test", need("pc_health.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.mark.parametrize("prev,now,gap", [
    ("2026-11-06 10:00", "2026-11-06 10:15", False),     # normal 15-min cadence
    ("2026-11-05 15:15", "2026-11-06 07:00", False),     # overnight: outside the window
    ("2026-11-06 14:45", "2026-11-06 15:15", True),      # two missed runs
    ("2026-11-05 15:15", "2026-11-06 07:35", True),      # booted late: 35 min of the window missed
    ("2026-11-06 15:15", "2026-11-09 07:00", False),     # weekend
    ("2026-11-06 09:00", "2026-11-06 09:21", True),      # 21 min > 20
])
def test_gap_detection(pc, prev, now, gap):
    assert bool(pc.detect_gap(D(prev), D(now))) is gap


def test_parse_events_keeps_power_events_only(pc):
    ev = pc.parse_events(FIX.read_text())
    assert [e["what"] for e in ev] == ["wake", "boot", "power-loss-or-crash", "unexpected-shutdown"]
    assert ev[0]["wake_source"] == "Timer"
    assert ev[2]["sleep_in_progress"] == "6" and ev[3]["previous_shutdown_time"] == "11:35:37 PM"


def test_query_names_providers_and_ids(pc):
    q = pc.build_query(60000)
    assert "Provider[@Name='User32'] and EventID=1074" in q and "EventID=6008" in q and "timediff(@SystemTime) <= 60000" in q


def run(tmp_path, *args):
    p = subprocess.run([sys.executable, "-I", str(need("pc_health.py")), "--state", str(tmp_path / "hb.json"), "--no-system", *args],
                       capture_output=True, text=True, timeout=60)
    return p.returncode, p.stdout.strip()


def test_run_writes_heartbeat_line_and_alerts_once(tmp_path):
    assert run(tmp_path, "--line")[0] == 2                 # no heartbeat file yet: read-only flags do not run
    assert run(tmp_path, "--now", "2026-11-06T07:00:00") == (0, "")
    rc, out = run(tmp_path, "--now", "2026-11-06T07:05:00", "--line")
    assert rc == 0 and out.startswith("PC: up since") and out.endswith("reboot pending no")
    hb = json.loads((tmp_path / "hb.json").read_text())
    assert hb["at"] == "2026-11-06T07:00:00" and hb["gap"] is None and "line" in hb
    # booted late: 35 min gap in the window -> one alert; the next run is quiet; the line shows the gap
    rc, out = run(tmp_path, "--now", "2026-11-06T07:35:00", "--events-xml", str(FIX))
    assert rc == 0 and "PC gap" in out and "35 min" in out and "unexpected shutdown" in out
    rc, out = run(tmp_path, "--now", "2026-11-06T07:50:00")
    assert rc == 0 and out == ""
    rc, out = run(tmp_path, "--now", "2026-11-06T08:05:00", "--line")
    assert "last gap 35 min 11/06 07:00-07:35" in out
    assert "heartbeat 105 min old" in run(tmp_path, "--now", "2026-11-06T09:35:00", "--line")[1]


def test_reboot_pending_alert_once_per_day(tmp_path):
    rc, out = run(tmp_path, "--now", "2026-11-06T07:00:00", "--reboot-pending")
    assert "reboot pending" in out
    assert run(tmp_path, "--now", "2026-11-06T07:15:00", "--reboot-pending")[1] == ""
    run(tmp_path, "--now", "2026-11-06T07:30:00", "--reboot-pending")
    assert "reboot pending yes" in run(tmp_path, "--now", "2026-11-06T07:31:00", "--line")[1]
