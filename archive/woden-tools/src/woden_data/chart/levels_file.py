"""Writer and reader of `state/watch_levels.json` (the levels file of contracts.md).

Owner: lane L7. Users: L3b (watch sweep), L3 (tape-watch), L8 (scan).

Shape (v1, fixed by the main):
    {"v": 1, "asOf": ISO, "source": "woden-data chart",
     "symbols": {SYM: {"support": [..], "resistance": [..], "gaps": [{"lo": x, "hi": y}],
                       "trend": "up|down|flat", "stretch": float, "strength_rank": int,
                       "cut": float|null, "target": float|null}}}

Additive keys (readers may ignore them): per symbol `asOf` (date of the last bar),
`ref` (reference prices of design 2.3), `atr`, `weekly_trend`; top level `universe`.
A missing number is the word "MISSING" in a `ref` field, never 0. `cut` and `target` of a
held name belong to Woden: a rewrite keeps the old values and never invents new ones.
"""

import json
import os
from pathlib import Path

VERSION = 1
SOURCE = "woden-data chart"
ENV_FILE = "WODEN_LEVELS_FILE"
DEFAULT_FILE = Path("C:/Users/you/AppData/Local/hermes/profiles/woden/workspace/state/watch_levels.json")
TRENDS = ("up", "down", "flat")
REQUIRED = ("support", "resistance", "gaps", "trend", "stretch", "strength_rank", "cut", "target")


def levels_path() -> Path:
    override = os.environ.get(ENV_FILE)
    return Path(override) if override else DEFAULT_FILE


def validate(doc: dict) -> list[str]:
    """Return the list of contract violations (empty = the file follows the contract)."""
    problems = []
    if doc.get("v") != VERSION:
        problems.append("v must be 1")
    if not isinstance(doc.get("asOf"), str):
        problems.append("asOf must be an ISO text")
    if doc.get("source") != SOURCE:
        problems.append(f"source must be {SOURCE!r}")
    symbols = doc.get("symbols")
    if not isinstance(symbols, dict):
        return problems + ["symbols must be an object"]
    for name, entry in symbols.items():
        for key in REQUIRED:
            if key not in entry:
                problems.append(f"{name}: missing {key}")
        if entry.get("trend") not in TRENDS:
            problems.append(f"{name}: trend must be up|down|flat")
        for side in ("support", "resistance"):
            if not all(isinstance(p, (int, float)) for p in entry.get(side, [])):
                problems.append(f"{name}: {side} must be numbers")
        for gap in entry.get("gaps", []):
            if set(gap) != {"lo", "hi"} or gap["lo"] > gap["hi"]:
                problems.append(f"{name}: gap must be {{lo, hi}} with lo <= hi")
        if not isinstance(entry.get("strength_rank"), int) or isinstance(entry.get("strength_rank"), bool):
            problems.append(f"{name}: strength_rank must be an integer")
        for key in ("cut", "target"):
            value = entry.get(key)
            if value is not None and not isinstance(value, (int, float)):
                problems.append(f"{name}: {key} must be a number or null")
    return problems


def read(path: Path | None = None) -> dict | None:
    """The file as a dict, or None when it is missing or not valid JSON."""
    try:
        return json.loads((path or levels_path()).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def merge_held(entries: dict, old: dict | None) -> None:
    """Keep `cut` and `target` of the old file for each symbol (they are Woden's, not the chart's)."""
    if not old:
        return
    for name, entry in entries.items():
        previous = (old.get("symbols") or {}).get(name) or {}
        for key in ("cut", "target"):
            if entry.get(key) is None and isinstance(previous.get(key), (int, float)):
                entry[key] = previous[key]


def write(doc: dict, path: Path | None = None) -> Path:
    """Check the contract, then write the file atomically (tmp + rename)."""
    problems = validate(doc)
    if problems:
        raise ValueError("levels file breaks the contract: " + "; ".join(problems[:5]))
    target = path or levels_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_text(json.dumps(doc, indent=1, ensure_ascii=False, sort_keys=False) + "\n", encoding="utf-8")
    os.replace(tmp, target)
    return target


def build(as_of: str, symbols: dict, universe: int | None = None) -> dict:
    doc = {"v": VERSION, "asOf": as_of, "source": SOURCE, "symbols": symbols}
    if universe is not None:
        doc["universe"] = universe
    return doc
