"""The tool whitelist. Every tool is read only.

A tool runs an existing read command as a subprocess (`woden-data ...`, `memory_register.py list-active`)
or reads one state file. It returns the JSON of that command with `source`, `asOf` and `stale` kept.
A non-zero exit, a timeout or bad output becomes an error result (`isError`), never an empty success.

This module must not import `woden_etrade` (the trade, gate and login code) or anything that can trade.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import pathlib
import re
import subprocess
import sys
from dataclasses import dataclass
from typing import Any, Callable

MAX_TOOLS = 11  # 9 + market_now + ticker_now (lane v2-L2); every tool stays read only
CALL_TIMEOUT = float(os.environ.get("WODEN_MCP_TIMEOUT", "90"))  # seconds, per tool call
MAX_TEXT = 400_000  # characters; larger output is an error, not a silent cut
ERR_TRIM = 2_000

WORKSPACE = pathlib.Path(os.environ.get(
    "WODEN_WORKSPACE", "C:/Users/you/AppData/Local/hermes/profiles/woden/workspace"))
SCRIPTS = pathlib.Path(os.environ.get(
    "WODEN_SCRIPTS", "C:/Users/you/AppData/Local/hermes/profiles/woden/scripts"))

# Age limits for the file tools. A file older than its limit is flagged `stale: true`.
PORTFOLIO_STATE_MAX_AGE = 15 * 60
BRIEF_MAX_AGE = 24 * 3600
REGISTER_MAX_AGE = 7 * 24 * 3600

SYMBOL_RE = re.compile(r"^[A-Za-z][A-Za-z0-9.\-]{0,9}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class ToolError(Exception):
    """A tool failed. The server turns it into an MCP error result."""

    def __init__(self, error: str, reason: str, **extra: Any):
        super().__init__(reason)
        self.body = {"ok": False, "error": error, "reason": reason, **extra}


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    schema: dict
    handler: Callable[[dict], str]

    def listing(self) -> dict:
        return {
            "name": self.name,
            "description": self.description,
            "inputSchema": self.schema,
            "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": True},
        }


# ---------- helpers ----------

def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def _iso(moment: dt.datetime) -> str:
    return moment.astimezone().isoformat(timespec="seconds")


def _trim(text: str, limit: int = ERR_TRIM) -> str:
    text = (text or "").strip()
    return text if len(text) <= limit else text[:limit] + "...[trimmed]"


def _label(argv: list[str]) -> str:
    return " ".join(pathlib.Path(a).name if ("/" in a or "\\" in a) else a for a in argv[:5])


def run_command(argv: list[str], timeout: float | None = None, ok_codes: tuple[int, ...] = (0,)) -> str:
    """Run argv (no shell). Return stdout when the exit code is in ok_codes and stdout is one JSON value."""
    limit = CALL_TIMEOUT if timeout is None else timeout
    env = {k: v for k, v in os.environ.items() if k != "PYTHONHOME"}
    try:
        done = subprocess.run(
            argv, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=limit, env=env, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        raise ToolError("timeout", f"command did not finish in {limit:.0f}s", command=_label(argv)) from None
    except OSError as error:
        raise ToolError("spawn_failed", f"cannot start command ({type(error).__name__})", command=_label(argv)) from None
    out = done.stdout or ""
    if done.returncode not in ok_codes:
        raise ToolError(
            "command_failed", f"command exited with code {done.returncode}", command=_label(argv),
            exitCode=done.returncode, stderr=_trim(done.stderr), stdout=_trim(out))
    return _checked_json(out, _label(argv))


def _checked_json(text: str, label: str) -> str:
    text = text.strip()
    if not text:
        raise ToolError("empty_output", "command printed nothing", command=label)
    if len(text) > MAX_TEXT:
        raise ToolError("too_large", f"output is {len(text)} characters; narrow the request", command=label)
    try:
        json.loads(text)
    except ValueError:
        raise ToolError("bad_output", "command output is not JSON", command=label, stdout=_trim(text)) from None
    return text


def _woden_data(*args: str, ok_codes: tuple[int, ...] = (0,)) -> str:
    return run_command([sys.executable, "-m", "woden_data.cli", *args], ok_codes=ok_codes)


def _symbols(value: Any, field: str = "symbols", maximum: int = 25, required: bool = True) -> list[str]:
    if value is None or value == "" or value == []:
        if required:
            raise ToolError("usage", f"{field} is required")
        return []
    items = value.replace(",", " ").split() if isinstance(value, str) else list(value)
    if not items or len(items) > maximum:
        raise ToolError("usage", f"{field}: give 1 to {maximum} symbols")
    out = []
    for item in items:
        if not isinstance(item, str) or not SYMBOL_RE.match(item.strip()):
            raise ToolError("usage", f"{field}: bad symbol {str(item)[:20]!r}")
        out.append(item.strip().upper())
    return out


def _int(args: dict, key: str, low: int, high: int) -> int | None:
    if args.get(key) is None:
        return None
    value = args[key]
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise ToolError("usage", f"{key}: use an integer from {low} to {high}")
    return value


def _date(args: dict, key: str) -> str | None:
    value = args.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or not DATE_RE.match(value):
        raise ToolError("usage", f"{key}: use YYYY-MM-DD")
    return value


def _file_envelope(path: pathlib.Path, as_of: str | None, max_age: int, data: Any) -> str:
    """Wrap a state file read. `asOf` is the file's own asOf when it has one, else its modified time."""
    moment = dt.datetime.fromtimestamp(path.stat().st_mtime, dt.timezone.utc)
    shown = _iso(moment)
    if as_of:
        try:
            parsed = dt.datetime.fromisoformat(as_of)
            moment = parsed if parsed.tzinfo else parsed.replace(tzinfo=dt.timezone.utc)
            shown = as_of  # keep the file's own text
        except ValueError:
            pass
    age = max(0, int((_now() - moment).total_seconds()))
    return json.dumps({
        "ok": True, "source": path.name, "asOf": shown, "ageSec": age, "maxAgeSec": max_age,
        "stale": age > max_age, "data": data}, ensure_ascii=True, separators=(",", ":"))


