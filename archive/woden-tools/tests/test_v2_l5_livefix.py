"""v2 lane L5: live fix at send (woden_data.livefix + send_checked.py --live-fix). Offline: quotes are fixtures."""
import importlib.util
import json
import os
import pathlib
import subprocess
import sys

import pytest

from woden_data import livefix as lf

SCRIPTS = pathlib.Path(os.environ.get(
    "WODEN_SCRIPTS", r"C:/Users/you/AppData/Local/hermes/profiles/woden/scripts"))
SRC = pathlib.Path(__file__).resolve().parents[1] / "src"
need_scripts = pytest.mark.skipif(not (SCRIPTS / "send_checked.py").exists(), reason="woden scripts folder not present")

# the 11/23 07:55 message ("still SELLING" on a +4.7% day), as sent
STILL_SELLING = """**☀️ Morning · 07:55 AM CT**
**Down market · still SELLING, futures attempt a bounce after chips' worst week since 2001**

**Market**
Futures point to a strong gap up led by chips, but SPY sits 5.9% under its 200-day and QQQ 10.9% under. This is a relief attempt, pending the close; VIX is still above VIX3M, so fear has not cleared.
• SPY (SPDR S&P 500 ETF) pre-market $714.19 · **+3.5%** vs Friday $689.81
• QQQ (Invesco QQQ) pre-market $640.76 · **+5.3%**; NVDA (NVIDIA) $151.17 · **+20.4%**
• VIX $31.41 · **+10.4%** vs Friday VIX3M 30.9: still inverted
• GDP and core PCE (0.3% expected) Wed 7:30 AM CT; Thursday closed

**Account**
We hold only GameStop, so the account rides GME, not the chip swing.
• Account $4,954.56 · **+0.0%** · options 11.7% of account (cap 20%)
• GME (GameStop) 20 shares · bid/ask $27.11/$27.20 · **+5.1%** vs cost
• GME Jan 15 '27 $30 calls x4 · last $1.45 · **-8.5%** vs cost

**Ready & Radar**
Nothing is ready to buy or sell.
• VRT (Vertiv Holdings): 2 screens · unusual options, puts · bearish flow
"""


def item(sym, last, pct, prev, status="CLOSING", ext=None, t=1795395599):
    all_ = {"lastTrade": last, "changeClosePercentage": pct, "previousClose": prev}
    if ext:
        all_["ExtendedHourQuoteDetail"] = ext
    return {"symbol": sym, "quoteStatus": status, "dateTimeUTC": t, "All": all_}


# E*TRADE close of 11/23 (values read from `woden-etrade quotes` on 11/23 23:13 CT)
ITEMS = [item("SPY", 722.29, 4.71, 689.81), item("QQQ", 651.03, 7.0, 608.45), item("NVDA", 165.05, 31.48, 125.53),
         item("VIX", 26.62, -25.83, 35.89, t=1795468501)]  # 11/23 14:55 CT
# Yahoo ^VIX daily bars as `woden-data bars ^VIX` gave them on 11/23
VIX_BARS = [{"date": "2026-11-19", "close": 28.44}, {"date": "2026-11-20", "close": 35.89}, {"date": "2026-11-23", "close": 26.62}]


@pytest.fixture(autouse=True)
def bars_seam(tmp_path, monkeypatch):
    f = tmp_path / "bars.json"
    f.write_text(json.dumps({"^VIX": VIX_BARS}), encoding="utf-8")
    monkeypatch.setenv("WODEN_LIVEFIX_BARS_FILE", str(f))
    return f


QUOTES = {i["symbol"]: lf.parse_quote(i) for i in ITEMS}
REPLY = {"ok": True, "command": "quotes", "data": {"quotes": ITEMS}}


# --- claims ----------------------------------------------------------------------------------------------------

