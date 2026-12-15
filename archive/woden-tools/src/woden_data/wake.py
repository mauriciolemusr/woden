"""Wake file: the one way a watcher asks Woden to look at something (v2 contract, owner lane L3).

A watcher (tape-watch, watch-sweep, news-watch) calls `write_wake(...)`. The launcher
(`launch_pending`, run by the tape-watch script) starts ONE Woden analysis per file, in its own
session. A wake file never trades, never sells, and never messages Mauricio by itself.

Folder:  <workspace>/state/wake/                one JSON file per event, written atomically
         <workspace>/state/wake/launched/       files the launcher has taken (kept for the 6 h dedupe)
File:    `<YYYYMMDDTHHMMSS>-<SYMBOL|MARKET>-<kind>.json` (CT time). The ":" of `trigger:T1` becomes "-"
         in the file name only; the `kind` field keeps the colon.
Fields:  v, ts (ISO CT), source, kind, symbol, summary, data, dedupe_key.
Dedupe:  the same `dedupe_key` inside 6 hours (pending or launched) gives no new file (returns None).

Every number in `data` carries asOf + source. A missing number is the word MISSING, never 0.

The message a wake session may send is built here too (`render_alert`, `python -m woden_data.wake alert`):
v2 alert standard, and [SILENT] when the event changes nothing we do.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

CT = ZoneInfo("America/Chicago")
VERSION = 1
DEDUPE_HOURS = 6
SOURCES = ("tape-watch", "watch-sweep", "news-watch")
KIND_RE = re.compile(r"^(cut|target|move5|shock|news|trigger:T[1-8])$")
DEFAULT_DIR = Path(r"C:\Users\you\AppData\Local\hermes\profiles\woden\workspace\state\wake")
LAUNCHED = "launched"
_NAME_TS = re.compile(r"^(\d{8}T\d{6})-")
_SYMBOL = re.compile(r"^[A-Z0-9.\-]{1,12}$")


def wake_dir(override: str | os.PathLike | None = None) -> Path:
    """The wake folder: argument, else env WODEN_WAKE_DIR, else the Woden workspace."""
    return Path(override or os.environ.get("WODEN_WAKE_DIR") or DEFAULT_DIR)


def ct_now() -> datetime:
    return datetime.now(CT)


def _as_ct(now: datetime | None) -> datetime:
    if now is None:
        return ct_now()
    return now.astimezone(CT) if now.tzinfo else now.replace(tzinfo=CT)


def _file_name(stamp: datetime, symbol: str | None, kind: str) -> str:
    return f"{stamp:%Y%m%dT%H%M%S}-{symbol or 'MARKET'}-{kind.replace(':', '-')}.json"


def _recent_files(folder: Path, since: datetime) -> list[Path]:
    """JSON files in `folder` whose name stamp is not older than `since` (cheap: no JSON read)."""
    out = []
    if not folder.is_dir():
        return out
    cut = f"{since:%Y%m%dT%H%M%S}"
    for path in folder.glob("*.json"):
        m = _NAME_TS.match(path.name)
        if m and m.group(1) >= cut:
            out.append(path)
    return out


def _seen(folder: Path, dedupe_key: str, since: datetime) -> bool:
    for sub in (folder, folder / LAUNCHED):
        for path in _recent_files(sub, since):
            try:
                if json.loads(path.read_text(encoding="utf-8")).get("dedupe_key") == dedupe_key:
                    return True
            except (OSError, ValueError):
                continue  # a half-read or odd file never blocks a new event
    return False


def write_wake(
    source: str,
    kind: str,
    symbol: str | None,
    summary: str,
    data: dict,
    dedupe_key: str,
    *,
    now: datetime | None = None,
    folder: str | os.PathLike | None = None,
) -> Path | None:
    """Write one wake file. Returns its path, or None when the same `dedupe_key` was seen within 6 h."""
    if source not in SOURCES:
        raise ValueError(f"wake source must be one of {SOURCES}, got {source!r}")
    if not KIND_RE.match(kind):
        raise ValueError(f"wake kind must be cut|target|move5|shock|news|trigger:T1..T8, got {kind!r}")
    if symbol is not None and not _SYMBOL.match(symbol):
        raise ValueError(f"bad wake symbol {symbol!r}")
    if not dedupe_key:
        raise ValueError("wake dedupe_key is required")
    if not isinstance(data, dict):
        raise ValueError("wake data must be a dict")
    stamp = _as_ct(now)
    root = wake_dir(folder)
    root.mkdir(parents=True, exist_ok=True)
    if _seen(root, dedupe_key, stamp - timedelta(hours=DEDUPE_HOURS)):
        return None
    payload = {
        "v": VERSION,
        "ts": stamp.isoformat(timespec="seconds"),
        "source": source,
        "kind": kind,
        "symbol": symbol,
        "summary": " ".join(str(summary).split()),
        "data": data,
        "dedupe_key": dedupe_key,
    }
    text = json.dumps(payload, ensure_ascii=False, indent=1, default=str)
    for n in range(1, 100):  # two events in the same second get -2, -3 ...
        name = _file_name(stamp, symbol, kind)
        if n > 1:
            name = name[:-5] + f"-{n}.json"
        final = root / name
        if final.exists() or (root / LAUNCHED / name).exists():
            continue
        tmp = root / f".{name}.{os.getpid()}.tmp"
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, final)  # atomic: a reader sees the whole file or none
        return final
    raise OSError("too many wake files in the same second")


# ---------------------------------------------------------------- launcher


def pending(folder: str | os.PathLike | None = None) -> list[Path]:
    """Wake files not yet launched, oldest first."""
    root = wake_dir(folder)
    return sorted(root.glob("*.json")) if root.is_dir() else []


def claim(path: Path) -> Path | None:
    """Move one file to `launched/`. The rename is atomic: two launchers never take the same file."""
    target_dir = path.parent / LAUNCHED
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / path.name
    try:
        os.replace(path, target)
    except OSError:
        return None  # another launcher took it first
    return target


def unclaim(path: Path) -> None:
    """Put a claimed file back (the start failed), so the next pass tries again."""
    try:
        os.replace(path, path.parent.parent / path.name)
    except OSError:
        pass


PROMPT_HEAD = (
    "WAKE EVENT from {source}. This is your own analysis session, not Mauricio's chat session.\n"
    "Event: {kind} on {symbol} at {ts}.\n"
    "Summary: {summary}\n"
    "Data (every number carries asOf + source):\n{data}\n\n"
    "Rules:\n"
    "- Analyse this event with scripts/position_manager_prompt.md (re-pull live numbers first).\n"
    "- NEVER send any broker instruction (no buy, no sale, no test run of one). NEVER sell. At a cut level the standard answer is CUT; "
    "a HOLD needs a fact that is new since entry.\n"
    "- GME is Mauricio's: give your view only; he places his own GME trades.\n"
    "- Record your own call (cut, hold, trim or add; the reason; the new cut level on a hold) with the verdict step.\n"
    "- A message to Mauricio goes out ONLY when it changes what we do. \"Hold, nothing changed\" is never a message.\n"
    "\nALERT STEP (this replaces section 6 of position_manager_prompt.md; run it every time):\n"
    "1. Write {spec} as JSON:\n"
    '   {{"changes": [...], "company": "...", "symbol": "{symbol}", "headline": "what happened, under 8 words",\n'
    '    "line": "one plain sentence: what happened and what it means for us", "bullets": ["2 to 4 short facts"],\n'
    '    "action": "the one thing to do, or null"}}\n'
    "   changes = why he must hear it now. Use only: \"call\" (a new buy, add, trim, cut or buy trigger), \"level\" "
    "(a cut or add level was hit), \"news\" (material news on a held or watchlist name). None of these = [] "
    "(the code then sends nothing).\n"
    "   For the whole market use \"symbol\": null and \"company\": \"Market\".\n"
    "   Plain words he knows. Every price has $ and % today. Name companies as Company (TICKER). Times CT. "
    "No codes or system words from this event, no field labels, no arrows.\n"
    "2. Run: {python} -I -m woden_data.wake alert --spec {spec} --out {out}\n"
    "3. Run: {python} -I {sender} --file {out} --live-fix --label pm-{symbol} -- {hermes} -p woden send --to telegram --file -\n"
    "   \"[SILENT]: nothing sent\" is a correct end. Exit 1: fix the {spec} fields named in the failure lines, run 2 and "
    "3 once more with --attempt 2. Never write or send the message text another way.\n"
)

PROFILE_HOME = "C:/Users/you/AppData/Local/hermes/profiles/woden"
VENV_PY = "C:/Users/you/Documents/dev/code/woden-tools/.venv/Scripts/python.exe"
SENDER = PROFILE_HOME + "/scripts/send_checked.py"
HERMES_SEND_EXE = "C:/Users/you/AppData/Local/hermes/hermes-agent/.hermes/bin/hermes.exe"


# ---------------------------------------------------------------- alert (v2 message standard)

SILENT = "[SILENT]"
ALERT_CHANGES = ("call", "level", "news")  # the only reasons an alert may go out (meaningful-only rule)
NO_ACTION = "No action needed"
MIN_BULLETS, MAX_BULLETS = 2, 4


def _one_line(spec: dict, key: str) -> str:
    text = " ".join(str(spec.get(key) or "").split())
    if not text:
        raise ValueError(f"alert field {key!r} is required")
    return text


def render_alert(spec: dict, *, now: datetime | None = None) -> str:
    """The one builder of a position alert. Returns the message text, or "[SILENT]" when nothing changes.

    Shape: bold title + CT time; Company (TICKER); one plain line (what happened, what it means for us);
    2 to 4 bullets; one action or "No action needed". `spec["changes"]` decides whether it is sent at all.
    """
    changes = spec.get("changes")
    if not isinstance(changes, list):
        raise ValueError('alert field "changes" is required: a list ([] = nothing changed, send nothing)')
    unknown = [c for c in changes if c not in ALERT_CHANGES]
    if unknown:
        raise ValueError(f"unknown change {unknown}; use only {list(ALERT_CHANGES)}")
    if not changes:
        return SILENT
    headline, line, company = (_one_line(spec, k).strip("* ") for k in ("headline", "line", "company"))
    symbol = str(spec.get("symbol") or "").strip().upper()
    raw = spec.get("bullets")
    bullets = [" ".join(str(b).split()).lstrip("•- ") for b in raw] if isinstance(raw, list) else []
    if not (MIN_BULLETS <= len(bullets) <= MAX_BULLETS) or not all(bullets):
        raise ValueError(f"alert needs {MIN_BULLETS} to {MAX_BULLETS} short bullets")
    action = " ".join(str(spec.get("action") or "").split()) or NO_ACTION
    at = spec.get("time")
    stamp = _as_ct(datetime.fromisoformat(str(at)) if at else now)
    clock = f"{stamp.hour % 12 or 12}:{stamp:%M %p} CT"
    name = f"{company} ({symbol})" if symbol else company
    return "\n".join(
        [f"**🚨 {headline} · {clock}**", "", f"**{name}**", line, *(f"• {b}" for b in bullets), "", f"**👉 Action:** {action}"]
    )


def main(argv: list[str] | None = None) -> int:
    """`python -m woden_data.wake alert --spec F [--out F]`: build the message (or [SILENT]). Sends nothing."""
    ap = argparse.ArgumentParser(prog="woden_data.wake")
    sub = ap.add_subparsers(dest="command", required=True)
    alert = sub.add_parser("alert", help="build a position alert from a JSON spec; prints [SILENT] when nothing changed")
    alert.add_argument("--spec", required=True)
    alert.add_argument("--out", help="also write the text to this file (give it to send_checked.py)")
    args = ap.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    out = Path(args.out) if args.out else None
    if out:
        out.unlink(missing_ok=True)  # a failed build must not leave an older message to send
    try:
        spec = json.loads(Path(args.spec).read_text(encoding="utf-8-sig"))
        if not isinstance(spec, dict):
            raise ValueError("the spec is not a JSON object")
        text = render_alert(spec)
    except (OSError, ValueError) as error:
        print(f"alert not built: {error}", file=sys.stderr)
        return 1
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text + "\n", encoding="utf-8", newline="\n")
    print(text)
    return 0


TEST_NOTE = (
    "\nTEST EVENT (data.test is true): do NOT run the position manager and do NOT message anyone. "
    "Reply with the single line `wake test received` and stop.\n"
)


def build_prompt(event: dict) -> str:
    text = PROMPT_HEAD.format(
        source=event.get("source"),
        kind=event.get("kind"),
        symbol=event.get("symbol") or "MARKET",
        ts=event.get("ts"),
        summary=event.get("summary"),
        data=json.dumps(event.get("data"), ensure_ascii=False, indent=1, default=str),
        spec=f"{PROFILE_HOME}/workspace/outbox/pm-{event.get('symbol') or 'MARKET'}.json",
        out=f"{PROFILE_HOME}/workspace/outbox/pm-{event.get('symbol') or 'MARKET'}.txt",
        python=VENV_PY,
        sender=SENDER,
        hermes=HERMES_SEND_EXE,
    )
    if isinstance(event.get("data"), dict) and event["data"].get("test"):
        text += TEST_NOTE
    return text


HERMES_EXE = "hermes"
PROFILE = "woden"
PROMPT_DIR = Path(os.environ.get("TEMP", ".")) / "woden-wake"


def hermes_command(prompt_file: Path) -> list[str]:
    """The Woden-session start command: one-shot, its own new session (no --resume, no --continue)."""
    return [HERMES_EXE, "-p", PROFILE, "chat", "--query-file", str(prompt_file), "--oneshot", "-Q"]


# Win32 process creation flags, as numbers because older Pythons lack some of the names.
_NEW_PROCESS_GROUP = 0x00000200  # the parent's Ctrl+C does not reach the child
_NO_WINDOW = 0x08000000  # a hidden console that every descendant inherits, so no terminal window opens
_BREAKAWAY_FROM_JOB = 0x01000000  # the child survives the end of the parent's job


def start_hermes(command: list[str]) -> int:
    """Start the session in the background (no wait, no window) and return its pid.

    Never start it without a console: a console program below it then opens a visible one of its own.
    """
    windows = os.name == "nt"
    flags = _NEW_PROCESS_GROUP | _NO_WINDOW if windows else 0
    breakaway = _BREAKAWAY_FROM_JOB if windows else 0
    stdio = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    try:
        proc = subprocess.Popen(command, creationflags=flags | breakaway, **stdio)
    except OSError:  # the parent's job forbids breakaway
        proc = subprocess.Popen(command, creationflags=flags, **stdio)
    return proc.pid


MAX_PARALLEL = 3  # analyses running at once; the rest stay queued in the folder (geass 11/24)
RUN_MAX_MIN = 30  # a launch older than this no longer counts as running, alive or not
RUNNING_FILE = "running.state"  # not *.json, so `pending` never sees it
_URGENT = ("cut", "target", "move5", "shock", "news")  # held-name and news events go before sweep triggers


def pid_alive(pid: int) -> bool:
    """True while the process runs. Windows: OpenProcess + GetExitCodeProcess (never a signal: no kill)."""
    if os.name == "nt":
        import ctypes

        kernel = ctypes.windll.kernel32
        handle = kernel.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            ok = kernel.GetExitCodeProcess(handle, ctypes.byref(code))
            return bool(ok) and code.value == 259  # STILL_ACTIVE
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(int(pid), 0)
    except OSError:
        return False
    return True


def running(folder: str | os.PathLike | None = None, *, now: datetime | None = None, is_alive=pid_alive) -> list[dict]:
    """Launches that still count against MAX_PARALLEL: alive and younger than RUN_MAX_MIN."""
    path = wake_dir(folder) / RUNNING_FILE
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    cutoff = _as_ct(now) - timedelta(minutes=RUN_MAX_MIN)
    out = []
    for row in rows if isinstance(rows, list) else []:
        try:
            fresh = datetime.fromisoformat(row["ts"]) >= cutoff
        except (KeyError, TypeError, ValueError):
            continue
        if fresh and is_alive(row.get("pid")):
            out.append(row)
    return out


def _save_running(folder, rows: list[dict]) -> None:
    root = wake_dir(folder)
    root.mkdir(parents=True, exist_ok=True)
    tmp = root / (RUNNING_FILE + ".tmp")
    tmp.write_text(json.dumps(rows, indent=1), encoding="utf-8")
    os.replace(tmp, root / RUNNING_FILE)


def _queue_rank(path: Path) -> tuple:
    urgent = any(path.stem.endswith("-" + kind) for kind in _URGENT)
    return (0 if urgent else 1, path.name)


def launch_pending(
    start=start_hermes,
    *,
    folder: str | os.PathLike | None = None,
    limit: int = MAX_PARALLEL,
    prompt_dir: Path | None = None,
    now: datetime | None = None,
    is_alive=pid_alive,
) -> list[dict]:
    """Start ONE Woden analysis per pending wake file, with at most `limit` analyses running at once.

    Files over the cap stay in the folder (queued) for the next pass. Held-name and news events go first,
    then sweep triggers, oldest first. `start(command) -> pid` and `is_alive(pid)` are injected so tests
    start nothing. Returns one record per file. The launcher never trades and never sends a message.
    """
    out = []
    pdir = Path(prompt_dir or PROMPT_DIR)
    active = running(folder, now=now, is_alive=is_alive)
    slots = max(0, limit - len(active))
    for path in sorted(pending(folder), key=_queue_rank)[:slots]:
        claimed = claim(path)
        if claimed is None:
            continue
        try:
            event = json.loads(claimed.read_text(encoding="utf-8"))
            pdir.mkdir(parents=True, exist_ok=True)
            prompt_file = pdir / (claimed.stem + ".prompt.txt")
            prompt_file.write_text(build_prompt(event), encoding="utf-8")
            command = hermes_command(prompt_file)
            pid = start(command)
            active.append({"pid": pid, "file": claimed.name, "ts": _as_ct(now).isoformat()})
            _save_running(folder, active)
            out.append({"file": claimed.name, "kind": event.get("kind"), "symbol": event.get("symbol"), "pid": pid, "command": command})
        except Exception as error:  # the file goes back; the next pass retries
            unclaim(claimed)
            out.append({"file": claimed.name, "error": f"{type(error).__name__}: {error}"})
    return out


if __name__ == "__main__":
    sys.exit(main())
