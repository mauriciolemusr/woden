"""earnfmt: the 3 earnings messages (pre, post, Friday week preview) render in message standard v1 and pass
format_check. Offline: fake quotes, fake send, temp workspace. Nothing is sent."""
import datetime as dt
import importlib.util
import json
import os
import pathlib
import sys

import pytest

SCRIPTS = pathlib.Path(os.environ.get(
    "WODEN_SCRIPTS", r"C:/Users/you/AppData/Local/hermes/profiles/woden/scripts"))
if not (SCRIPTS / "earn_fmt.py").exists():
    pytest.skip("woden scripts folder not present", allow_module_level=True)

sys.path.insert(0, str(SCRIPTS))
import earn_fmt as ef  # noqa: E402
import format_check as fc  # noqa: E402

NOW = dt.datetime(2026, 11, 10, 16, 35)  # Tue 4:35 PM CT
NAMES = {"GME": "GameStop", "NVDA": "Nvidia", "CRWV": "CoreWeave"}


def load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def item(sym, pct, sess="AMC", date="2026-11-10", hot=False, px=10.0):
    return dict(sym=sym, sess=sess, date=date, pct=pct, px=px, hot=hot)


def ok(text, label="earnings-recap-post"):
    res = fc.check(text, label=label)
    assert res["ok"], res["failures"]
    return text


# --- names
def test_name_and_ticker_and_fallback_is_ticker():
    assert ef.label("GME", NAMES) == "GameStop (GME)"
    assert ef.label("ZZZZ", NAMES) == "ZZZZ (ZZZZ)"  # no name: the ticker, never blank
    assert ef.label("ZZZZ", None) == "ZZZZ (ZZZZ)"
    assert ef.clean_name("Petróleo Brasileiro S.A. - Petrobras") == "Petróleo Brasileiro"
    assert ef.clean_name("The TJX Companies, Inc.") == "TJX" and ef.clean_name(None) == ""


def test_name_cache_is_built_from_the_weekly_files(tmp_path):
    wk = tmp_path / "earnings"
    wk.mkdir()
    (wk / "week-2026-11-09.json").write_text(json.dumps(
        {"names": [{"symbol": "CRWV", "company": "CoreWeave, Inc."}, {"symbol": "NU", "company": "Nu Holdings Ltd."}]}))
    names = ef.load_names(str(tmp_path))
    assert names["CRWV"] == "CoreWeave" and names["NU"] == "Nu Holdings" and names["GME"] == "GameStop"
    assert json.loads((tmp_path / "state" / "ticker_names.json").read_text())["CRWV"] == "CoreWeave"


# --- % moves
def test_percent_is_signed_and_zero_never_prints_a_minus():
    assert ef.fmt_pct(3.24) == "**+3.2%**" and ef.fmt_pct(-1.46) == "**-1.5%**"
    for tiny in (-0.04, -0.0, 0.0, 0.04):
        assert ef.fmt_pct(tiny) == "**0.0%**"
    text = ef.render_recap("post", [item("GME", -0.01)], NOW, NAMES)
    assert "-0.0%" not in text and "0.0%" in ok(text)


# --- post / pre recap
def test_post_recap_is_v1_groups_by_day_and_says_before_after_in_words():
    items = [item("NVDA", 4.0, "AMC"), item("GME", -1.5, "BMO", hot=True), item("CRWV", 2.2, "AMC")]
    text = ok(ef.render_recap("post", items, NOW, NAMES, held={"GME"}))
    lines = text.splitlines()
    assert lines[0] == "**⏰ Earnings results · 4:35 PM CT**"
    assert lines.index("**Tue Nov 10 · before the open**") < lines.index("**Tue Nov 10 · after the close**")
    assert "• GameStop (GME) · **-1.5%** to $10.00 · you hold it" in lines
    assert "[" not in text and "BMO" not in text and "AMC" not in text


def test_pre_recap_has_one_section_per_day_and_session():
    items = [item("NVDA", 1.0, "AMC", "2026-11-09"), item("CRWV", 2.0, "BMO", "2026-11-10")]
    text = ok(ef.render_recap("pre", items, NOW.replace(hour=8, minute=20), NAMES), "earnings-recap-pre")
    heads = [ln for ln in text.splitlines() if ln.startswith("**") and "·" in ln and "CT" not in ln]
    assert heads == ["**Mon Nov 9 · after the close**", "**Tue Nov 10 · before the open**"]
    assert text.startswith("**⏰ Earnings pre-market · 8:20 AM CT**")


def test_recap_stays_inside_the_v1_limits_and_says_plus_n_more():
    items = [item(f"T{c}", float(i + 1), "BMO") for i, c in enumerate("ABCDEFG")]
    items += [item(f"U{c}", float(i + 1), "AMC") for i, c in enumerate("ABCDEF")]
    text = ok(ef.render_recap("post", items, NOW, {}))
    assert sum(ln.startswith("• ") for ln in text.splitlines()) == 8  # 4 + 4
    assert "+5 more reported" in text


def test_empty_recap_is_still_a_v1_message():
    ok(ef.render_recap("post", [], NOW, NAMES))


