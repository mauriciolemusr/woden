"""Lane wA (Geass order 10): workflow stamp lib, 3 check scripts, format_check guard rule `workflow_stamp`.

Offline. Scripts live in the Woden profile (not in git); fixtures: MSFT.md (ARMED, has PITCH CARD) and a real
IRTC ticker + blind critic pair (NO verdict, both pass validate_report). 14 tests (lean on purpose)."""
import importlib.util
import json
import pathlib
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone

import pytest

from _woden_scripts import SCRIPTS, need

FIX = pathlib.Path(__file__).parent / "fixtures"
IRTC_NOW = "2026-11-09T04:00:00-06:00"   # IRTC pair was written 2026-11-09 03:04 CT
MSFT_NOW = "2026-11-06T12:41:00-06:00"


def _load(name):
    spec = importlib.util.spec_from_file_location("wA_" + name[:-3], need(name))
    mod = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(SCRIPTS))
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture()
def ws(tmp_path, monkeypatch):
    monkeypatch.setenv("WODEN_STAMP_DIR", str(tmp_path / "stamps"))
    return _load("workflow_stamp.py")


@pytest.fixture(scope="module")
def fc():
    return _load("format_check.py")


# ---------------------------------------------------------------- stamp lib
def test_message_hash_normalizes(ws):
    a = "**T 9:00 AM CT**  \r\n\r\n• SPY 1.0 +1%   \r\n\r\n\r\n"
    assert ws.message_hash(a) == ws.message_hash("\n\n**T 9:00 AM CT**\n\n• SPY 1.0 +1%\n")
    assert ws.message_hash(a) != ws.message_hash("**T 9:00 AM CT**\n\n• SPY 1.1 +1%")


def test_find_stamp_matches_hash_result_and_age(ws):
    text = "hello market"
    ws.write_stamp("market-read", "FAIL", ["x"], [], text)
    assert ws.find_stamp(text) is None                       # FAIL stamp never counts
    st = ws.write_stamp("market-read", "PASS", [], [], text, "wf_check_market_read.py")
    assert set(st) == {"version", "skill", "time_ct", "result", "reasons", "artifacts", "message_sha256", "check_script"}
    assert ws.find_stamp(text + "\n")["message_sha256"] == st["message_sha256"]   # trailing newline ignored
    assert ws.find_stamp("other text") is None               # other text: no stamp
    old = datetime.now(timezone.utc) - timedelta(hours=7)
    p = next(pathlib.Path(ws.stamp_dir()).glob("*.json"))
    for f in pathlib.Path(ws.stamp_dir()).glob("*.json"):
        d = json.loads(f.read_text())
        d["time_ct"] = old.isoformat()
        f.write_text(json.dumps(d))
    assert ws.find_stamp(text) is None                       # 7 h old > 6 h
    assert ws.find_stamp(text, max_age_hours=8) is not None


def test_verify_stamp_detects_changed_artifact(ws, tmp_path):
    art = tmp_path / "a.md"
    art.write_text("one", encoding="utf-8")
    ws.write_stamp("stock-thesis", "PASS", [], [str(art)], "m")
    path = next(pathlib.Path(ws.stamp_dir()).glob("*.json"))
    assert ws.verify_stamp(path) == (True, "ok")
    art.write_text("two", encoding="utf-8")
    ok, why = ws.verify_stamp(path)
    assert not ok and "changed" in why
    art.unlink()
    assert "missing" in ws.verify_stamp(path)[1]
    assert ws.verify_stamp(tmp_path / "none.json")[0] is False


# ---------------------------------------------------------------- market-read
def _market_read(n_sources=5, drop=None, cnv=True):
    src = ["- 2026-11-09 | Reuters | Fed minutes | https://www.reuters.com/a",
           "- 2026-11-09 | Bloomberg | yields | https://www.bloomberg.com/b",
           "- 2026-11-09 08:45 CT | woden-etrade quotes | SPY 736.22",
           "- 2026-11-08 | WSJ | earnings week",
           "- 7:55 AM CT | finviz | breadth"][:n_sources]
    lv = [f"- {s}: support 680, resistance 690; SMA50 684.2; structure: range" for s in
          ("SPY", "QQQ", "IWM", "DIA", "SMH", "RSP") if s != drop]
    out = ["## Sources", *src, "", "## Levels", *lv, ""]
    if cnv:
        out += ["## Could not verify", "- Options flow for IWM: no data source today"]
    return "\n".join(out)


