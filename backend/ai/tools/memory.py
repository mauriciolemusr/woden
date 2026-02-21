"""
Woden Trading Assistant - Memory Tool Definitions

Claude tool_use schemas and executors for Woden's memory bank:
read_memory, write_memory, list_memory_files, get_trade_history,
search_memory, append_memory.

Memory is a directory of .md files that Woden reads, writes, and
references for continuity between sessions.
"""

import logging
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

MEMORY_DIR = Path("data/woden_memory")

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

MEMORY_TOOL_SCHEMAS = [
    READ_MEMORY_SCHEMA,
    WRITE_MEMORY_SCHEMA,
    LIST_MEMORY_FILES_SCHEMA,
    GET_TRADE_HISTORY_SCHEMA,
    SEARCH_MEMORY_SCHEMA,
    APPEND_MEMORY_SCHEMA,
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
    file_path = input["file_path"]
    target = _safe_path(file_path)

    if not target.exists():
        return {"error": f"File not found: {file_path}"}

    content = target.read_text(encoding="utf-8")
    return {
        "file_path": file_path,
        "content": content,
        "size_bytes": len(content.encode("utf-8")),
    }


async def execute_write_memory(input: dict) -> dict:
    """Write or update a .md file in the memory bank."""
    file_path = input["file_path"]
    content = input["content"]
    target = _safe_path(file_path)

    # Ensure parent directories exist
    target.parent.mkdir(parents=True, exist_ok=True)

    existed = target.exists()
    target.write_text(content, encoding="utf-8")

    return {
        "file_path": file_path,
        "action": "updated" if existed else "created",
        "size_bytes": len(content.encode("utf-8")),
    }


async def execute_list_memory_files(input: dict) -> dict:
    """List all files in the memory directory."""
    MEMORY_DIR.mkdir(parents=True, exist_ok=True)

    files = []
    for p in sorted(MEMORY_DIR.rglob("*")):
        if p.is_file():
            rel = p.relative_to(MEMORY_DIR).as_posix()
            files.append({
                "path": rel,
                "size_bytes": p.stat().st_size,
                "modified": datetime.fromtimestamp(p.stat().st_mtime).isoformat(),
            })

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
    query = input["query"].lower()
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
    file_path = input["file_path"]
    content = input["content"]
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


MEMORY_TOOL_EXECUTORS: dict[str, Any] = {
    "read_memory": execute_read_memory,
    "write_memory": execute_write_memory,
    "list_memory_files": execute_list_memory_files,
    "get_trade_history": execute_get_trade_history,
    "search_memory": execute_search_memory,
    "append_memory": execute_append_memory,
}
