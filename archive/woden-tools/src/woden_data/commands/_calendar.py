"""Helpers for `econ-calendar`, `ipo-watch` and `calendar`: the watch file, the Woden workspace paths,
and the append-only writer for `actions/<date>.md`.

The actions writer follows three rules:
1. Append only. It never rewrites, edits or deletes a line that is already there.
2. The first time it touches a file in a day it copies the file to `<name>.bak-<YYYY-MM-DD>`.
3. A line carries `<!-- cal:EVENT_ID -->` at its end. An event id found in ANY actions file is never added again.
"""

import json
import re
import shutil
from datetime import date
from pathlib import Path

from ..errors import UsageError

DEFAULT_WORKSPACE = "C:/Users/you/AppData/Local/hermes/profiles/woden/workspace"
WATCH_FILE = "ipo_watch.json"
CALENDAR_FILE = "calendar.json"

DEFAULT_WATCH = [
    {"name": "Anthropic", "key": "ANT", "cik": 2130357},
    {"name": "Anduril", "key": "ANDURIL"},
]
_WATCH_NOTE = (
    "Companies the IPO watch looks for in EDGAR (S-1, S-1/A, F-1, F-1/A, 424B4) and the Nasdaq IPO calendar. "
    "name = text the filer name must hold; key = prefix of the event id; cik = optional (enables the submissions backup)."
)
_ID_COMMENT = re.compile(r"<!--\s*cal:([A-Za-z0-9_.\-/]+)\s*-->")
_KEY_OK = re.compile(r"^[A-Z0-9]{1,12}$")


def paths(workspace: str | None) -> dict[str, Path]:
    root = Path(workspace or DEFAULT_WORKSPACE)
    return {"root": root, "state": root / "state", "actions": root / "actions"}


def watch_entry(raw) -> dict:
    if isinstance(raw, str):
        raw = {"name": raw}
    if not isinstance(raw, dict) or not isinstance(raw.get("name"), str) or not raw["name"].strip():
        raise UsageError("watch file: each entry needs a name")
    name = raw["name"].strip()
    key = str(raw.get("key") or re.sub(r"[^A-Za-z0-9]", "", name).upper()[:8])
    if not _KEY_OK.match(key):
        raise UsageError(f"watch file: key {key!r} must be 1 to 12 letters or digits")
    cik = raw.get("cik")
    if cik is not None:
        try:
            cik = int(cik)
        except (TypeError, ValueError):
            raise UsageError("watch file: cik must be a number") from None
    return {"name": name, "key": key, "cik": cik}


def load_watch(state_dir: Path, create: bool = True) -> tuple[list[dict], bool]:
    """Return (watch entries, created). A missing file is created with the default two companies."""
    path = state_dir / WATCH_FILE
    if not path.exists():
        if create:
            state_dir.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"_note": _WATCH_NOTE, "watch": DEFAULT_WATCH}, indent=1) + "\n", encoding="utf-8")
        return [watch_entry(e) for e in DEFAULT_WATCH], create
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        raise UsageError(f"watch file {path.name} is not valid JSON") from None
    items = data.get("watch") if isinstance(data, dict) else data
    if not isinstance(items, list) or not items:
        raise UsageError(f"watch file {path.name} needs a non-empty list of companies")
    return [watch_entry(e) for e in items], False


def form_key(form: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "", form).upper()


# ---- actions files --------------------------------------------------------------------


def existing_ids(actions_dir: Path) -> set[str]:
    """Every event id already written in any actions file."""
    found: set[str] = set()
    if not actions_dir.is_dir():
        return found
    for path in actions_dir.glob("*.md"):
        try:
            found.update(_ID_COMMENT.findall(path.read_text(encoding="utf-8-sig", errors="replace")))
        except OSError:
            continue
    return found


def make_line(time_ct: str, text: str, event_id: str) -> str:
    clean = " ".join(text.replace("<!--", "").replace("-->", "").split())
    return f"- [ ] {time_ct} | {clean} <!-- cal:{event_id} -->"


def plan_actions(items: list[dict], actions_dir: Path) -> dict[str, list[dict]]:
    """Group the lines that are not in any actions file yet by file date. Each item: event_id, action_date, action_time, text."""
    seen = existing_ids(actions_dir)
    plan: dict[str, list[dict]] = {}
    for item in sorted(items, key=lambda i: (i["action_date"], i["action_time"], i["event_id"])):
        if item["event_id"] in seen:
            continue
        seen.add(item["event_id"])
        plan.setdefault(item["action_date"], []).append(
            {"event_id": item["event_id"], "line": make_line(item["action_time"], item["text"], item["event_id"])}
        )
    return plan


def append_actions(actions_dir: Path, plan: dict[str, list[dict]], today: date) -> tuple[list[dict], list[str]]:
    """Append the planned lines. Return (added [{file, line, event_id}], backups made)."""
    actions_dir.mkdir(parents=True, exist_ok=True)
    added: list[dict] = []
    backups: list[str] = []
    for day, entries in plan.items():
        path = actions_dir / f"{day}.md"
        eol = "\n"
        prefix = ""
        if path.exists():
            backup = path.with_name(f"{path.name}.bak-{today.isoformat()}")
            if not backup.exists():
                shutil.copy2(path, backup)
                backups.append(backup.name)
            raw = path.read_bytes()
            if b"\r\n" in raw:
                eol = "\r\n"
            if raw and not raw.endswith(b"\n"):
                prefix = eol  # end the last line; its text is not changed
        body = prefix + "".join(e["line"] + eol for e in entries)
        with open(path, "ab") as handle:
            handle.write(body.encode("utf-8"))
        added.extend({"file": path.name, "line": e["line"], "event_id": e["event_id"]} for e in entries)
    return added, backups
