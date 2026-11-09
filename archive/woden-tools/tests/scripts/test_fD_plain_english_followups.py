"""Lane fD: plain_english follow-ups. Weekly / scorekeeper text, governance-audit one-liner, bottom-watch alerts.
Offline: scratch DB, fake g.run, tmp format log. Nothing is sent."""
import argparse
import importlib.util
import sqlite3
import sys

import pytest

from _woden_scripts import SCRIPTS, need

BOTTOM_PROMPT = SCRIPTS / "prompts" / "bottom-watch.md"


def _load(name):
    sys.path.insert(0, str(SCRIPTS))
    try:
        spec = importlib.util.spec_from_file_location(name + "_fD", need(f"{name}.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        sys.path.pop(0)


@pytest.fixture(autouse=True)
def tmp_format_log(tmp_path, monkeypatch):
    monkeypatch.setenv("WODEN_FORMAT_LOG", str(tmp_path / "format-log.jsonl"))


@pytest.fixture
def sk(tmp_path, monkeypatch):
    mod = _load("scorekeeper")
    path = tmp_path / "woden.db"
    con = sqlite3.connect(path)
    con.executescript("""
    CREATE TABLE picks(id INTEGER PRIMARY KEY, scan_id TEXT, scan_time TEXT, symbol TEXT, side TEXT, tags TEXT);
    CREATE TABLE pick_outcomes(pick_id INT, horizon INT, target_date TEXT, stock_ret_pct REAL, opt_ret_pct REAL,
                               as_of TEXT, PRIMARY KEY(pick_id, horizon));
    CREATE TABLE pick_marks(pick_id INT, date TEXT, stock_high REAL, stock_low REAL, PRIMARY KEY(pick_id, date));
    CREATE TABLE research_log(id INTEGER PRIMARY KEY, symbol TEXT, verdict TEXT, researched_at TEXT, note TEXT);
    CREATE TABLE trades(id INTEGER PRIMARY KEY, sym TEXT, side TEXT, qty INT, entry_px REAL, pnl REAL, pnl_pct REAL,
                        status TEXT, qty_shares REAL, cost_basis REAL);
    INSERT INTO picks VALUES(1,'s','2026-11-02T09:00:00','AAA','CALL',NULL);
    INSERT INTO pick_outcomes VALUES(1,1,'2026-11-03',1.0,5.0,'x');
    INSERT INTO pick_marks VALUES(1,'2026-11-02',101,99);
    INSERT INTO pick_marks VALUES(1,'2026-11-03',100,94);
    INSERT INTO research_log(symbol,verdict,researched_at,note) VALUES('AAA','DROP','2026-11-02T10:00:00','NO call, target 110, stop 95');
    INSERT INTO research_log(symbol,verdict,researched_at,note) VALUES('CCC','DROP','2026-11-02T10:00:00','NO, no levels');
    """)
    mod.ensure_marks_table(con)
    con.executemany("INSERT INTO account_marks VALUES(?,?,?,?,?,?,?,?)", [
        ("2026-11-05", 1000.0, 0.0, 1, "t", "a", "a", None), ("2026-11-06", 1100.0, 0.0, 1, "t", "a", "a", None)])
    con.commit()
    con.close()
    bars = [{"date": d, "close": c, "adjClose": c} for d, c in (("2026-11-05", 100.0), ("2026-11-06", 101.0))]
    monkeypatch.setattr(mod, "DB", str(path))
    monkeypatch.setattr(mod, "_BARS", {"SPY": bars, "QQQ": bars})
    return mod


def _flagged(fc, text):
    return [p["reason"] if isinstance(p, dict) else p for p in fc.plain_english_problems(text)]


def test_weekly_render_has_no_plain_english_problem(sk):
    fc = _load("format_check")
    text = sk.mode_weekly(argparse.Namespace())["text"]
    assert "skipped names" in text  # the NO-accuracy line is in the render
    assert _flagged(fc, text) == []
    assert fc.check(text)["ok"]


@pytest.mark.parametrize("mode", ["no_accuracy", "account", "sources", "vehicles", "calibration"])
def test_every_scorekeeper_text_mode_passes_plain_english(sk, mode):
    """The other text modes also reach Mauricio when Woden quotes them: no flagged word in any of them.
    The `angles` mode is a developer table (angle names, file names in its GAP lines); it never goes in the weekly."""
    fc = _load("format_check")
    args = argparse.Namespace(window=None, date=None)
    res = sk.MODES[mode](args) if mode != "account" else sk._weekly_account(args)
    text = sk.render(res) if mode != "account" else "TWR %s" % res["twr_pct"]
    assert _flagged(fc, text) == [], text


@pytest.fixture
def audit():
    return _load("governance_audit")


def test_audit_sends_fixed_line_when_message_has_jargon(audit, monkeypatch):
    sent = []
    first = "BUY MNST had no gate_order.py record (ARMED, 0 rows)"
    msg = audit.telegram_line("2026-11-09", 2, first)
    monkeypatch.setattr(audit.g, "run", lambda cmd, timeout=90: sent.append(cmd) or (0, "", ""))  # fake send
    audit.g.run(["hermes", "-p", "woden", "send", "-t", "telegram", msg], timeout=60)
    assert msg == "Woden governance audit 2026-11-09: 2 issue(s); details in the audit file."
    assert "gate_order" not in sent[0][-1] and "ARMED" not in sent[0][-1]


def test_audit_sends_original_when_message_is_clean(audit):
    first = "BUY MNST at $1.00 had no approval on record"
    msg = audit.telegram_line("2026-11-09", 1, first)
    assert msg == "Woden governance audit 2026-11-09: 1 violation(s). First: " + first


def test_audit_main_sends_the_guarded_line():
    """main() must build the Telegram text with telegram_line, never the raw string."""
    src = need("governance_audit.py").read_text(encoding="utf-8")
    assert "msg = telegram_line(day, nviol, first)" in src
    assert 'msg = "Woden governance audit %s: %d violation(s). First' not in src.split("def main(argv")[1]


SAMPLE_STATE_CHANGE = """**🚨 Bottom watch · 1:30 PM CT**
**SELLING → CAPITULATION · INTRADAY · PARTIAL SIGNAL SET (missing: B1/B3, B5)**

**Signals**
• B2 ✔ · B6 ✔ · B4 ✘ · B7 ✔
• Volume 2.7x average, VIX fading

**Market**
• SPY (SPDR S&P 500 ETF) $731.20 · **-1.4%**
• QQQ (Invesco QQQ) $652.10 · **-1.9%**
• VIX $24.8 · **+3.1%**

**👉 Action:** pitch tranche 1 of MSFT (Microsoft) on the close?
"""

SAMPLE_ZONE_ENTRY = """**🚨 Bottom watch · 10:30 AM CT**
**NO-SIGNAL → SELLING · INTRADAY**

**Zones**
• MSFT (Microsoft) $401.50 · **-0.8%**, ready to buy at 400–405, expires 11/12
• NVDA (NVIDIA) $118.20 · **-1.1%**, ready to buy at 117–119, expires 11/11

**Market**
• SPY (SPDR S&P 500 ETF) $735.00 · **-0.6%**

**👉 Action:** pitch MSFT (Microsoft) tranche 1 on the close?
"""


@pytest.mark.parametrize("sample", [SAMPLE_STATE_CHANGE, SAMPLE_ZONE_ENTRY], ids=["state-change", "zone-entry"])
def test_bottom_watch_sample_alerts_pass_format_check(sample):
    fc = _load("format_check")
    res = fc.check(sample)
    assert res["ok"], res["failures"]


def test_bottom_watch_message_section_teaches_no_flagged_word():
    need("prompts/bottom-watch.md")
    fc = _load("format_check")
    t = BOTTOM_PROMPT.read_text(encoding="utf-8")
    msg = t[t.index("MESSAGE (only"):t.index("DELIVERY")]
    # the PLAIN ENGLISH line lists the banned words on purpose; every other MESSAGE line must be clean
    bad = [ln for ln in msg.splitlines() if "PLAIN ENGLISH ONLY" not in ln and _flagged(fc, ln)]
    assert bad == []
    assert "PLAIN ENGLISH ONLY" in msg
