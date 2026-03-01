"""
Woden Trading Assistant - Memory Tool Definitions

Claude tool_use schemas and executors for Woden's memory bank:
read_memory, write_memory, list_memory_files, get_trade_history,
search_memory, append_memory.

Memory is a directory of .md files that Woden reads, writes, and
references for continuity between sessions.
"""

import logging
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

MEMORY_DIR = Path(__file__).parent.parent.parent.parent / "data" / "woden_memory"

# ---------------------------------------------------------------------------
# Memory tier system
# ---------------------------------------------------------------------------

# Paths under persona/ require write_persona_memory (interactive only)
# and cannot be deleted by Woden
PERSONA_PREFIX = "persona/"

# Tier 1 files — can be written but never deleted
PERMANENT_FILES = {"playbook.md", "strategy.md", "track_record.md", "mistakes.md"}

# Tier classification for list_memory_files output
# Checked in order — first match wins
_TIER_RULES: list[tuple[str, str, int | None]] = [
    ("persona/", "LOCKED", None),
    ("journal/archive/", "ARCHIVE", None),
    ("research/archive/", "ARCHIVE", None),
    ("positions/", "TIER-2", None),   # deleted when trade closes
    ("research/", "TIER-2", 30),      # 30d TTL
    ("journal/", "TIER-2", 90),       # 90d → compress to summary
]
_FILE_TIERS: dict[str, tuple[str, int | None]] = {
    "session_state.md": ("TIER-3", None),
    "last_cycle.md": ("TIER-3", None),
    "next_actions.md": ("TIER-3", None),
    "journal_recent.md": ("TIER-3", None),
    "last_tidy.md": ("TIER-3", None),
    "playbook.md": ("TIER-1", None),
    "strategy.md": ("TIER-1", None),
    "track_record.md": ("TIER-1", None),
    "mistakes.md": ("TIER-1", None),
}


def _get_tier(rel_path: str) -> tuple[str, int | None]:
    """Return (tier_label, ttl_days) for a memory-relative file path."""
    for prefix, tier, ttl in _TIER_RULES:
        if rel_path.startswith(prefix):
            return tier, ttl
    return _FILE_TIERS.get(rel_path, ("TIER-2", None))

# ---------------------------------------------------------------------------
# Tool schemas
# ---------------------------------------------------------------------------

READ_MEMORY_SCHEMA: dict[str, Any] = {
    "name": "read_memory",
    "description": (
        "Read a file from the memory bank. "
        "Files are .md files stored in data/woden_memory/. "
        "Use list_memory_files first to see what's available."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "file_path": {
                "type": "string",
                "description": "Relative path within the memory directory (e.g. 'strategies.md', 'journal/2026-02.md')",
            },
        },
        "required": ["file_path"],
    },
}

WRITE_MEMORY_SCHEMA: dict[str, Any] = {
    "name": "write_memory",
    "description": (
        "Write or update a file in the memory bank. "
        "Creates parent directories if needed. "
        "Use this to persist notes, strategies, journal entries, "
        "or any knowledge that should survive between sessions."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "file_path": {
                "type": "string",
                "description": "Relative path within the memory directory (e.g. 'strategies.md')",
            },
            "content": {
                "type": "string",
                "description": "Full file content (markdown)",
            },
        },
        "required": ["file_path", "content"],
    },
}

LIST_MEMORY_FILES_SCHEMA: dict[str, Any] = {
    "name": "list_memory_files",
    "description": "List all files in the memory bank directory.",
    "input_schema": {
        "type": "object",
        "properties": {},
        "required": [],
    },
}

GET_TRADE_HISTORY_SCHEMA: dict[str, Any] = {
    "name": "get_trade_history",
    "description": (
        "Get past trade proposals from the database. "
        "Optionally filter by number of days back or ticker symbol."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "days_back": {
                "type": "integer",
                "description": "How many days of history to retrieve (default 30)",
            },
            "ticker": {
                "type": "string",
                "description": "Filter by ticker symbol (optional)",
            },
        },
        "required": [],
    },
}