def _read_file(path: pathlib.Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise ToolError("missing_file", f"{path.name} does not exist", path=str(path)) from None
    except OSError as error:
        raise ToolError("read_failed", f"cannot read {path.name} ({type(error).__name__})") from None


# ---------- tools ----------

def portfolio_state(args: dict) -> str:
    path = WORKSPACE / "state" / "portfolio_state.json"
    try:
        data = json.loads(_read_file(path))
    except ValueError:
        raise ToolError("bad_file", "portfolio_state.json is not valid JSON") from None
    return _file_envelope(path, data.get("asOf") if isinstance(data, dict) else None, PORTFOLIO_STATE_MAX_AGE, data)


def macro(args: dict) -> str:
    return _woden_data("macro")


def quote(args: dict) -> str:
    return _woden_data("quote", *_symbols(args.get("symbols")))


def company_news(args: dict) -> str:
    symbol = _symbols(args.get("symbol"), "symbol", maximum=1)[0]
    cmd = ["company-news", symbol]
    for key, flag, high in (("days", "--days", 30), ("limit", "--limit", 200)):
        value = _int(args, key, 1, high)
        if value is not None:
            cmd += [flag, str(value)]
    return _woden_data(*cmd)


def sec_filings(args: dict) -> str:
    cmd = ["sec-filings"]  # never --store-db, never --workspace: the tool must not write
    syms = _symbols(args.get("symbols"), maximum=25, required=False)
    if syms:
        cmd += ["--symbols", ",".join(syms)]
    days = _int(args, "days", 1, 90)
    if days is not None:
        cmd += ["--days", str(days)]
    codes = args.get("form4_codes")
    if codes is not None:
        if not isinstance(codes, str) or not re.match(r"^[A-Z](,[A-Z])*$", codes):
            raise ToolError("usage", "form4_codes: use letters like P,S")
        cmd += ["--form4-codes", codes]
    return _woden_data(*cmd)


def econ_calendar(args: dict) -> str:
    cmd = ["econ-calendar"]
    for key, flag in (("from", "--from"), ("to", "--to")):
        value = _date(args, key)
        if value:
            cmd += [flag, value]
    return _woden_data(*cmd)


def bottom_pack(args: dict) -> str:
    # Read only: never --record / --force-record (writes bottom_history), never --refresh-breadth (network sweep), no --db.
    # Exit 10 = some rows could not be built. The rows that worked are in `data`; `ok: false`, `missing` and `warnings` say what is absent.
    return _woden_data("bottom-pack", ok_codes=(0, 10))


def market_now(args: dict) -> str:
    # Read only. Never --refresh-breadth (a network sweep). Exit 10 = a whole block is missing: the other blocks are in `data`.
    return _woden_data("market-now", ok_codes=(0, 10))


def ticker_now(args: dict) -> str:
    symbol = _symbols(args.get("symbol"), "symbol", maximum=1)[0]
    cmd = ["ticker-now", symbol]
    if args.get("options") is not None:
        if not isinstance(args["options"], bool):
            raise ToolError("usage", "options: use true or false")
        if args["options"]:
            cmd.append("--options")
            expiries = _int(args, "expiries", 1, 6)
            if expiries is not None:
                cmd += ["--expiries", str(expiries)]
    return _woden_data(*cmd, ok_codes=(0, 10))


def brief(args: dict) -> str:
    path = WORKSPACE / "state" / "brief.md"
    return _file_envelope(path, None, BRIEF_MAX_AGE, _read_file(path))


def register_active(args: dict) -> str:
    script = SCRIPTS / "memory_register.py"
    if not script.exists():
        raise ToolError("missing_file", "memory_register.py not found", path=str(script))
    cmd = [sys.executable, "-I", str(script), "list-active", "--json"]
    sym = args.get("sym")
    if sym is not None:
        cmd += ["--sym", _symbols(sym, "sym", maximum=1)[0]]
    text = run_command(cmd, timeout=min(CALL_TIMEOUT, 30))
    register = WORKSPACE / "state" / "memory-register.json"
    return _file_envelope(register if register.exists() else script, None, REGISTER_MAX_AGE, json.loads(text))


_SYMS = {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 25}
_NO_ARGS = {"type": "object", "properties": {}, "additionalProperties": False}

TOOLS: dict[str, Tool] = {t.name: t for t in (
    Tool("portfolio_state", "Read the saved E*TRADE portfolio state file (value, cash, options cap, positions). No live call. Has asOf and stale.",
         _NO_ARGS, portfolio_state),
    Tool("macro", "Live VIX, VIX9D, VIX3M, ratios, regime, 2y/10y yields with asOf and basis (woden-data macro).",
         _NO_ARGS, macro),
    Tool("quote", "Live quotes for 1-25 symbols with asOf (woden-data quote).",
         {"type": "object", "properties": {"symbols": _SYMS}, "required": ["symbols"], "additionalProperties": False}, quote),
    Tool("company_news", "Recent news for one symbol (woden-data company-news).",
         {"type": "object", "properties": {"symbol": {"type": "string"}, "days": {"type": "integer", "minimum": 1, "maximum": 30},
                                           "limit": {"type": "integer", "minimum": 1, "maximum": 200}},
          "required": ["symbol"], "additionalProperties": False}, company_news),
    Tool("sec_filings", "Recent SEC filings and Form 4 trades. Default symbols: held + watch names. Does not store rows (woden-data sec-filings).",
         {"type": "object", "properties": {"symbols": _SYMS, "days": {"type": "integer", "minimum": 1, "maximum": 90},
                                           "form4_codes": {"type": "string", "description": "e.g. P,S"}},
          "additionalProperties": False}, sec_filings),
    Tool("econ_calendar", "Economic calendar events, Central Time dates (woden-data econ-calendar).",
         {"type": "object", "properties": {"from": {"type": "string", "description": "YYYY-MM-DD"},
                                           "to": {"type": "string", "description": "YYYY-MM-DD"}}, "additionalProperties": False}, econ_calendar),
    Tool("bottom_pack", "Raw bottom-signal rows B1-B11: indexes and drivers vs SMA50/SMA200 and supports, breadth, volume pace, VIX, put/call, cross-asset. No verdict. Does not record history (woden-data bottom-pack).",
         _NO_ARGS, bottom_pack),
    Tool("market_now", "Whole market, live: indexes, 11 sectors, breadth, risk (VIX, 10y, credit, dollar, put/call), oil/gold/futures, top news, calendar. Each block has source and asOf, or MISSING. Read `data.text` first. No verdict (woden-data market-now).",
         _NO_ARGS, market_now),
    Tool("ticker_now", "One symbol, live: E*TRADE quote, chart levels with distance, volume pace, driver line (oil/SMH/10-year), news, position, report date. options=true adds option contracts near the money (woden-data ticker-now).",
         {"type": "object", "properties": {"symbol": {"type": "string"}, "options": {"type": "boolean"},
                                           "expiries": {"type": "integer", "minimum": 1, "maximum": 6}},
          "required": ["symbol"], "additionalProperties": False}, ticker_now),
    Tool("brief", "Read the saved morning brief (state/brief.md) as text with asOf and stale.",
         _NO_ARGS, brief),
    Tool("register_active", "List the active memory-register items (rules and holds), optional symbol filter.",
         {"type": "object", "properties": {"sym": {"type": "string"}}, "additionalProperties": False}, register_active),
)}

assert len(TOOLS) <= MAX_TOOLS


def call(name: str, args: dict | None) -> tuple[str, bool]:
    """Run one tool. Return (text, is_error)."""
    tool = TOOLS.get(name)
    if tool is None:
        return json.dumps({"ok": False, "error": "unknown_tool", "reason": f"no tool named {name[:40]!r}"}), True
    if args is not None and not isinstance(args, dict):
        return json.dumps({"ok": False, "error": "usage", "reason": "arguments must be an object"}), True
    args = args or {}
    unknown = set(args) - set(tool.schema.get("properties", {}))
    if unknown:
        return json.dumps({"ok": False, "error": "usage", "reason": "unknown argument(s): " + ", ".join(sorted(map(str, unknown))[:5])}), True
    try:
        return tool.handler(args), False
    except ToolError as error:
        return json.dumps(error.body, ensure_ascii=True, separators=(",", ":")), True
    except Exception as error:  # never leak a message: it may hold a path or a URL
        return json.dumps({"ok": False, "error": "internal_error", "reason": f"unexpected {type(error).__name__}"}), True
