"""fC: plain-English rule in format_check.py, and proof that every sender path to Mauricio runs it. Offline, fake sends.

Senders to Mauricio (jobs.json read-only, 2026-11-09):
  send_checked.py  <- overview-0755, overview-1200, overview-1700, bottom-watch, weekly  (full format_check)
  job_health.py --alert (job_health_alert.py, cron deliver telegram)                    (format_check via guard_text)
  earnings_recap.py (earnings-pre / earnings-post, direct `hermes send`)                (full check via guard_text, earnfmt 11/10)
Not wired here (hand-off, see the lane report): governance_audit.py one-liner (lane fB), cron jobs that deliver the
agent reply straight to Telegram (jobs.json only).
"""
import importlib.util
import json
import os
import pathlib
import re
import subprocess
import sys

import pytest

SCRIPTS = pathlib.Path(os.environ.get(
    "WODEN_SCRIPTS", r"C:/Users/you/AppData/Local/hermes/profiles/woden/scripts"))
FIX = pathlib.Path(__file__).parent / "fixtures" / "fC"
if not (SCRIPTS / "format_check.py").exists():
    pytest.skip("woden scripts folder not present", allow_module_level=True)

sys.path.insert(0, str(SCRIPTS))
_spec = importlib.util.spec_from_file_location("format_check", SCRIPTS / "format_check.py")
fc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fc)


def t(name):
    return (FIX / name).read_text(encoding="utf-8")


def pe(text):
    """plain_english failure reasons of a whole-message check."""
    return [f["reason"] for f in fc.check(text)["failures"] if f["rule"] == "plain_english"]


def msg(*bullets):
    return "**🕛 Midday · 12:00 PM CT**\n**DEFEND · test**\n\n**Section**\n" + "\n".join("• " + b for b in bullets) + "\n"


# --- the 5 jargon words from 11/09
@pytest.mark.parametrize("bullet,word", [
    ("MCHP (Microchip Technology): 1 ARMED · now $61.13 · **+4.8%**", "ARMED"),
    ("MCHP (Microchip Technology): SHORT · touch 64.5-66.5 · now $61.13 · **+4.8%**", "touch"),
    ("IRTC (iRhythm Holdings): 2 angles · unusual volume", "2 angles"),
    ("BLIND: 0 rows — squeeze", "BLIND"),
    ("Cash hold MEM-0012 ends 11/10 15:00 CT", "MEM-0012"),
])
def test_each_jargon_word_from_1109_fails_and_names_the_word(bullet, word):
    reasons = pe(msg(bullet))
    assert any(f'"{word}"' in r for r in reasons), reasons
    assert all("instead" in r for r in reasons)  # each failure carries a plain word to use


def test_blind_line_also_fails_on_rows_with_a_plain_suggestion():
    reasons = pe(msg("BLIND: 0 rows — squeeze"))
    assert any('"0 rows"' in r and "results" in r for r in reasons)
    assert any('"BLIND"' in r and "no data from" in r for r in reasons)


def test_suggestions_match_the_brief():
    assert "ready to buy at" in pe(msg("1 ARMED name"))[0]
    assert "reached" in pe(msg("touch 64.5"))[0]
    assert "screens" in pe(msg("3 angles flagged it"))[0]


# --- the whole word table: every row fails on a sample and names itself
SAMPLES = {
    "ARMED": "1 ARMED name", "ACT_NOW": "status ACT_NOW", "BLIND": "BLIND: x",
    "touch": "touch 64.5", "angles": "3 angles", "rows": "0 rows", "MEM-n": "MEM-0012", "R1/R2/R3": "R2 finished",
    "scout": "NVDA scouted today", "prescreen": "the prescreen passed", "JSON": "the verdict JSON is ready",
    "schema": "schema check ok", "delegate": "a delegate ran", "cron": "the cron job failed",
    "job id": "job id 4197b7b1dfcb", "session id": "session id abc", "validate_report": "validate_report passed",
    "gate_pitch / gate_order": "gate_order refused", "OUT folder": "see the OUT folder",
    ".py file": "ran scan.py",
}


def test_sample_table_covers_every_jargon_row():
    labels = {w for w, _, _ in fc.JARGON}
    assert labels == set(SAMPLES), labels ^ set(SAMPLES)