def test_claims_skip_prose_option_and_cost_numbers():
    got = {(c.sym, c.price and c.price[3], c.pct and c.pct[3]) for c in lf.find_claims(STILL_SELLING)}
    assert ("SPY", "$714.19", "**+3.5%**") in got
    assert ("VIX", "$31.41", "**+10.4%**") in got
    syms = {s for s, _, _ in got}
    # "QQQ 10.9% under", GDP, the GME bid/ask line, the option line and the account line are not claims
    assert not ({"GDP", "GME", "VRT"} & syms)
    assert ("QQQ", None, "10.9%") not in got
    assert all(not (p is None and q == "**+0.0%**") for _, p, q in got)


# --- replace and mark -------------------------------------------------------------------------------------------

def test_stale_numbers_replaced_and_marked_live():
    res = lf.fix_text(STILL_SELLING, quotes=QUOTES)
    assert "SPY (SPDR S&P 500 ETF) $722.29 · **+4.7%** (live) vs Friday $689.81" in res.text  # label "pre-market" dropped
    assert "QQQ (Invesco QQQ) $651.03 · **+7.0%** (live); NVDA (NVIDIA) $165.05 · **+31.5%** (live)" in res.text
    assert "VIX $26.62 · **-25.8%** (live) vs Friday VIX3M" in res.text
    assert "$714.19" not in res.text and "pre-market" not in res.text
    # untouched: prose %, option lines, cost %, the account line
    for keep in ("QQQ 10.9% under", "bid/ask $27.11/$27.20 · **+5.1%** vs cost", "last $1.45 · **-8.5%** vs cost",
                 "Account $4,954.56 · **+0.0%**"):
        assert keep in res.text
    assert len(res.fixes) == 8 and res.changed


def test_fresh_numbers_are_left_alone():
    text = STILL_SELLING.replace("$714.19 · **+3.5%**", "$722.46 · **+4.7%**")
    res = lf.fix_text(text, quotes=QUOTES)
    spy = next(ln for ln in res.text.splitlines() if "SPDR" in ln)
    assert "$722.46 · **+4.7%** vs Friday" in spy and "(live)" not in spy


def test_vix_level_and_percent_are_replaced_from_the_bars():
    res = lf.fix_text(STILL_SELLING, quotes=QUOTES)
    assert "• VIX $26.62 · **-25.8%** (live) vs Friday VIX3M 30.9" in res.text
    assert "+10.4%" not in res.text
    assert res.priors["VIX"] == {"date": "2026-11-20", "close": 35.89, "source": "yahoo_chart ^VIX daily bars"}


def test_vix_prior_close_missing_or_old_gives_missing(bars_seam):
    for bars in ([], [{"date": "2026-11-10", "close": 20.0}], [{"date": "2026-11-23", "close": 26.62}]):
        bars_seam.write_text(json.dumps({"^VIX": bars}), encoding="utf-8")
        res = lf.fix_text(STILL_SELLING, quotes=QUOTES)
        assert "• VIX $26.62 · **MISSING** (live) vs Friday VIX3M" in res.text, bars
        assert "+10.4%" not in res.text and res.priors["VIX"] is None


def test_no_negative_zero_and_pct_format():
    assert lf._fmt_pct(-0.02, "**-1.2%**") == "**0.0%**"
    assert lf._fmt_pct(4.71, "**+3.5%**") == "**+4.7%**"
    assert lf._fmt_pct(-3.46, "-1.0%") == "-3.5%"
    assert lf._fmt_price(1234.5, "$1,100.00") == "$1,234.50"


# --- the tape line ----------------------------------------------------------------------------------------------

def test_still_selling_text_gets_spy_up_line():
    res = lf.fix_text(STILL_SELLING, quotes=QUOTES)
    assert res.tape_line.startswith("SPY UP 4.7% today at $722.29 (live,")
    lines = res.text.split("\n")
    assert lines[1].startswith("**Down market") and lines[2] == "" and lines[3] == res.tape_line and lines[4] == ""


