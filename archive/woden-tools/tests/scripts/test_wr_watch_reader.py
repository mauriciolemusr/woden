"""Lane wr: watch_reader skips run-suffix names, accepts partial_data quotes; the research prompt routes dry runs to research/dryrun.

Offline: g.etrade is faked, the root is a scratch copy.
"""
import datetime as dt
import importlib.util
import json
import sys

import pytest

from _woden_scripts import SCRIPTS, need

need("watch_reader.py")
need("memory_register.py")
need("research_prompt.md")
sys.path.insert(0, str(SCRIPTS))
_spec = importlib.util.spec_from_file_location("watch_reader_wr", SCRIPTS / "watch_reader.py")
wr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(wr)

OPEN = "2026-11-06T13:15:00-06:00"
TOUCH = {"type": "touch", "level": 100.0}


def put(root, name, sym, status="ARMED"):
    d = root / "workspace" / "research" / "daily" / "2026-11-06"
    d.mkdir(parents=True, exist_ok=True)
    v = {"sym": sym, "status": status, "trigger": dict(TOUCH, expires="2026-11-20")}
    (d / name).write_text("# x\n```json\n%s\n```\n" % json.dumps(v), encoding="utf-8")


@pytest.fixture
def root(tmp_path):
    r = tmp_path / "woden"
    (r / "workspace" / "state").mkdir(parents=True)
    (r / "workspace" / "exits").mkdir(parents=True)
    return r


def q(sym):
    return {"symbol": sym, "delayed": False, "dateTimeUTC": dt.datetime.now().timestamp() - 5, "All": {"bid": 99.9, "ask": 100.1, "low": 99.0, "high": 101.0}}


def test_run_suffix_and_review_names_are_skipped_once(root):
    put(root, "MCHP.md", "MCHP")
    for n in ("MCHP-0102.md", "MCHP-0102-review.md", "MCHP-review-0102.md", "MCHP-fit-0102.json.md", "LRN-0102.md"):
        put(root, n, "MCHP")
    seen = []
    rc, lines = wr.run_pass(wr.paths(str(root)), wr.now_ct(OPEN),
                            quotes_fn=lambda syms: (seen.append(list(syms)) or {}, None))
    assert seen == [["MCHP"]]  # only the ticker file reaches the quote call
    skip = [x for x in lines if x.startswith("skipped ")]
    assert len(skip) == 1 and "MCHP-0102.md" in skip[0] and "LRN-0102.md" in skip[0]
    assert rc == 0 and not any("ERROR" in x for x in lines)


def fake_etrade(payload):
    return lambda args, timeout=90: payload


def test_partial_data_with_quotes_uses_them_and_warns(root, monkeypatch):
    put(root, "AAPL.md", "AAPL")
    put(root, "ZZZZ.md", "ZZZZ")
    monkeypatch.setattr(wr.g, "etrade", fake_etrade({"ok": False, "error": "partial_data", "missing": ["ZZZZ"],
                                                       "data": {"quotes": [q("AAPL")]}}))
    quotes, err, warns = wr.fetch_quotes(["AAPL", "ZZZZ"])
    assert err is None and list(quotes) == ["AAPL"]
    assert len(warns) == 1 and "ZZZZ" in warns[0]
    rc, lines = wr.run_pass(wr.paths(str(root)), wr.now_ct(OPEN))
    assert rc == 0
    assert sum(x.startswith("WARNING: quotes missing for ZZZZ") for x in lines) == 1
    assert any("HIT armed_hit AAPL" in x for x in lines)
    assert not any("quote pull failed" in x for x in lines)


def test_partial_data_with_zero_quotes_is_exit_2(root, monkeypatch):
    put(root, "ZZZZ.md", "ZZZZ")
    monkeypatch.setattr(wr.g, "etrade", fake_etrade({"ok": False, "error": "partial_data", "missing": ["ZZZZ"],
                                                       "data": {"quotes": []}}))
    rc, lines = wr.run_pass(wr.paths(str(root)), wr.now_ct(OPEN))
    assert rc == 2 and any("ERROR: quote pull failed" in x for x in lines)


def test_research_prompt_routes_dry_runs_to_dryrun_folder():
    t = (SCRIPTS / "research_prompt.md").read_text(encoding="utf-8")
    assert "workspace/research/dryrun/<YYYY-MM-DD>/" in t
    assert "NEVER writes ticker, review or fit files into research/daily/" in t
    assert "Write OUT/<SYM>.md" in t and "OUT/<SYM>-review.md" in t and "OUT/<SYM>-fit.json" in t
    assert "research/daily/<date>/<SYM>" not in t
