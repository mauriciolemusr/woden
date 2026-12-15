"""Y4 build_brief.py + A14 hand-offs + 07:55 Expiring-today bullet. Offline scratch root, no network, no model."""
import datetime as dt
import json
import sqlite3
import subprocess
import sys
import zoneinfo

import pytest

from _woden_scripts import need

NOW = "2026-11-06T10:00"
DAY = "2026-11-06"


def item(id_, kind, scope, date=None, event=None, effect=("watch",), text="t", status="active", **kw):
    d = {"id": id_, "kind": kind, "scope": {"type": scope[0], "value": scope[1]}, "text": text, "quote": "q", "effect": list(effect),
         "created": "2026-11-01", "expires": {"date": date, "event": event}, "status": status, "superseded_by": None}
    d.update(kw)
    return d


def jwrite(p, obj):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj), encoding="utf-8")


@pytest.fixture
def root(tmp_path):
    need("build_brief.py")
    st = tmp_path / "workspace" / "state"
    jwrite(st / "portfolio_state.json", {
        "asOf": "2026-11-06T09:30:00-06:00", "accountId": "****1744", "accountValue": 2781.21, "newOptionsAllowed": False,
        "options": {"pct": 34.3, "capPct": 20.0}, "stock": {"pct": 0.0},
        "cash": {"balance": 300.0, "cushionUsd": 250.0, "cushionOk": True}, "cashLike": {"marketValue": 1497.21},
        "slots": [{"name": "GME", "weightPct": 0.0, "targetPct": 17.98}]})
    jwrite(st / "portfolio_plan.json", {"asOf": "2026-11-05", "options_cap_pct": 20, "cash_cushion": 250, "monthly_deposit_min": 200,
                                        "slots": [{"name": "GME", "target_usd": 500}]})
    jwrite(st / "job_health.json", {"generated_at": "2026-11-06T09:45:00-06:00", "line": "Jobs: 25/26 ok - FAIL: x (x4)",
                                    "extras": [{"name": "budget", "text": "Budget: all within targets"}]})
    jwrite(st / "calendar.json", {"asOf": "2026-11-06T09:00:00-06:00", "events": []})
    jwrite(st / "rule_switches.json", {"_comment": "x", "A1": {"on": False}, "V1": {"on": False}})
    jwrite(st / "geass_handoffs.json", {"items": [{"id": "news", "what": "news tools", "eta_ct": "2026-11-06 18:00", "status": "running"}]})
    jwrite(st / "memory-register.json", {"schema": "woden-memory-register.v1", "meta": {"updated_at": "2026-11-06T09:00:00-06:00"}, "items": [
        item("MEM-0001", "rule", ("area", "options"), text="calls and puts for now"),
        item("MEM-0007", "hold", ("ticker", "GME"), date="2026-11-12", effect=("no_new_pitch",)),
        item("MEM-0011", "theme", ("theme", "fake-bounce monitor"), date=DAY, effect=("watch", "ask_on_expiry"))], "history": []})
    jwrite(tmp_path / "workspace" / "regime" / "regime-latest.json", {
        "asOf": "2026-11-06T09:50:00-06:00", "stance": "DEFEND", "stanceScore": -5.3, "label": "risk-off", "bias": "puts favored",
        "stanceReason": "score -5.3 reason text"})
    (tmp_path / "workspace" / "actions").mkdir(parents=True, exist_ok=True)
    (tmp_path / "workspace" / "actions" / f"{DAY}.md").write_text(
        "- [x] 09:00 | done thing\n- [ ] 08:00 | already past thing\n- [ ] 14:45 | close check\n- [ ] 14:45 | close check\n", encoding="utf-8")
    (tmp_path / "fleet" / "notes").mkdir(parents=True)
    (tmp_path / "fleet" / "decisions-woden-digest.md").write_text("2026-11-06 12:16 | full rebuild go | text\n", encoding="utf-8")
    (tmp_path / "fleet" / "notes" / "woden.md").write_text("- note\n", encoding="utf-8")
    return tmp_path