# --- Friday week preview
def week(days):
    names = []
    for d, sess, sym, rank in days:
        names.append(dict(symbol=sym, company=sym.title() + " Inc.", date=d, time=sess, mustResearch=True,
                          anticipatedRank=rank, mcap=1e10, watchlist=False))
    return {"names": names}


def test_week_preview_groups_by_day_in_at_most_3_sections():
    days = [(f"2026-11-{16 + i}", "BMO" if i % 2 else "AMC", f"X{c}", i + 1) for i, c in enumerate("ABCDE")]
    text = ok(ef.render_week(week(days), dt.datetime(2026, 11, 13, 17, 0)), "earnings-week")
    heads = [ln for ln in text.splitlines() if ln.startswith("**") and "CT" not in ln]
    assert len(heads) == 3 and heads[0] == "**Mon Nov 16 – Tue Nov 17**" and heads[2] == "**Fri Nov 20**"
    assert text.startswith("**⏰ Earnings next week · 5:00 PM CT**")
    assert "• Xa Inc" not in text and "Xa (XA)" in text  # legal suffix cut, Name (TICKER)
    assert "• Mon after the close" not in text and "Mon after the close" in text  # multi-day section names the day


def test_week_preview_is_cut_to_the_limits_and_unknown_time_says_so():
    many = [("2026-11-16", "unknown" if i == 0 else "BMO", f"Q{i}", None) for i in range(9)]
    text = ok(ef.render_week(week(many), dt.datetime(2026, 11, 13, 17, 0)), "earnings-week")
    assert sum(ln.startswith("• ") for ln in text.splitlines()) == 4 and "+5 more big names report that week" in text
    assert "time not set" in ef.render_week(week([("2026-11-16", "DURING", "Z", None)]), NOW)


# --- the 3 senders: render + check + (fake) send
def test_earnings_recap_build_and_deliver_pass_the_full_check(tmp_path, monkeypatch):
    monkeypatch.setenv("WODEN_FORMAT_LOG", str(tmp_path / "fmt.jsonl"))
    er = load("earnings_recap")
    rows = [dict(date="2026-11-10", sess="AMC", sym="CRWV", name="CoreWeave", cap=27.0, hot=True)]
    msg = er.build("post", NOW, rows, lambda s: (50.0, 49.0, 50.5), held=set(), names=NAMES)
    assert "• CoreWeave (CRWV) · **+1.0%** to $50.50" in ok(msg)
    sent = []
    monkeypatch.setattr(er.subprocess, "run", lambda *a, **k: sent.append(a))
    assert er.deliver(msg, "post") is True and sent and sent[0][0][-1] == msg


def test_earnings_recap_blocks_the_old_text_and_logs_it(tmp_path, monkeypatch):
    monkeypatch.setenv("WODEN_FORMAT_LOG", str(tmp_path / "fmt.jsonl"))
    er = load("earnings_recap")
    sent = []
    monkeypatch.setattr(er.subprocess, "run", lambda *a, **k: sent.append(a))
    old = (pathlib.Path(__file__).parent / "fixtures" / "earnfmt" / "old_post.txt").read_text(encoding="utf-8")
    assert er.deliver(old, "post") is False and sent == []
    row = json.loads((tmp_path / "fmt.jsonl").read_text(encoding="utf-8").splitlines()[-1])
    assert row["label"] == "earnings-recap-post" and any("negative_zero" in f for f in row["failures"])


def test_recap_cron_path_prints_the_checked_message_or_silent(tmp_path, monkeypatch, capsys):
    """earnings_recap_pre/post.py run `earnings_recap.py <mode> --print`; Hermes sends stdout. Blocked = [SILENT]."""
    monkeypatch.setenv("WODEN_FORMAT_LOG", str(tmp_path / "fmt.jsonl"))
    er = load("earnings_recap")
    good = ef.render_recap("post", [item("GME", 3.2, hot=True)], NOW, NAMES)
    assert er.emit_checked(good, "post") is True and capsys.readouterr().out.startswith("**⏰ Earnings results")
    assert er.emit_checked("Earnings today (post)\n- GME (GameStop) -0.0% to $24.10 [hot]", "post") is False
    assert capsys.readouterr().out.strip() == "[SILENT]"


def test_week_sender_prints_the_checked_message_or_silent(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("WODEN_FORMAT_LOG", str(tmp_path / "fmt.jsonl"))
    monkeypatch.setattr(sys, "argv", ["ew_calendar.py"])
    ew = load("ew_calendar")
    good = ef.render_week(week([("2026-11-16", "AMC", "Q", 1)]), NOW)
    assert ew.emit_checked(good) is True and capsys.readouterr().out.startswith("**⏰ Earnings next week")
    assert ew.emit_checked("EW CALENDAR 2026-11-06 06:01 PM CT (48s)\n- week 2026-11-02: 105 names") is False
    assert capsys.readouterr().out.strip() == "[SILENT]"  # blocked: Hermes sends nothing
    assert "earnings-week" in (tmp_path / "fmt.jsonl").read_text(encoding="utf-8")
    assert ew.emit_checked(None) is False