SEARCH_MEMORY_SCHEMA: dict[str, Any] = {
    "name": "search_memory",
    "description": (
        "Search across all memory files for a keyword or phrase. "
        "Returns matching lines with file path and line numbers. "
        "Use this to find notes, lessons, or prior analysis without reading entire files."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "Keyword or phrase to search for (case-insensitive)",
            },
            "max_results": {
                "type": "integer",
                "description": "Maximum matching lines to return (default 20)",
            },
        },
        "required": ["query"],
    },
}

APPEND_MEMORY_SCHEMA: dict[str, Any] = {
    "name": "append_memory",
    "description": (
        "Append content to a memory file without reading or rewriting it. "
        "Use for journal entries and incremental notes. Creates file if needed."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "file_path": {
                "type": "string",
                "description": "Relative path within memory directory",
            },
            "content": {
                "type": "string",
                "description": "Content to append",
            },
        },
        "required": ["file_path", "content"],
    },
}

DELETE_MEMORY_SCHEMA: dict[str, Any] = {
    "name": "delete_memory",
    "description": (
        "Delete a file from the memory bank. "
        "Blocked for persona/ (LOCKED) and core Tier-1 files (playbook, strategy, track_record, mistakes). "
        "Use for position cards when trades close, stale research, expired ephemeral files."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "file_path": {
                "type": "string",
                "description": "Relative path within memory directory to delete",
            },
        },
        "required": ["file_path"],
    },
}

WRITE_PERSONA_MEMORY_SCHEMA: dict[str, Any] = {
    "name": "write_persona_memory",
    "description": (
        "Write or update a file under persona/ in the memory bank. "
        "Only available in direct conversation — never runs in autonomous heartbeat cycles. "
        "Use this to help the user draft or update persona/goals.md, persona/mantra.md, etc."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "file_path": {
                "type": "string",
                "description": "Relative path within persona/ (e.g. 'persona/goals.md')",
            },
            "content": {
                "type": "string",
                "description": "Full file content (markdown)",
            },
        },
        "required": ["file_path", "content"],
    },
}

LOG_TRADE_OUTCOME_SCHEMA: dict[str, Any] = {
    "name": "log_trade_outcome",
    "description": (
        "Atomically log a closed trade across all learning files. "
        "Call during EOD review when a position has been closed. "
        "Updates track_record.md (stats + row), confidence.yaml, "
        "mistakes.md (if loss), and writes a postmortem file."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "ticker": {"type": "string", "description": "Ticker symbol (e.g. 'NKE')"},
            "side": {"type": "string", "enum": ["long", "short"], "description": "Trade direction"},
            "entry_date": {"type": "string", "description": "Entry date (YYYY-MM-DD)"},
            "exit_date": {"type": "string", "description": "Exit date (YYYY-MM-DD)"},
            "entry_price": {"type": "number", "description": "Entry price per share/contract"},
            "exit_price": {"type": "number", "description": "Exit price per share/contract"},
            "quantity": {"type": "string", "description": "e.g. '50 shares' or '1 contract'"},
            "pnl_dollars": {"type": "number", "description": "Realized P&L in dollars"},
            "pnl_percent": {"type": "number", "description": "Realized P&L as percent"},
            "strategy": {
                "type": "string",
                "description": "Strategy tag: insider_buying | momentum_breakout | earnings_play | options_play | other",
            },
            "thesis_grade": {
                "type": "string",
                "enum": ["A", "B", "C", "F"],
                "description": "A=right for right reasons, B=right but lucky, C=wrong managed well, F=wrong and costly",
            },
            "what_worked": {"type": "string", "description": "What went right"},
            "what_failed": {"type": "string", "description": "What went wrong"},
            "regime_at_entry": {
                "type": "string",
                "description": "Regime label at time of entry (calm_trend, volatile, etc.) or null",
            },
            "lessons": {"type": "string", "description": "Key lesson for future reference"},
        },
        "required": [
            "ticker", "side", "entry_date", "exit_date",
            "entry_price", "exit_price", "quantity",
            "pnl_dollars", "pnl_percent", "strategy",
            "thesis_grade", "what_worked", "what_failed", "lessons",
        ],
    },
}