def test_market_read_good_passes_and_shallow_fails(tmp_path):
    m = _load("wf_check_market_read.py")
    assert m.check(_market_read()) == []
    assert any("[sources] 4" in r for r in m.check(_market_read(n_sources=4)))
    assert any("SMH: no line" in r for r in m.check(_market_read(drop="SMH")))
    assert any("[could_not_verify]" in r for r in m.check(_market_read(cnv=False)))
    shallow = _market_read().replace("SMA50 684.2; ", "").replace("range", "")
    assert sum("missing" in r for r in m.check(shallow)) == 6  # no MA, no structure word on every index
    assert any("[sources]" in r for r in m.check(_market_read().replace("- 2026-11-08 | WSJ", "- WSJ")))  # undated


def test_market_read_cli_exit_codes_and_stamp(tmp_path):
    good, bad = tmp_path / "g.md", tmp_path / "b.md"
    good.write_text(_market_read(), encoding="utf-8")
    bad.write_text(_market_read(n_sources=2), encoding="utf-8")
    env = {"WODEN_STAMP_DIR": str(tmp_path / "st"), "SYSTEMROOT": "C:/Windows"}
    run = lambda f, *x: subprocess.run([sys.executable, "-I", str(need("wf_check_market_read.py")), "--file", str(f), *x],
                                       capture_output=True, text=True, env=env)
    r = run(good, "--message", str(good))
    assert r.returncode == 0 and r.stdout.startswith("PASS market-read")
    assert run(bad).returncode == 1 and run(bad).stdout.startswith("FAIL market-read")
    stamps = [json.loads(p.read_text()) for p in (tmp_path / "st").glob("*.json")]
    assert sorted(s["result"] for s in stamps) == ["FAIL", "FAIL", "PASS"]
    n = len(list((tmp_path / "st").glob("*.json")))
    run(good, "--no-stamp")
    assert len(list((tmp_path / "st").glob("*.json"))) == n


# ---------------------------------------------------------------- stock-thesis
@pytest.fixture()
def irtc(tmp_path):
    for n in ("IRTC.md", "IRTC-review.md"):
        (tmp_path / n).write_bytes((FIX / "wA" / n).read_bytes())
    return tmp_path


def test_stock_thesis_good_pair_passes(irtc):
    t = _load("wf_check_stock_thesis.py")
    assert t.check(str(irtc / "IRTC.md"), now=IRTC_NOW) == []


def test_stock_thesis_shallow_fails_on_critic_stale_data_and_card(irtc, tmp_path):
    t = _load("wf_check_stock_thesis.py")
    (irtc / "IRTC-review.md").unlink()
    assert any("[critic]" in r for r in t.check(str(irtc / "IRTC.md"), now=IRTC_NOW))
    (irtc / "IRTC-review.md").write_bytes((FIX / "wA" / "IRTC-review.md").read_bytes())
    stale = t.check(str(irtc / "IRTC.md"), now="2026-11-09T20:00:00-06:00")
    assert any("[data_stamps]" in r for r in stale)
    msft = tmp_path / "m" / "MSFT.md"
    msft.parent.mkdir()
    text = (FIX / "MSFT.md").read_text(encoding="utf-8")
    msft.write_text(re.sub(r'^ "pitch_card":\{.*\},\n', "", text, flags=re.M), encoding="utf-8")
    reasons = t.check(str(msft), now=MSFT_NOW)
    assert any("pitch_card is required" in r for r in reasons)  # reuses validate_report, no copied rule
    assert any("[critic]" in r for r in reasons)


