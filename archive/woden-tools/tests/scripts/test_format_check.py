"""format_check.py: message standard v1 checks. Offline, no model."""
import importlib.util
import json
import os
import pathlib
import subprocess
import sys

import pytest

SCRIPTS = pathlib.Path(os.environ.get(
    "WODEN_SCRIPTS", r"C:/Users/you/AppData/Local/hermes/profiles/woden/scripts"))
FIX = pathlib.Path(__file__).parent / "fixtures"
if not (SCRIPTS / "format_check.py").exists():
    pytest.skip("woden scripts folder not present", allow_module_level=True)

_spec = importlib.util.spec_from_file_location("format_check", SCRIPTS / "format_check.py")
fc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fc)

GOOD = (FIX / "good_midday.txt").read_text(encoding="utf-8")


def rules(text):
    return [f["rule"] for f in fc.check(text)["failures"]]


def test_good_message_passes():
    r = fc.check(GOOD)
    assert r["ok"] and not r["no_change"]
    assert r["stats"] == {"sections": 3, "bullets": 5, "status_line": True}


def test_silent_alone_passes_and_means_send_nothing():
    r = fc.check("[SILENT]\n")
    assert r["ok"] and r["silent"]
    assert not fc.check(GOOD)["silent"]


def test_silent_with_other_text_is_not_silent():
    r = fc.check("[SILENT]\nsomething")
    assert not r["ok"] and not r["silent"]


@pytest.mark.parametrize("msg", ["NO_CHANGE", "NO_CHANGE\n", "no_change", "No Change", "no change"])
def test_whole_message_no_change_fails(msg):
    r = fc.check(msg)
    assert not r["ok"] and not r["silent"]
    assert [f["rule"] for f in r["failures"]] == ["no_change"]


@pytest.mark.parametrize("bullet", ["• NO_CHANGE on the watch list since 10:20 CT", "• no change in VIX",
                                    "• No Change today"])
def test_no_change_inside_a_message_fails(bullet):
    text = GOOD.replace("• ", bullet + "\n• ", 1)
    assert "no_change" in rules(text)
    assert "no_change" not in rules(GOOD)
    assert "no_change" in rules(GOOD + "\nNO_CHANGE\n")


def test_title_must_be_bold_tagged_with_ct_time():
    assert "title" in rules(GOOD.replace("**🕛 Midday · 12:00 PM CT**", "Midday 12:00 PM CT"))
    assert "title" in rules(GOOD.replace("🕛 ", ""))  # no tag emoji
    assert "title" in rules(GOOD.replace("12:00 PM CT", "noon"))  # no time
    assert fc.check(GOOD.replace("12:00 PM CT", "12:00 CT"))["ok"]  # 24h form is fine


def test_sun_emoji_with_variation_selector_is_accepted():
    assert fc.check(GOOD.replace("🕛", "☀\ufe0f").replace("12:00 PM", "7:55 AM"))["ok"]


def test_status_line_is_optional():
    assert fc.check(GOOD.replace("**Down market · bounce day, thesis holding**\n", ""))["ok"]


def test_dash_bullets_are_accepted():
    assert fc.check(GOOD.replace("• ", "- "))["ok"]


def test_too_many_sections_fail():
    assert "sections" in rules(GOOD + "\n**More**\n• one thing\n")


def test_more_than_four_bullets_in_a_section_fail():
    five = "**🚨 Alert · 1:00 PM CT**\n\n**Section**\n" + "".join(f"• fact {i}\n" for i in range(5))
    assert "bullets" in rules(five)


def test_more_than_ten_bullets_total_fail():
    body = "**🚨 Alert · 1:00 PM CT**\n\n"
    for s in range(3):
        body += f"**S{s}**\n" + "".join(f"• fact {s}{i}\n" for i in range(4)) + "\n"
    r = fc.check(body)  # 12 bullets, 3 sections of 4
    assert [f["rule"] for f in r["failures"]] == ["bullets"]
    assert "12 bullets" in r["failures"][0]["reason"]


def test_bullet_before_any_heading_fails():
    assert "section" in rules("**🚨 Alert · 1:00 PM CT**\n\n• lone bullet\n")


def test_paragraph_over_two_lines_fails():
    assert "paragraph" in rules(GOOD + "\nline one\nline two\nline three\n")
    assert "paragraph" not in rules(GOOD + "\nline one\nline two\n")


@pytest.mark.parametrize("phrase", ["Cronjob Response", "job_id: 1", "To stop or manage this job",
                                    "No play has passed yet"])
def test_footer_text_fails(phrase):
    assert "footer" in rules(GOOD + f"\n{phrase}\n")


def test_price_without_percent_fails_and_with_percent_passes():
    r = fc.check(GOOD.replace(" · **+0.4%**", ""))
    assert not r["ok"] and r["failures"][0]["rule"] == "price"
    assert "SPY" in r["failures"][0]["reason"]
    assert "price" in rules(GOOD.replace("VIX 25.3 · **-10.1%**", "VIX 25.3"))  # ticker + decimal


def test_option_strike_is_not_a_price():
    assert fc.check(GOOD.replace("$25C", "$25 calls"))["ok"]


def test_eastern_time_fails():
    assert "time" in rules(GOOD.replace("(MT Newswires)", "(MT Newswires, 9:30 ET)"))
    assert "time" in rules(GOOD.replace("(MT Newswires)", "at 10:00 EST"))


def test_real_old_cron_output_fails_on_its_response_only():
    r = fc.check((FIX / "cron_midday_old_format.md").read_text(encoding="utf-8"))
    assert {"title", "section", "footer"} <= {f["rule"] for f in r["failures"]}


def test_cli_exit_codes_stdin_json_and_send_guard():
    def run(*a, inp):
        return subprocess.run([sys.executable, str(SCRIPTS / "format_check.py"), *a],
                              input=inp.encode(), capture_output=True, timeout=30)

    ok = run(inp=GOOD)
    assert ok.returncode == 0 and ok.stdout.decode().strip() == "PASS"
    bad = run("--json", inp=GOOD.replace(" · **+0.4%**", ""))
    assert bad.returncode == 1 and json.loads(bad.stdout)["failures"][0]["rule"] == "price"
    guard = run("--send-guard", inp="no title\n")
    assert guard.returncode == 1 and guard.stdout.decode().startswith("[title]")
    assert run("--send-guard", inp=GOOD).stdout == b""
    assert run("--send-guard", inp="[SILENT]").stdout.decode().strip() == "[SILENT]"
    assert run("--send-guard", inp="[SILENT]").returncode == 0
    nc = run("--send-guard", inp="NO_CHANGE")
    assert nc.returncode == 1 and nc.stdout.decode().startswith("[no_change]")
    assert run(inp="[SILENT]").returncode == 0
    assert run(inp="NO_CHANGE").returncode == 1