MEMORY_TOOL_SCHEMAS = [
    READ_MEMORY_SCHEMA,
    WRITE_MEMORY_SCHEMA,
    LIST_MEMORY_FILES_SCHEMA,
    GET_TRADE_HISTORY_SCHEMA,
    SEARCH_MEMORY_SCHEMA,
    APPEND_MEMORY_SCHEMA,
    DELETE_MEMORY_SCHEMA,
    WRITE_PERSONA_MEMORY_SCHEMA,
    LOG_TRADE_OUTCOME_SCHEMA,
]

# ---------------------------------------------------------------------------
# Executors
# ---------------------------------------------------------------------------


def _safe_path(file_path: str) -> Path:
    """Resolve a relative path within the memory directory safely."""
    # Normalise and prevent path traversal
    cleaned = Path(file_path).as_posix().lstrip("/")
    resolved = (MEMORY_DIR / cleaned).resolve()
    if not str(resolved).startswith(str(MEMORY_DIR.resolve())):
        raise ValueError(f"Path traversal not allowed: {file_path}")
    return resolved


async def execute_read_memory(input: dict) -> dict:
    """Read a .md file from the memory bank."""
    file_path = input.get("file_path")
    if not file_path:
        return {"error": "Missing required parameter 'file_path'. Use list_memory_files first to see available files."}
    target = _safe_path(file_path)

    if not target.exists():
        return {"error": f"File not found: {file_path}"}

    content = target.read_text(encoding="utf-8")
    return {
        "file_path": file_path,
        "content": content,
        "size_bytes": len(content.encode("utf-8")),
    }


def _is_position_card_similar(existing: str, new: str, threshold: float = 0.90) -> bool:
    """Check if a position card write is >threshold similar (skip trivial rewrites)."""
    import difflib
    # Strip volatile lines (timestamps, prices that change by pennies)
    def _strip_volatile(text: str) -> str:
        lines = []
        for line in text.splitlines():
            lower = line.lower().strip()
            # Skip lines with timestamps, current price, P&L that change each cycle
            if any(kw in lower for kw in ["last updated", "current price:", "unrealized", "as of "]):
                continue
            lines.append(line)
        return "\n".join(lines)
    a = _strip_volatile(existing)
    b = _strip_volatile(new)
    return difflib.SequenceMatcher(None, a, b).ratio() >= threshold


async def execute_write_memory(input: dict) -> dict:
    """Write or update a .md file in the memory bank (blocked for persona/)."""
    file_path = input.get("file_path")
    if not file_path:
        return {"error": "Missing required parameter 'file_path'. Provide the relative path (e.g. 'strategy.md')."}
    cleaned = Path(file_path).as_posix().lstrip("/")
    if cleaned.startswith(PERSONA_PREFIX):
        return {
            "error": (
                "Cannot write to persona/ with write_memory. "
                "Use write_persona_memory in direct conversation with the user."
            )
        }

    content = input.get("content")
    if not content:
        return {"error": "Missing required parameter 'content'. Provide the full markdown content to write."}

    target = _safe_path(file_path)

    # Ensure parent directories exist
    target.parent.mkdir(parents=True, exist_ok=True)

    existed = target.exists()

    # Position card write-if-changed gate (Phase 1c)
    if existed and cleaned.startswith("positions/"):
        try:
            existing_content = target.read_text(encoding="utf-8")
            if _is_position_card_similar(existing_content, content):
                return {
                    "file_path": file_path,
                    "status": "skipped",
                    "reason": "no material change (>90% similar)",
                }
        except Exception:
            pass  # Fall through to write

    target.write_text(content, encoding="utf-8")

    return {
        "file_path": file_path,
        "action": "updated" if existed else "created",
        "size_bytes": len(content.encode("utf-8")),
    }