@pytest.mark.parametrize("label,sample", sorted(SAMPLES.items()))
def test_every_word_in_the_table_fails(label, sample):
    probs = fc.plain_english_problems(sample)
    assert any(f"({label})" in p["reason"] for p in probs), probs
    assert any(f["rule"] == "plain_english" for f in fc.check(msg(sample))["failures"])


# --- no false hits on normal words
@pytest.mark.parametrize("ok", [
    "Keep in touch with the broker", "touch base at 15:00 CT", "He touched the stove", "a sharp angle on the chart",
    "front row seats", "the armed forces report", "a blind spot in the chart", "Armed forces day",
    "SPY (SPDR S&P 500 ETF) closed near the highs", "ready to buy at 64.5-66.5",
    "reached the zone 64.5-66.5", "3 screens flagged it", "no data from: squeeze", "Cash hold ends 11/10 15:00 CT",
    "R&D spending +3%", "ARM Holdings (ARM) $140.10 · **+1.2%**", "a deep dive on CPI",
])
def test_normal_words_do_not_fail(ok):
    assert fc.plain_english_problems(ok) == [], ok


def test_title_case_armed_heading_fails_but_armed_forces_passes():
    assert fc.plain_english_problems("**Armed & Radar**")
    assert fc.plain_english_problems("**Armed (cont.)**")
    assert fc.plain_english_problems("**Armed**")
    assert not fc.plain_english_problems("The Armed forces rally")


def test_clean_message_passes():
    assert fc.check(msg("SPY (SPDR S&P 500 ETF) $752.53 · **+2.3%**"))["ok"]


def test_switch_off_for_internal_callers():
    assert fc.check(msg("1 ARMED name"), plain_english=False)["ok"]
    assert not fc.check(msg("1 ARMED name"))["ok"]


def test_cron_output_file_is_checked_on_its_response_only():
    body = "# Cron Job: x\n\nprompt text with scout and cron\n\n## Response\n\n" + t("midday_1109_clean.txt")
    assert fc.check(body)["ok"]


# --- item 6 proof: the real 11/09 texts
def test_real_midday_text_fails_naming_the_jargon():
    r = pe(t("midday_1109.txt"))
    text = "\n".join(r)
    for word in ("BLIND", "touch", "2 angles", "0 rows"):
        assert f'"{word}"' in text, text


def test_real_eod_text_fails_naming_the_jargon():
    text = "\n".join(pe(t("eod_1109.txt")))
    assert "(ARMED)" in text  # the heading "Armed & Radar" and the bullet "1 ARMED" are the same word
    for word in ("BLIND", "touch", "3 angles", "0 rows", "MEM-0012", "scouted"):
        assert f'"{word}"' in text, text


@pytest.mark.parametrize("name", ["midday_1109_clean.txt", "eod_1109_clean.txt"])
def test_cleaned_texts_pass_the_whole_check(name):
    r = fc.check(t(name))
    assert r["ok"], r["failures"]


# --- one test per sender path: the check runs on it (fake send, nothing is sent)
SENDER = [sys.executable, "-c",
          "import sys,pathlib;pathlib.Path(sys.argv[1]).write_bytes(sys.stdin.buffer.read())"]


def run_send_checked(tmp_path, text, label):
    f = tmp_path / "msg.txt"
    f.write_bytes(text.encode("utf-8"))
    sent, log = tmp_path / "sent.txt", tmp_path / "gov" / "format-log.jsonl"
    p = subprocess.run(
        [sys.executable, "-I", str(SCRIPTS / "send_checked.py"), "--file", str(f), "--label", label, "--", *SENDER, str(sent)],
        capture_output=True, text=True, encoding="utf-8", timeout=60, env=dict(os.environ, WODEN_FORMAT_LOG=str(log)))
    return p, sent, log