def run(root, *args, now=NOW):
    p = subprocess.run([sys.executable, "-I", str(need("build_brief.py")), "--root", str(root), "--now", now, *args],
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    return p.returncode, p.stdout, p.stderr


def test_full_brief_sections_order_and_limit(root):
    rc, out, _ = run(root)
    assert rc == 0 and "brief.md written" in out
    text = (root / "workspace/state/brief.md").read_text(encoding="utf-8")
    heads = [ln for ln in text.splitlines() if ln.startswith("## ")]
    assert [h.split(" (")[0] for h in heads] == [
        "## Stance", "## Portfolio", "## Strategy", "## Active pauses/holds", "## Active themes", "## Expired today",
        "## Due next 7 days", "## Job health", "## Geass hand-offs", "## Tokens", "## Rule switches"]
    assert text.startswith("# Woden brief · 2026-11-06 10:00 CT")
    assert len(text.splitlines()) <= 60
    assert "bottom state: no tool yet (T6)" in text and "options 34.3% vs 20% cap (OVER)" in text
    assert "Jobs: 25/26 ok - FAIL: x (x4)" in text and "Rule switches: all OFF" in text
    assert not list((root / "workspace/state").glob(".brief.*"))  # atomic write left no temp file


def test_print_writes_no_file(root):
    rc, out, _ = run(root, "--print")
    assert rc == 0 and out.startswith("# Woden brief") and not (root / "workspace/state/brief.md").exists()


def test_missing_and_stale_inputs_are_named(root):
    (root / "workspace/state/portfolio_state.json").unlink()
    jwrite(root / "workspace/state/job_health.json", {"generated_at": "2026-11-04T09:00:00-06:00", "line": "Jobs: old"})
    rc, out, _ = run(root, "--print")
    assert rc == 0
    assert "portfolio MISSING" in out and "jobs 2d STALE" in out
    assert "portfolio_state: MISSING" in out and "Budget: not in job_health.json" in out


def test_expiring_today_moves_from_active_to_expired_after_1500(root):
    _, before, _ = run(root, "--print", now="2026-11-06T14:00")
    act = before.split("## Active themes")[1].split("## Expired today")[0]
    exp = before.split("## Expired today")[1].split("## Due")[0]
    assert "MEM-0011" in act and "0d (today)" in act and "MEM-0011" not in exp
    _, after, _ = run(root, "--print", now="2026-11-06T15:30")
    act = after.split("## Active themes")[1].split("## Expired today")[0]
    exp = after.split("## Expired today")[1].split("## Due")[0]
    assert "MEM-0011" in exp and "MEM-0011" not in act


def test_history_item_ended_today_shows_expired(root):
    reg = json.loads((root / "workspace/state/memory-register.json").read_text())
    reg["history"].append(item("MEM-0002", "pause", ("ticker", "BE"), date=DAY, status="expired",
                               ended_at="2026-11-06T07:20:00-06:00", ended_reason="date 2026-11-06"))
    jwrite(root / "workspace/state/memory-register.json", reg)
    _, out, _ = run(root, "--print")
    assert "MEM-0002" in out.split("## Expired today")[1].split("## Due")[0]


def test_due_items_unchecked_deduped_cut_and_earlier_skipped(root):
    long = "x" * 200
    (root / "workspace/actions" / "2026-11-08.md").write_text("".join(f"- [ ] 09:{i:02d} | {long}\n" for i in range(12)), encoding="utf-8")
    _, out, _ = run(root, "--print")
    sec = out.split("## Due next 7 days (unchecked)")[1].split("## Job health")[0].strip().splitlines()
    assert sec.count("11-06 14:45 close check") == 1  # duplicate line shown once
    assert not any("done thing" in s or "already past thing" in s for s in sec)  # checked / earlier today
    assert "(1 unchecked items earlier today not shown)" in sec
    assert "(+3 more)" in sec and sum(1 for s in sec if s.startswith("11-0")) == 10
    assert all(len(s) <= 110 for s in sec)


def test_handoff_overdue_and_done_hidden(root):
    jwrite(root / "workspace/state/geass_handoffs.json", {"items": [
        {"id": "news", "what": "n", "eta_ct": "2026-11-06 09:00", "status": "running"},
        {"id": "fix2", "what": "f", "eta_ct": "2026-11-06 09:00", "status": "done"},
        {"id": "brief", "what": "b", "eta_ct": "2026-11-06 18:00", "status": "running"}]})
    _, out, _ = run(root, "--print")
    sec = out.split("## Geass hand-offs")[1].split("## Tokens")[0]
    assert "OVERDUE news" in sec and "fix2" not in sec and "OVERDUE brief" not in sec and "brief |" in sec


def test_trim_lower_sections_first_and_exit_codes(root):
    (root / "workspace/actions" / "2026-11-08.md").write_text("".join(f"- [ ] 09:{i:02d} | t{i}\n" for i in range(12)), encoding="utf-8")
    rc, out, _ = run(root, "--print", "--max-lines", "34")
    assert rc == 0 and len(out.splitlines()) <= 34 and "(trimmed to fit 34 lines: Due next 7 days" in out
    assert "## Stance" in out and "## Active pauses/holds" in out  # high-value sections stay
    rc, _, err = run(root, "--print", "--max-lines", "10")
    assert rc == 1 and "> 10 after trimming" in err
    assert subprocess.run([sys.executable, "-I", str(need("build_brief.py")), "--root", str(root / "nope")],
                          capture_output=True).returncode == 2


def test_rule_switches_on_and_missing_file(root):
    jwrite(root / "workspace/state/rule_switches.json", {"A1": {"on": True}, "V1": {"on": False}, "S2": {"on": True}})
    assert "Rule switches: ON: A1, S2" in run(root, "--print")[1]
    (root / "workspace/state/rule_switches.json").unlink()
    assert "file missing (all OFF by default)" in run(root, "--print")[1]


def test_tokens_from_state_db(root):
    db = sqlite3.connect(root / "state.db")
    db.execute("create table sessions (id text, source text)")
    db.execute("create table messages (session_id text, role text, active int, token_count int, timestamp real)")
    db.execute("insert into sessions values ('s1','telegram')")
    t = dt.datetime(2026, 11, 5, 12, 0, tzinfo=zoneinfo.ZoneInfo("America/Chicago")).timestamp()
    for v in (100, 300, 900):
        db.execute("insert into messages values ('s1','assistant',1,?,?)", (v, t))
    db.commit()
    db.close()
    assert "3 calls, tokens/call median 300, max 900" in run(root, "--print")[1]
    db = sqlite3.connect(root / "state.db")
    db.execute("update messages set token_count = null")
    db.commit()
    db.close()
    assert "tokens: n/a (field not in state.db)" in run(root, "--print")[1]


def test_overview_bullet_filled_empty_and_switch(root):
    rc, out, _ = run(root, "--overview-bullet")
    assert rc == 0 and out.startswith("• **Expiring today:** ") and "fake-bounce monitor theme ends 15:00 CT (keep or close?)" in out
    assert out.count("\n") == 1  # one line
    reg = json.loads((root / "workspace/state/memory-register.json").read_text())
    reg["items"] = [i for i in reg["items"] if i["id"] != "MEM-0011"]
    jwrite(root / "workspace/state/memory-register.json", reg)
    reg["history"].append(item("MEM-0004", "hold", ("global", "rules"), date=DAY, status="revoked", ended_at="2026-11-06T07:20:00-06:00"))
    jwrite(root / "workspace/state/memory-register.json", reg)
    assert run(root, "--overview-bullet") == (0, "", "")  # nothing expires today (a revoked item is not expiring): print nothing
    reg["items"].append(item("MEM-0011", "theme", ("theme", "m"), date=DAY))
    jwrite(root / "workspace/state/memory-register.json", reg)
    jwrite(root / "workspace/state/rule_switches.json", {"expiring_today_bullet": {"on": False}})
    assert run(root, "--overview-bullet")[1] == ""


def test_overview_bullet_passes_format_check(root):
    out = run(root, "--overview-bullet")[1].strip()
    msg = "**☀️ Morning · 07:55 AM CT**\n**Down market · test**\n\n**Memory**\n" + out + "\n"
    p = subprocess.run([sys.executable, "-I", str(need("format_check.py"))], input=msg, capture_output=True, text=True, encoding="utf-8")
    assert p.returncode == 0, p.stdout + p.stderr