# ---------------------------------------------------------------- scouting-run
def test_scouting_run_good_run_passes_and_run_without_card_fails(irtc, tmp_path):
    s = _load("wf_check_scouting_run.py")
    assert s.check(str(irtc), now=IRTC_NOW)[0] == []
    bad = tmp_path / "bad"
    bad.mkdir()
    text = (FIX / "MSFT.md").read_text(encoding="utf-8")
    (bad / "MSFT.md").write_text(re.sub(r'^ "pitch_card":\{.*\},\n', "", text, flags=re.M), encoding="utf-8")
    reasons, checked = s.check(str(bad), now=MSFT_NOW)
    assert checked and any("pitch_card is required" in r for r in reasons)
    empty = tmp_path / "empty"
    empty.mkdir()
    assert any("no ticker file" in r for r in s.check(str(empty))[0])


def test_scouting_run_skips_run_suffix_and_notes(irtc):
    s = _load("wf_check_scouting_run.py")
    (irtc / "IRTC-0512.md").write_text("garbage", encoding="utf-8")
    (irtc / "macro-deep.md").write_text("garbage", encoding="utf-8")
    assert s.check(str(irtc), now=IRTC_NOW)[0] == []


# ---------------------------------------------------------------- guard
MARKET = (FIX / "good_midday.txt").read_text(encoding="utf-8")
NON_MARKET = "**⏰ Reminder · 9:00 AM CT**\n\n**Tasks**\n• Send the signed form to the broker\n"


def _rules(fc, text, **kw):
    return [f["rule"] for f in fc.check(text, **kw)["failures"]]


def test_guard_stampless_market_answer_fails_when_switched_on(fc, ws):
    assert _rules(fc, MARKET, require_stamp=True) == ["workflow_stamp"]
    pitch_like = MARKET.replace("**Market**", "**Market**\n• MCHP PUT 50 · spread 7.1%, $12 · **+2.4%**")
    assert "workflow_stamp" in _rules(fc, pitch_like, require_stamp=True)


def test_guard_stamped_market_answer_passes_and_edited_text_fails(fc, ws):
    ws.write_stamp("market-read", "PASS", [], [], MARKET)
    assert fc.check(MARKET, require_stamp=True)["ok"]
    assert "workflow_stamp" in _rules(fc, MARKET.replace("736.22", "737.00"), require_stamp=True)


def test_guard_non_market_message_passes_with_switch_on(fc, ws):
    assert fc.check(NON_MARKET, require_stamp=True)["ok"]


def test_guard_switch_off_is_old_behaviour_and_env_turns_it_on(fc, ws, monkeypatch):
    monkeypatch.delenv("WODEN_REQUIRE_WF_STAMP", raising=False)
    assert fc.check(MARKET)["ok"]                          # default off
    assert fc.check(MARKET, require_stamp=False)["ok"]
    monkeypatch.setenv("WODEN_REQUIRE_WF_STAMP", "1")
    assert _rules(fc, MARKET) == ["workflow_stamp"]
    monkeypatch.setenv("WODEN_REQUIRE_WF_STAMP", "0")
    assert fc.check(MARKET)["ok"]


def test_guard_cli_and_send_checked_flag(tmp_path):
    f = tmp_path / "m.txt"
    f.write_text(MARKET, encoding="utf-8")
    env = {"WODEN_STAMP_DIR": str(tmp_path / "st"), "SYSTEMROOT": "C:/Windows"}
    r = subprocess.run([sys.executable, "-I", str(need("format_check.py")), "--file", str(f), "--require-stamp"],
                       capture_output=True, text=True, env=env)
    assert r.returncode == 1 and "[workflow_stamp]" in r.stdout
    r = subprocess.run([sys.executable, "-I", str(need("send_checked.py")), "--file", str(f), "--require-stamp",
                        "--", sys.executable, "-c", "print('SENT')"],
                       capture_output=True, text=True, env=dict(env, WODEN_FORMAT_LOG=str(tmp_path / "log.jsonl")))
    assert r.returncode == 1 and "SENT" not in r.stdout