async def execute_list_memory_files(input: dict) -> dict:
    """List all files in the memory directory with tier, age, and TTL info."""
    MEMORY_DIR.mkdir(parents=True, exist_ok=True)

    now = datetime.now()
    files = []
    for p in sorted(MEMORY_DIR.rglob("*")):
        if p.is_file():
            rel = p.relative_to(MEMORY_DIR).as_posix()
            stat = p.stat()
            age_days = int((now - datetime.fromtimestamp(stat.st_mtime)).total_seconds() / 86400)
            tier, ttl = _get_tier(rel)
            entry: dict[str, Any] = {
                "path": rel,
                "tier": tier,
                "size_bytes": stat.st_size,
                "age_days": age_days,
                "modified": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d"),
            }
            if ttl is not None:
                entry["ttl_days"] = ttl
                entry["expired"] = age_days > ttl
            files.append(entry)

    return {
        "files": files,
        "count": len(files),
        "directory": str(MEMORY_DIR),
    }


async def execute_get_trade_history(input: dict) -> dict:
    """Query trade proposals from the database."""
    days_back = input.get("days_back", 30)
    ticker = input.get("ticker")

    from backend.db.connection import get_db
    from backend.db.repositories.trade_repo import TradeRepository

    try:
        async with get_db() as session:
            repo = TradeRepository(session)

            if ticker:
                proposals = await repo.get_by_symbol(ticker.upper().strip())
            else:
                proposals = await repo.get_recent(limit=100)

            # Filter by date range
            cutoff = datetime.utcnow() - timedelta(days=days_back)
            proposals = [p for p in proposals if p.created_at >= cutoff]

            trades = []
            for p in proposals:
                trade = {
                    "symbol": p.symbol,
                    "side": p.side,
                    "quantity": p.quantity,
                    "entry_price": float(p.entry_price) if p.entry_price else None,
                    "stop_loss": float(p.stop_loss) if p.stop_loss else None,
                    "take_profit": float(p.take_profit) if p.take_profit else None,
                    "status": p.status,
                    "created_at": p.created_at.isoformat(),
                    "rationale": p.rationale,
                }
                # Include fill info if available
                if p.trade_entries:
                    entry = p.trade_entries[0]
                    trade["fill_price"] = float(entry.actual_entry_price)
                    trade["fill_quantity"] = entry.actual_quantity
                    trade["filled_at"] = entry.filled_at.isoformat()
                trades.append(trade)

            return {
                "trades": trades,
                "count": len(trades),
                "days_back": days_back,
                "ticker_filter": ticker,
            }

    except Exception as e:
        logger.error(f"Failed to fetch trade history: {e}")
        return {"error": str(e), "trades": [], "count": 0}


async def execute_search_memory(input: dict) -> dict:
    """Search across all memory files for a keyword or phrase."""
    query = input.get("query")
    if not query:
        return {"error": "Missing required parameter 'query'. Provide a keyword or phrase to search for."}
    query = query.lower()
    max_results = input.get("max_results", 20)

    MEMORY_DIR.mkdir(parents=True, exist_ok=True)

    matches: list[dict[str, Any]] = []
    for md_file in sorted(MEMORY_DIR.rglob("*.md")):
        rel = md_file.relative_to(MEMORY_DIR).as_posix()
        try:
            lines = md_file.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for i, line in enumerate(lines, start=1):
            if query in line.lower():
                matches.append({"file": rel, "line_number": i, "text": line.strip()})
                if len(matches) >= max_results:
                    break
        if len(matches) >= max_results:
            break

    return {
        "query": input["query"],
        "matches": matches,
        "count": len(matches),
        "truncated": len(matches) >= max_results,
    }


async def execute_append_memory(input: dict) -> dict:
    """Append content to a memory file without rewriting it."""
    file_path = input.get("file_path")
    if not file_path:
        return {"error": "Missing required parameter 'file_path'. Provide the relative path to append to."}
    content = input.get("content")
    if not content:
        return {"error": "Missing required parameter 'content'. Provide the text to append."}

    target = _safe_path(file_path)

    # Ensure parent directories exist
    target.parent.mkdir(parents=True, exist_ok=True)

    existed = target.exists()
    with open(target, "a", encoding="utf-8") as f:
        f.write(content)

    return {
        "file_path": file_path,
        "action": "appended" if existed else "created",
        "size_bytes": target.stat().st_size,
    }


