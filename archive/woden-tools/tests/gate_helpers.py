"""Shared setup for the order-gate tests (gate_pitch, validate_research, gate_order).

The scripts live outside this repo (Woden profile). The tests copy the REAL scripts into a scratch
root and run them there with `--root`, so the real code is tested and nothing in the profile changes.
No E*TRADE call: `gov_common.stock_quote` and `option_quote` are replaced with fakes. Nothing is
ever previewed, placed or cancelled: every gate_order run uses --dry-run --no-preview.
"""
import importlib.util
import json
import os
import shutil
import sys
import time
from pathlib import Path

SCRIPTS = Path("C:/Users/you/AppData/Local/hermes/profiles/woden/scripts")
FIXTURES = Path(__file__).parent / "fixtures" / "gate"
NEEDED = ("gate_pitch.py", "gate_order.py", "validate_research.py", "gov_common.py", "topdown_common.py")


def available() -> bool:
    return all((SCRIPTS / n).is_file() for n in NEEDED)


def load(name: str):
    sys.path.insert(0, str(SCRIPTS))
    spec = importlib.util.spec_from_file_location(name + "_under_test", SCRIPTS / (name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def make_root(tmp_path: Path, stance="SELECTIVE", sectors=None) -> Path:
    root = tmp_path / "woden"
    (root / "scripts").mkdir(parents=True)
    for n in ("validate_research.py", "topdown_common.py"):
        shutil.copy(SCRIPTS / n, root / "scripts" / n)
    (root / "workspace" / "governance").mkdir(parents=True)
    (root / "workspace" / "regime").mkdir(parents=True)
    (root / "fleet").mkdir()
    (root / "workspace" / "regime" / "regime-latest.json").write_text(
        json.dumps({"asOf": "2026-11-06 07:50 CT", "stance": stance, "sectorMap": sectors or {"XLY": "LEADING", "XLP": "LEADING", "XLE": "LEADING"}}))
    return root


def put_research(root: Path, g, sym: str, text: str, review: str | None = None) -> Path:
    folder = root / "workspace" / "research" / "daily" / g.current_session_day().isoformat()
    folder.mkdir(parents=True, exist_ok=True)
    f = folder / f"{sym}.md"
    f.write_text(text, encoding="utf-8")
    now = time.time()
    os.utime(f, (now - 120, now - 120))
    if review is not None:
        r = folder / f"{sym}-review.md"
        r.write_text(review, encoding="utf-8")
        os.utime(r, (now - 60, now - 60))
    return f


def approve(root: Path, g, sym: str, quote="yes buy it", at="09:00") -> None:
    day = g.now().date().isoformat()
    with open(root / "fleet" / "decisions.md", "a", encoding="utf-8") as f:
        f.write(f'- {day} {at} | {sym} | Owner: "{quote}" | Meaning: approved\n')


def log_lines(root: Path) -> list[dict]:
    p = root / "workspace" / "governance" / "gate-log.jsonl"
    return [json.loads(x) for x in p.read_text().splitlines()] if p.is_file() else []


def fake_quote(bid, ask, age=1.0):
    return ({"All": {"bid": bid, "ask": ask, "lastTrade": (bid + ask) / 2}, "dateTime": "t"}, age, None)