def test_tape_line_only_when_text_and_tape_disagree():
    agree = STILL_SELLING.replace("still SELLING", "strong bounce").replace("futures attempt a bounce", "buyers added")
    assert lf.fix_text(agree, quotes=QUOTES).tape_line is None
    past = STILL_SELLING.replace("still SELLING", "one strong up close after the selling")
    assert lf.fix_text(past, quotes=QUOTES).tape_line is None  # "after the selling" is the past
    down = {"SPY": lf.parse_quote(item("SPY", 690.0, -2.5, 707.7))}
    rally = STILL_SELLING.replace("still SELLING", "big rally")
    assert lf.fix_text(rally, quotes=down).tape_line.startswith("SPY DOWN 2.5% today")


def test_tape_line_not_repeated_and_small_moves_ignored():
    once = lf.fix_text(STILL_SELLING, quotes=QUOTES).text
    assert lf.fix_text(once, quotes=QUOTES).text.count("SPY UP 4.7%") == 1
    flat = {"SPY": lf.parse_quote(item("SPY", 690.5, 0.1, 689.81))}
    assert lf.fix_text(STILL_SELLING, quotes=flat).tape_line is None


# --- never refuse, never raise ----------------------------------------------------------------------------------

def test_no_quotes_sends_the_text_unchanged():
    res = lf.fix_text(STILL_SELLING, fetch=lambda syms, t: ({}, "quote pull timed out after 25s"))
    assert res.text == STILL_SELLING and not res.changed and res.note.startswith("quote pull timed out")
    assert "SPY" in res.missing


def test_a_crash_in_the_fix_returns_the_original():
    def boom(syms, t):
        raise RuntimeError("x")
    res = lf.fix_text(STILL_SELLING, fetch=boom)
    assert res.text == STILL_SELLING and not res.changed and res.note.startswith("fix skipped")


def test_extended_session_uses_the_extended_price():
    ext = {"lastPrice": 714.5, "percentChange": 3.6, "quoteStatus": "EH_BEFORE_OPEN", "timeOfLastTrade": 1795395599}
    q = lf.parse_quote(item("SPY", 689.81, 0.0, 689.81, status="EH_BEFORE_OPEN", ext=ext))
    assert q["session"] == "extended" and q["price"] == 714.5 and q["pct"] == 3.6
    assert lf.parse_quote(item("SPY", 722.29, 4.71, 689.81, ext={"lastPrice": 724.2, "quoteStatus": "EH_CLOSED"}))["price"] == 722.29


def test_fetch_reads_the_saved_reply(tmp_path, monkeypatch):
    f = tmp_path / "q.json"
    f.write_text(json.dumps(REPLY), encoding="utf-8")
    monkeypatch.setenv("WODEN_LIVEFIX_QUOTES_FILE", str(f))
    got, note = lf.fetch_quotes(["SPY", "VIX", "ZZZZ"])
    assert note == "" and set(got) == {"SPY", "VIX"}
    monkeypatch.setenv("WODEN_LIVEFIX_QUOTES_FILE", str(tmp_path / "missing.json"))
    assert lf.fetch_quotes(["SPY"])[1].startswith("saved quotes unreadable")


# --- send_checked --live-fix ------------------------------------------------------------------------------------

def run_send(tmp_path, text, *extra, quotes=REPLY, env_extra=None):
    msg = tmp_path / "msg.txt"
    msg.write_bytes(text.encode("utf-8"))
    sent = tmp_path / "sent.txt"
    qf = tmp_path / "q.json"
    if quotes is not None:
        qf.write_text(json.dumps(quotes), encoding="utf-8")
    env = dict(os.environ, WODEN_FORMAT_LOG=str(tmp_path / "fmt.jsonl"), WODEN_LIVEFIX_LOG=str(tmp_path / "lf.jsonl"),
               WODEN_TOOLS_SRC=str(SRC), WODEN_LIVEFIX_QUOTES_FILE=str(qf))
    env.update(env_extra or {})
    sender = [sys.executable, "-c", "import sys,pathlib;pathlib.Path(sys.argv[1]).write_bytes(sys.stdin.buffer.read())", str(sent)]
    proc = subprocess.run([sys.executable, str(SCRIPTS / "send_checked.py"), "--file", str(msg), *extra, "--", *sender],
                          capture_output=True, timeout=60, env=env)
    return proc, sent