async def execute_delete_memory(input: dict) -> dict:
    """Delete a file from the memory bank (blocked for LOCKED and TIER-1 paths)."""
    file_path = input.get("file_path")
    if not file_path:
        return {"error": "Missing required parameter 'file_path'. Provide the relative path to delete."}
    cleaned = Path(file_path).as_posix().lstrip("/")

    if cleaned.startswith(PERSONA_PREFIX):
        return {"error": f"Cannot delete persona/ files — these are LOCKED. Edit them in conversation."}

    if cleaned in PERMANENT_FILES:
        return {"error": f"Cannot delete {file_path} — it is a permanent Tier-1 file."}

    target = _safe_path(file_path)
    if not target.exists():
        return {"error": f"File not found: {file_path}"}

    target.unlink()
    return {"file_path": file_path, "action": "deleted"}


async def execute_write_persona_memory(input: dict) -> dict:
    """Write or update a file under persona/ — interactive use only."""
    file_path = input.get("file_path")
    if not file_path:
        return {"error": "Missing required parameter 'file_path'. Provide the persona/ path (e.g. 'persona/goals.md')."}
    cleaned = Path(file_path).as_posix().lstrip("/")

    # Ensure the path is within persona/
    if not cleaned.startswith(PERSONA_PREFIX):
        return {
            "error": (
                f"write_persona_memory is for persona/ files only. "
                f"Use write_memory for '{file_path}'."
            )
        }

    content = input.get("content")
    if not content:
        return {"error": "Missing required parameter 'content'. Provide the full markdown content to write."}

    target = _safe_path(file_path)
    target.parent.mkdir(parents=True, exist_ok=True)

    existed = target.exists()
    target.write_text(content, encoding="utf-8")

    return {
        "file_path": file_path,
        "action": "updated" if existed else "created",
        "size_bytes": len(content.encode("utf-8")),
    }