@pytest.mark.parametrize("label", ["overview-0755", "overview-1200", "overview-1700", "bottom-watch", "weekly"])
def test_send_checked_senders_block_jargon_and_pass_clean(tmp_path, label):
    """These 5 jobs send through send_checked.py --label <label> (jobs.json SEND STEP). Same code path for all."""
    p, sent, log = run_send_checked(tmp_path, t("eod_1109.txt"), label)
    assert p.returncode == 1 and not sent.exists()
    assert "[plain_english]" in p.stdout and "ARMED" in p.stdout
    row = json.loads(log.read_text(encoding="utf-8").splitlines()[-1])
    assert row["label"] == label and any("plain_english" in f for f in row["failures"])
    p, sent, _ = run_send_checked(tmp_path, t("eod_1109_clean.txt"), label)
    assert p.returncode == 0 and sent.read_text(encoding="utf-8").strip() == t("eod_1109_clean.txt").strip()


def test_jobs_json_overview_send_steps_use_send_checked():
    """Read-only look at the live jobs.json: the 5 message jobs still deliver through send_checked.py."""
    jobs = pathlib.Path(SCRIPTS).parent / "cron" / "jobs.json"
    if not jobs.exists():
        pytest.skip("jobs.json not found")
    data = json.loads(jobs.read_text(encoding="utf-8"))
    data = data["jobs"] if isinstance(data, dict) else data
    by = {j["name"]: j for j in data}
    for name in ("woden-overview-0755", "woden-overview-1200", "woden-overview-1700", "woden-bottom-watch", "woden-weekly"):
        if name in by and by[name].get("enabled"):
            assert "send_checked.py" in by[name]["prompt"], name


def test_jobs_json_every_enabled_telegram_job_is_known():
    """A new enabled job that delivers to Telegram must be added here with its check, or the test fails."""
    jobs = pathlib.Path(SCRIPTS).parent / "cron" / "jobs.json"
    if not jobs.exists():
        pytest.skip("jobs.json not found")
    data = json.loads(jobs.read_text(encoding="utf-8"))
    data = data["jobs"] if isinstance(data, dict) else data
    known = {
        "woden-job-health": "job_health_alert.py: checked in-process (guard_text)",
        "woden-overnight-build": "agent reply to Telegram: jobs.json only (BM hand-off); window 11/09 00:00-07:59 only",
        # earnfmt 11/10: no_agent jobs, Hermes sends stdout; each script runs the full format_check before it prints
        "woden-earnings-pre": "earnings_recap.py --print: emit_checked (full check, blocked = [SILENT])",
        "woden-earnings-post": "earnings_recap.py --print: emit_checked (full check, blocked = [SILENT])",
        "woden-earnings-week": "ew_calendar.py: emit_checked (full check, blocked = [SILENT])",
        # v2 L11 (bot-master 11/24): no_agent jobs, Hermes sends stdout
        "woden-news-watch": "news_watch.py: guard_text(layout=False) on each alert; problems logged, never block (design 6.2)",
        "woden-token-watch": "etrade_keepalive.py: fixed status lines (token state), no free text",
    }
    live = {j["name"] for j in data if j.get("enabled") and j.get("deliver") == "telegram"}
    assert live <= set(known), f"new Telegram sender without a plain-English check: {sorted(live - set(known))}"


def _load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _cron(tmp_path, reason_out):
    sys.path.insert(0, str(pathlib.Path(__file__).parent))
    import test_job_health as tj  # reuse its fixture cron builder
    c = tj.Cron(tmp_path)
    tj.healthy(c)
    err = "Script exited with code 2" if reason_out is None else reason_out
    c.run("badpath00001", "11-04", status="failed", error=err)
    c.run("badpath00001", "11-05", status="failed", error=err)
    return c, tj


def test_job_health_alert_is_checked_and_jargon_reason_is_dropped(tmp_path):
    """job_health_alert.py (deliver telegram, no send_checked step): a failure reason with internal words does not
    reach the printed alert; the alert is still printed (never dropped); the block is logged."""
    c, tj = _cron(tmp_path, "empty result: 0 rows from the scout in the cron run")
    try:
        log = tmp_path / "fmt.jsonl"
        os.environ["WODEN_FORMAT_LOG"] = str(log)
        a, _ = tj.run_jh(c, "--alert")
    finally:
        os.environ.pop("WODEN_FORMAT_LOG", None)
        c.db.close()
    assert a.returncode == 0
    assert "woden-bad-path-test: 2 failed runs in a row" in a.stdout
    assert not fc.plain_english_problems(a.stdout), a.stdout
    assert "0 rows" not in a.stdout and "scout" not in a.stdout
    rows = [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()]
    assert rows and rows[0]["label"] == "job-health-alert" and any("plain_english" in f for f in rows[0]["failures"])


