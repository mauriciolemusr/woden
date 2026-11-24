"""v2 lane L3: wake.py (wake file writer, 6 h dedupe, launcher). Offline; starts no process."""

import json
from datetime import datetime, timedelta

import pytest

from woden_data import wake

T0 = datetime(2026, 11, 23, 10, 0, 0, tzinfo=wake.CT)


def test_file_name_fields_and_atomic(tmp_path):
    path = wake.write_wake("news-watch", "trigger:T3", None, "a  b\nc", {"asOf": "t", "source": "s"}, "k", now=T0, folder=tmp_path)
    assert path.name == "20261123T100000-MARKET-trigger-T3.json"
    body = json.loads(path.read_text(encoding="utf-8"))
    assert body == {"v": 1, "ts": "2026-11-23T10:00:00-06:00", "source": "news-watch", "kind": "trigger:T3", "symbol": None,
                    "summary": "a b c", "data": {"asOf": "t", "source": "s"}, "dedupe_key": "k"}
    assert [p.name for p in tmp_path.iterdir()] == [path.name]  # no .tmp left behind


def test_same_second_gets_a_suffix(tmp_path):
    a = wake.write_wake("tape-watch", "cut", "GME", "s", {}, "k1", now=T0, folder=tmp_path)
    b = wake.write_wake("tape-watch", "cut", "GME", "s", {}, "k2", now=T0, folder=tmp_path)
    assert a != b and b.name.endswith("-2.json")


def test_dedupe_six_hours_also_against_launched(tmp_path):
    first = wake.write_wake("tape-watch", "cut", "GME", "s", {}, "k1", now=T0, folder=tmp_path)
    assert first and wake.write_wake("tape-watch", "cut", "GME", "s", {}, "k1", now=T0 + timedelta(hours=5, minutes=59), folder=tmp_path) is None
    wake.claim(first)  # launched files still count
    assert wake.write_wake("tape-watch", "cut", "GME", "s", {}, "k1", now=T0 + timedelta(hours=5), folder=tmp_path) is None
    assert wake.write_wake("tape-watch", "cut", "GME", "s", {}, "k1", now=T0 + timedelta(hours=6, minutes=1), folder=tmp_path)
    assert wake.write_wake("tape-watch", "cut", "GME", "s", {}, "other", now=T0, folder=tmp_path)


@pytest.mark.parametrize("kw", [{"source": "x"}, {"kind": "sell"}, {"kind": "trigger:T9"}, {"symbol": "bad sym"}, {"dedupe_key": ""}, {"data": []}])
def test_bad_input_is_refused(tmp_path, kw):
    args = dict(source="tape-watch", kind="cut", symbol="GME", summary="s", data={}, dedupe_key="k")
    args.update(kw)
    with pytest.raises(ValueError):
        wake.write_wake(args["source"], args["kind"], args["symbol"], args["summary"], args["data"], args["dedupe_key"], now=T0, folder=tmp_path)


def test_launcher_starts_one_session_per_file_and_claims(tmp_path):
    wake.write_wake("tape-watch", "cut", "GME", "cut hit", {"test": True}, "k1", now=T0, folder=tmp_path / "w")
    wake.write_wake("news-watch", "news", "AMD", "news", {}, "k2", now=T0 + timedelta(seconds=1), folder=tmp_path / "w")
    started = []
    out = wake.launch_pending(lambda cmd: started.append(cmd) or 100 + len(started), folder=tmp_path / "w", prompt_dir=tmp_path / "p")
    assert len(started) == 2 and [o["pid"] for o in out] == [101, 102]
    assert wake.pending(tmp_path / "w") == []  # claimed: a second pass starts nothing
    assert wake.launch_pending(lambda c: 1 / 0, folder=tmp_path / "w", prompt_dir=tmp_path / "p") == []
    cmd = started[0]
    assert cmd[:4] == ["hermes", "-p", "woden", "chat"] and "--oneshot" in cmd
    assert not {"--resume", "--continue", "-c"} & set(cmd)  # its own new session, never his chat session
    text = (tmp_path / "p" / "20261123T100000-GME-cut.prompt.txt").read_text(encoding="utf-8")
    assert "NEVER send any broker instruction" in text and "TEST EVENT" in text


def test_failed_start_puts_the_file_back(tmp_path):
    wake.write_wake("tape-watch", "cut", "GME", "s", {}, "k1", now=T0, folder=tmp_path)

    def boom(cmd):
        raise OSError("no hermes")

    out = wake.launch_pending(boom, folder=tmp_path, prompt_dir=tmp_path / "p")
    assert "error" in out[0] and len(wake.pending(tmp_path)) == 1