async def execute_log_trade_outcome(input: dict) -> dict:
    """Atomically update all learning files when a trade closes."""
    ticker = input["ticker"].upper().strip()
    side = input["side"]
    entry_date = input["entry_date"]
    exit_date = input["exit_date"]
    entry_price = float(input["entry_price"])
    exit_price = float(input["exit_price"])
    quantity = input["quantity"]
    pnl_dollars = float(input["pnl_dollars"])
    pnl_percent = float(input["pnl_percent"])
    strategy = input["strategy"]
    thesis_grade = input["thesis_grade"]
    what_worked = input["what_worked"]
    what_failed = input["what_failed"]
    regime_at_entry = input.get("regime_at_entry") or "unknown"
    lessons = input["lessons"]

    is_win = pnl_dollars > 0
    today = datetime.now().strftime("%Y-%m-%d")
    results: list[str] = []

    # Dedup check: skip if same ticker within ±3 days was already logged
    try:
        track_path_check = MEMORY_DIR / "track_record.md"
        if track_path_check.exists():
            existing_check = track_path_check.read_text(encoding="utf-8")
            exit_dt = datetime.strptime(exit_date, "%Y-%m-%d")
            # Check for same ticker logged within ±3 days
            for line in existing_check.splitlines():
                if f"| {ticker} |" not in line:
                    continue
                # Extract date from table row (first date column)
                date_match = re.search(r'\| (\d{4}-\d{2}-\d{2}) \|', line)
                if date_match:
                    try:
                        logged_dt = datetime.strptime(date_match.group(1), "%Y-%m-%d")
                        if abs((exit_dt - logged_dt).days) <= 3:
                            return {
                                "ticker": ticker,
                                "skipped": True,
                                "reason": f"Trade {ticker} already logged on {date_match.group(1)} (within ±3 days of {exit_date}). No changes made.",
                            }
                    except ValueError:
                        continue
    except Exception:
        pass

    # 1. Append to track_record.md
    try:
        track_path = MEMORY_DIR / "track_record.md"
        track_path.parent.mkdir(parents=True, exist_ok=True)

        new_row = (
            f"| {exit_date} | {ticker} | {side.upper()} | "
            f"${entry_price:.2f}→${exit_price:.2f} | "
            f"${pnl_dollars:+.2f} ({pnl_percent:+.1f}%) | "
            f"{thesis_grade} | {strategy} |\n"
        )

        # Read existing, update aggregate stats header
        existing = track_path.read_text(encoding="utf-8") if track_path.exists() else ""
        # Simple regex to increment total trades
        def _inc(text: str, label: str) -> str:
            m = re.search(rf"(- {label}: )(\d+)", text)
            if m:
                return text[:m.start(2)] + str(int(m.group(2)) + 1) + text[m.end(2):]
            return text

        existing = _inc(existing, "Total closed trades")
        if is_win:
            existing = _inc(existing, "Wins")
        else:
            existing = _inc(existing, "Losses")

        # Append new row
        if "## Recent Trades" in existing:
            insert_at = existing.index("## Recent Trades") + len("## Recent Trades\n")
            # Skip past the format comment line if present
            header_end = existing.find("\n", insert_at)
            if header_end != -1:
                insert_at = header_end + 1
            existing = existing[:insert_at] + new_row + existing[insert_at:]
        else:
            existing += f"\n{new_row}"

        track_path.write_text(existing, encoding="utf-8")
        results.append("track_record.md updated")
    except Exception as e:
        results.append(f"track_record.md error: {e}")

    # 2. Update persona/confidence.yaml
    try:
        conf_path = MEMORY_DIR / "persona" / "confidence.yaml"
        conf_path.parent.mkdir(parents=True, exist_ok=True)

        if conf_path.exists():
            conf_text = conf_path.read_text(encoding="utf-8")
        else:
            conf_text = "strategies: {}\noverall:\n  total_trades: 0\n  wins: 0\n  losses: 0\n"

        # Increment overall counters
        def _inc_yaml(text: str, key: str) -> str:
            m = re.search(rf"({re.escape(key)}: )(\d+)", text)
            if m:
                return text[:m.start(2)] + str(int(m.group(2)) + 1) + text[m.end(2):]
            return text

        conf_text = _inc_yaml(conf_text, "total_trades")
        if is_win:
            conf_text = _inc_yaml(conf_text, "wins")
        else:
            conf_text = _inc_yaml(conf_text, "losses")

        # Update or add strategy block
        strat_key = strategy.lower().replace(" ", "_")
        if strat_key in conf_text:
            if is_win:
                # Find wins under this strategy and increment
                strat_section = re.search(
                    rf"({re.escape(strat_key)}:\s*\n(?:\s+\w+: \d+\n)*\s+wins: )(\d+)",
                    conf_text,
                )
                if strat_section:
                    old_wins = int(strat_section.group(2))
                    conf_text = conf_text[:strat_section.start(2)] + str(old_wins + 1) + conf_text[strat_section.end(2):]
            else:
                strat_section = re.search(
                    rf"({re.escape(strat_key)}:\s*\n(?:\s+\w+: \d+\n)*\s+losses: )(\d+)",
                    conf_text,
                )
                if strat_section:
                    old_losses = int(strat_section.group(2))
                    conf_text = conf_text[:strat_section.start(2)] + str(old_losses + 1) + conf_text[strat_section.end(2):]
        else:
            # Add new strategy block
            strat_block = (
                f"  {strat_key}:\n"
                f"    wins: {1 if is_win else 0}\n"
                f"    losses: {0 if is_win else 1}\n"
            )
            if "strategies:" in conf_text:
                insert_at = conf_text.index("strategies:") + len("strategies:\n")
                conf_text = conf_text[:insert_at] + strat_block + conf_text[insert_at:]
            else:
                conf_text += f"\nstrategies:\n{strat_block}"

        conf_path.write_text(conf_text, encoding="utf-8")
        results.append("confidence.yaml updated")
    except Exception as e:
        results.append(f"confidence.yaml error: {e}")

    # 3. If loss, append to mistakes.md
    if not is_win:
        try:
            mistakes_path = MEMORY_DIR / "mistakes.md"
            mistakes_path.parent.mkdir(parents=True, exist_ok=True)
            entry = (
                f"\n## {ticker} — {exit_date} (Grade {thesis_grade})\n"
                f"**Loss:** ${pnl_dollars:.2f} ({pnl_percent:.1f}%) | {quantity} | {entry_date}→{exit_date}\n"
                f"**What failed:** {what_failed}\n"
                f"**Lesson:** {lessons}\n"
                f"**Regime at entry:** {regime_at_entry}\n"
            )
            with open(mistakes_path, "a", encoding="utf-8") as f:
                f.write(entry)
            results.append("mistakes.md updated")
        except Exception as e:
            results.append(f"mistakes.md error: {e}")

    # 4. Write postmortem to research/
    try:
        postmortem_path = MEMORY_DIR / "research" / f"{ticker}_postmortem_{exit_date}.md"
        postmortem_path.parent.mkdir(parents=True, exist_ok=True)
        postmortem = (
            f"# {ticker} Postmortem — {exit_date}\n\n"
            f"**Trade:** {side.upper()} {quantity} | ${entry_price:.2f}→${exit_price:.2f} "
            f"| {entry_date}→{exit_date}\n"
            f"**P&L:** ${pnl_dollars:+.2f} ({pnl_percent:+.1f}%) | Grade: {thesis_grade}\n"
            f"**Strategy:** {strategy} | Regime at entry: {regime_at_entry}\n\n"
            f"## What Worked\n{what_worked}\n\n"
            f"## What Failed\n{what_failed}\n\n"
            f"## Key Lesson\n{lessons}\n"
        )
        postmortem_path.write_text(postmortem, encoding="utf-8")
        results.append(f"research/{ticker}_postmortem_{exit_date}.md written")
    except Exception as e:
        results.append(f"postmortem error: {e}")

    # 5. Delete position card if it exists
    try:
        pos_card = MEMORY_DIR / "positions" / f"{ticker}.md"
        if pos_card.exists():
            pos_card.unlink()
            results.append(f"positions/{ticker}.md deleted")
    except Exception as e:
        results.append(f"position card delete error: {e}")

    # 6. Mark ticker as CLOSED in watchlist.md
    try:
        wl_path = MEMORY_DIR / "watchlist.md"
        if wl_path.exists():
            wl_text = wl_path.read_text(encoding="utf-8")
            closed_marker = f"**STATUS: CLOSED {exit_date} | P&L: ${pnl_dollars:+.2f}**\n"
            # Insert after header line matching **TICKER or ## TICKER
            new_text = re.sub(
                rf'(\*\*{re.escape(ticker)}[^\n]*\n)',
                rf'\1{closed_marker}',
                wl_text
            )
            if new_text == wl_text:
                # Try ## TICKER pattern
                new_text = re.sub(
                    rf'(^##\s+{re.escape(ticker)}\b[^\n]*\n)',
                    rf'\1{closed_marker}',
                    wl_text,
                    flags=re.MULTILINE
                )
            if new_text != wl_text:
                wl_path.write_text(new_text, encoding="utf-8")
                results.append(f"watchlist.md: marked {ticker} as CLOSED")
    except Exception as e:
        results.append(f"watchlist.md update error: {e}")

    # 7. Append CLOSED note to session_state.md for next cycle awareness
    try:
        ss_path = MEMORY_DIR / "session_state.md"
        closed_note = f"\nCLOSED: {ticker} on {exit_date} | P&L: ${pnl_dollars:+.2f} ({pnl_percent:+.1f}%)\n"
        with open(ss_path, "a", encoding="utf-8") as f:
            f.write(closed_note)
        results.append("session_state.md: CLOSED note appended")
    except Exception as e:
        results.append(f"session_state.md update error: {e}")

    return {
        "ticker": ticker,
        "pnl_dollars": pnl_dollars,
        "thesis_grade": thesis_grade,
        "is_win": is_win,
        "actions": results,
    }


MEMORY_TOOL_EXECUTORS: dict[str, Any] = {
    "read_memory": execute_read_memory,
    "write_memory": execute_write_memory,
    "list_memory_files": execute_list_memory_files,
    "get_trade_history": execute_get_trade_history,
    "search_memory": execute_search_memory,
    "append_memory": execute_append_memory,
    "delete_memory": execute_delete_memory,
    "write_persona_memory": execute_write_persona_memory,
    "log_trade_outcome": execute_log_trade_outcome,
}