def test_job_health_alert_with_a_plain_reason_is_unchanged(tmp_path):
    c, tj = _cron(tmp_path, None)
    try:
        log = tmp_path / "fmt.jsonl"
        os.environ["WODEN_FORMAT_LOG"] = str(log)
        a, _ = tj.run_jh(c, "--alert", "--quiet")
    finally:
        os.environ.pop("WODEN_FORMAT_LOG", None)
        c.db.close()
    assert "exit 2" in a.stdout and fc.check(a.stdout)["ok"] and not log.exists()


def test_job_health_fixed_fallback_line_passes_the_check():
    jh = _load("job_health")
    res = {"woden-x": {"status": "fail", "streak": 3, "reason": "cron scout 0 rows"}}
    out = jh.checked_alert(res, "04:58 PM CT")
    assert out.startswith("**🚨 Job failure") and "woden-x: 3 failed runs in a row" in out
    assert "cron" not in out and fc.check(out)["ok"], out


def test_earnings_recap_blocks_jargon_before_the_send(tmp_path, monkeypatch):
    """earnings_recap.py sends direct (`hermes ... send -t telegram`): deliver() checks first."""
    monkeypatch.setenv("WODEN_FORMAT_LOG", str(tmp_path / "fmt.jsonl"))
    er = _load("earnings_recap")
    calls = []
    monkeypatch.setattr(er.subprocess, "run", lambda *a, **k: calls.append(a) or None)
    head = "**⏰ Earnings pre-market · 8:20 AM CT**\n\n**Tue Nov 10 · before the open**\n"  # v1 text since earnfmt 11/10
    bad = head + "• Nvidia (NVDA) · **+2.0%** to $180.00 · 2 angles"
    assert er.deliver(bad, "pre") is False and calls == []
    good = head + "• Nvidia (NVDA) · **+2.0%** to $180.00 · you hold it"
    assert er.deliver(good, "pre") is True and len(calls) == 1 and calls[0][0][-1] == good
    row = json.loads((tmp_path / "fmt.jsonl").read_text(encoding="utf-8").splitlines()[-1])
    assert row["label"] == "earnings-recap-pre"


def test_guard_text_layout_flag(tmp_path, monkeypatch):
    monkeypatch.setenv("WODEN_FORMAT_LOG", str(tmp_path / "fmt.jsonl"))
    sc = _load("send_checked")
    plain = "Earnings today\n- NVDA (Nvidia) +2.0% to $180.00"
    assert sc.guard_text(plain, "x", layout=False) == []  # no layout rules in plain mode
    assert sc.guard_text(plain, "x", layout=True)  # the same text fails the layout rules
    assert sc.guard_text("1 ARMED name", "x", layout=False)


# --- the prompts: the plain-English line is in, the old jargon templates are out
PROMPTS = ["prompts/overview-0755.md", "prompts/overview-1200.md", "prompts/overview-1700.md", "prompts/weekly.md",
           "research_prompt.md"]


@pytest.mark.parametrize("rel", PROMPTS)
def test_message_prompts_carry_the_plain_english_line(rel):
    p = SCRIPTS / rel
    if not p.exists():
        pytest.skip(f"{p} not found")
    s = p.read_text(encoding="utf-8")
    assert "PLAIN ENGLISH" in s and "plain_english" in s
    for w in ("ARMED", "touch", "angles", "BLIND", "MEM-"):
        assert w in s.split("PLAIN ENGLISH", 1)[1][:900], (rel, w)


@pytest.mark.parametrize("rel", PROMPTS[:4])
def test_message_templates_no_longer_print_the_old_words(rel):
    p = SCRIPTS / rel
    if not p.exists():
        pytest.skip(f"{p} not found")
    s = p.read_text(encoding="utf-8")
    for old in ("BLIND: 0 rows", "N angles ·", "**Armed & Radar**", "<trigger.type> <level or zone>", "`MEM-0008", "`MEM-0001"):
        assert old not in s, (rel, old)
