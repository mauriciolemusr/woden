"""Lane hC (acceptance r3 D1/D4/D5/D6): prompt text rules. Offline; reads the Woden prompt files."""
import re

from _woden_scripts import need


def _t(name):
    return need(name).read_text(encoding="utf-8")


def test_research_prompt_vehicle_check_armed_to_watch():
    t = _t("research_prompt.md")
    assert "scripts/vehicle_check.py" in t
    for flag in ("--sym", "--right", "--strike", "--expiry", "--qty", "--trigger-price", "--json"):
        assert flag in t, flag
    assert "armed_ok" in t and "WATCH, NOT ARMED" in t
    assert "limit_cap = cap_now" in t and "planned_entry" in t
    assert "zone mid" in t  # trigger price for a zone trigger
    # schema stays unchanged: WATCH is written as NO with a WATCH reason
    assert "no_reason 'WATCH:" in t


def test_research_prompt_prints_both_spreads():
    t = _t("research_prompt.md")
    assert "spread at mid X%" in t
    assert "spread at planned entry Y%" in t
    assert "spread_pct_entry" in t and "spread_pct_mid" in t


def test_critic_trigger_writeback_rule_in_r3_and_critic_brief():
    r = _t("research_prompt.md")
    assert "TRIGGER WRITE-BACK" in r
    assert "INTO the verdict JSON" in r
    assert "validate_report.py ticker OUT/<SYM>.md" in r
    assert "close_below" in r and "64.04" in r
    c = _t("critic_brief.md")
    assert "TRIGGER ADJUST" in c
    assert '"field":"trigger"' in c and "not_before" in c


def test_overview_prompts_list_every_armed_name():
    for n in ("overview-0755.md", "overview-1200.md", "overview-1700.md"):
        t = _t("prompts/" + n)
        assert "ARMED LIST" in t, n
        assert "every ARMED name" in t, n
        assert "Never drop an ARMED name" in t, n
        assert re.search(r"LONG\|SHORT .{0,60}not before HH:MM CT", t), n
        assert "research/dryrun" in t and "never research/dryrun" in t, n


def test_overview_armed_section_fits_message_standard():
    for n in ("overview-0755.md", "overview-1200.md", "overview-1700.md"):
        t = _t("prompts/" + n)
        assert "Ready & Radar" in t, n  # fC: plain English heading
        assert "3 sections" in t and "10 bullets" in t, n


def test_hard_switch_and_no_type_list_unchanged():
    t = _t("research_prompt.md")
    assert "HERMES OUTPUT_SCHEMA SWITCH = OFF" in t
    assert "NEVER pass output_schema to delegate_task" in t