@need_scripts
def test_send_with_live_fix_sends_the_fixed_text(tmp_path):
    proc, sent = run_send(tmp_path, STILL_SELLING, "--live-fix", "--label", "morning")
    assert proc.returncode == 0, proc.stderr
    body = sent.read_text(encoding="utf-8")
    assert "SPY UP 4.7% today at $722.29" in body and "$722.29 · **+4.7%** (live)" in body
    row = json.loads((tmp_path / "lf.jsonl").read_text(encoding="utf-8").splitlines()[-1])
    assert row["sent"] == "fixed" and row["tape_line"] and len(row["replaced"]) == 8
    assert (tmp_path / "msg.txt.livefix.txt").read_text(encoding="utf-8") == body


@need_scripts
def test_send_without_the_flag_is_unchanged(tmp_path):
    proc, sent = run_send(tmp_path, STILL_SELLING)
    assert proc.returncode == 0
    assert sent.read_text(encoding="utf-8").strip() == STILL_SELLING.strip()
    assert not (tmp_path / "lf.jsonl").exists()


@need_scripts
def test_send_still_goes_out_when_quotes_fail(tmp_path):
    proc, sent = run_send(tmp_path, STILL_SELLING, "--live-fix", quotes=None)
    assert proc.returncode == 0
    assert sent.read_text(encoding="utf-8").strip() == STILL_SELLING.strip()
    assert b"saved quotes unreadable" in proc.stderr


@need_scripts
def test_send_still_goes_out_when_livefix_cannot_load(tmp_path):
    # WODEN_TOOLS_SRC points at an empty folder; the default folder may or may not hold livefix.py (before/after merge)
    proc, sent = run_send(tmp_path, STILL_SELLING, "--live-fix", env_extra={"WODEN_TOOLS_SRC": str(tmp_path)})
    assert proc.returncode == 0
    assert sent.read_text(encoding="utf-8").strip()


@need_scripts
def test_fixed_text_that_fails_the_format_check_falls_back_to_the_original(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("send_checked_l5", SCRIPTS / "send_checked.py")
    sc = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(SCRIPTS))
    spec.loader.exec_module(sc)
    monkeypatch.setenv("WODEN_LIVEFIX_LOG", str(tmp_path / "lf.jsonl"))
    monkeypatch.setenv("WODEN_TOOLS_SRC", str(SRC))
    real = lf.fix_text

    def bad(text, **kw):
        res = real(text, quotes=QUOTES)
        res.text = res.text + "\n[hot]\n"  # a bracket tag: fails the format check
        res.changed = True
        return res
    monkeypatch.setattr(lf, "fix_text", bad)
    args = type("A", (), {"file": str(tmp_path / "m.txt"), "label": "x"})()
    body, copy = sc.live_fix(STILL_SELLING.strip() + "\n", args)
    assert body == STILL_SELLING.strip() + "\n" and copy is None
    row = json.loads((tmp_path / "lf.jsonl").read_text(encoding="utf-8").splitlines()[-1])
    assert row["sent"] == "original" and "bracket_tag" in row["note"]


@need_scripts
def test_fixed_11_23_text_passes_the_format_check():
    sys.path.insert(0, str(SCRIPTS))
    import format_check
    res = lf.fix_text(STILL_SELLING, quotes=QUOTES)
    assert format_check.check(STILL_SELLING)["ok"]
    got = format_check.check(res.text, False)
    assert got["ok"], got["failures"]


def test_ct_clock_fallback_follows_us_dst(monkeypatch):
    import builtins
    real_import = builtins.__import__

    def no_zoneinfo(name, *a, **k):
        if name == "zoneinfo":
            raise ImportError("no tzdata")
        return real_import(name, *a, **k)
    monkeypatch.setattr(builtins, "__import__", no_zoneinfo)
    assert lf._now_ct().utcoffset().total_seconds() in (-5 * 3600, -6 * 3600)  # runs, and returns a US central offset
