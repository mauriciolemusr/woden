"""memory_register.py: hard properties (pause needs expiry, ban needs an absolute), expiry to history, seed, lock."""
import importlib.util
import json
import os
import pathlib
import time

import pytest

SCRIPTS = pathlib.Path(os.environ.get(
    "WODEN_SCRIPTS", r"C:/Users/you/AppData/Local/hermes/profiles/woden/scripts"))
DECISIONS = pathlib.Path(r"C:/Users/you/AppData/Local/hermes/fleet/decisions.md")
if not (SCRIPTS / "memory_register.py").exists():
    pytest.skip("woden scripts folder not present", allow_module_level=True)

_spec = importlib.util.spec_from_file_location("memory_register_t", SCRIPTS / "memory_register.py")
mr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mr)

NOW = "2026-11-06T13:05"


def cli(root, *args, now=NOW):
    return mr.main(["--root", str(root), "--now", now, *args])


def add_args(kind="pause", scope="ticker:BE", date="2026-11-10", quote="we are not touching it rn"):
    a = ["add", "--kind", kind, "--scope", scope, "--text", "not touching BE rn", "--quote", quote,
         "--decision-ref", "2026-11-06 12:00", "--effect", "no_new_pitch,research_only"]
    if date:
        a += ["--expires-date", date]
    return a


def reg(root):
    return json.loads((pathlib.Path(root) / "workspace" / "state" / "memory-register.json").read_text())


def test_hard_properties_pause_needs_expiry_ban_needs_absolute_past_is_refused(tmp_path, capsys):
    assert cli(tmp_path, *add_args(date=None)) == 3                       # a pause without expires
    assert "needs expires.date" in capsys.readouterr().err
    assert cli(tmp_path, *add_args(kind="ban")) == 3                      # a ban without an absolute quote
    assert "needs an absolute" in capsys.readouterr().err
    assert cli(tmp_path, *add_args(kind="ban", quote="never touch BE again")) == 0
    assert cli(tmp_path, *add_args(date="2026-11-05")) == 3               # already past
    assert "already past" in capsys.readouterr().err
    assert cli(tmp_path, *add_args(date="2026-11-06")) == 0               # today, before the 15:00 close: allowed
    assert len(reg(tmp_path)["items"]) == 2


def test_expire_moves_date_and_event_items_to_history_and_stays_silent_after(tmp_path, capsys):
    st = tmp_path / "workspace" / "state"
    st.mkdir(parents=True)
    (st / "calendar.json").write_text(json.dumps({"events": [{"event_id": "ANDURIL_S1_0001", "date": "2026-11-10"}]}))
    assert cli(tmp_path, *add_args(date="2026-11-10")) == 0
    assert cli(tmp_path, "add", "--kind", "theme", "--scope", "theme:IPO", "--text", "anduril ipo watch", "--quote", "whenever it goes public",
               "--decision-ref", "2026-11-05 14:41", "--effect", "watch,ask_on_expiry", "--expires-event", "ANDURIL_S1_FILED") == 0
    capsys.readouterr()
    assert cli(tmp_path, "expire", now="2026-11-09T07:20") == 0 and capsys.readouterr().out == ""   # nothing due: silent
    assert cli(tmp_path, "expire", now="2026-11-10T16:45") == 0
    out = capsys.readouterr().out
    assert "EXPIRED MEM-0001" in out and "EXPIRED MEM-0002" in out and "ASK: keep or close" in out
    r = reg(tmp_path)
    assert r["items"] == [] and [h["status"] for h in r["history"]] == ["expired", "expired"]
    assert cli(tmp_path, "expire", now="2026-11-10T16:46") == 0 and capsys.readouterr().out == ""    # idempotent
    assert cli(tmp_path, "validate") == 0


def test_revoke_and_lost_item_detection(tmp_path, capsys):
    assert cli(tmp_path, *add_args()) == 0
    assert cli(tmp_path, "revoke", "MEM-0001", "--reason", "his words: no more pause") == 0
    r = reg(tmp_path)
    assert r["items"] == [] and r["history"][0]["status"] == "revoked" and r["meta"]["high_water"] == 1
    r["history"] = []                                              # a lost item (R-M8) must be detected
    (tmp_path / "workspace" / "state" / "memory-register.json").write_text(json.dumps(r))
    capsys.readouterr()
    assert cli(tmp_path, "validate") == 1 and "item count dropped" in capsys.readouterr().out


def test_seed_is_idempotent_and_matches_blueprint_2g(tmp_path, capsys):
    if DECISIONS.exists():
        (tmp_path / "fleet").mkdir()
        (tmp_path / "fleet" / "decisions.md").write_text(DECISIONS.read_text(encoding="utf-8"), encoding="utf-8")
    assert cli(tmp_path, "seed") == 0 and cli(tmp_path, "seed") == 0
    assert "nothing to add" in capsys.readouterr().out
    r = reg(tmp_path)
    hist = {h["scope"]["value"]: h["status"] for h in r["history"]}
    assert hist == {"SPCX": "expired", "BE": "expired", "rule changes": "revoked"}   # freeze revoked by "No more freeze." 11-06 11:52
    assert {i["scope"]["value"] for i in r["items"]} >= {"GME", "ANT", "risk budget"}
    assert all(i["quote"] and i["decision_ref"] for i in r["items"] + r["history"])
    assert cli(tmp_path, "validate", "--strict-quotes") == 0       # every quote is found in decisions.md (when present)


def test_lock_blocks_a_second_writer_and_a_stale_lock_is_cleared(tmp_path):
    path = str(tmp_path / "workspace" / "state" / "memory-register.json")
    with mr.locked(path):
        with pytest.raises(mr.RegisterError):
            with mr.locked(path, wait=0.3):
                pass
    lock = path + ".lock"
    open(lock, "w").write("999999")
    old = time.time() - 120
    os.utime(lock, (old, old))
    with mr.locked(path, wait=0.3):                                # stale (> 60 s): taken over
        pass
    assert not os.path.exists(lock)
