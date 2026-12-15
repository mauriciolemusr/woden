"""
Woden v2.5 — Raven Network Tools

5 tools Woden uses to orchestrate his Raven intelligence network:
  - manage_raven: Create/update/score Ravens
  - dispatch_raven: Dispatch a single Raven
  - dispatch_all_ravens: Dispatch all active Ravens
  - list_ravens: List Ravens with status/scores
  - read_raven_report: Read a specific Raven's latest report
"""

import logging
from typing import Any

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Tool schemas
# ---------------------------------------------------------------------------

MANAGE_RAVEN_SCHEMA: dict[str, Any] = {
    "name": "manage_raven",
    "description": (
        "Create, update, or score a Raven in the network. "
        "Use action='create' or 'update' to edit persona/mandate. "
        "Use action='score' to adjust a Raven's reliability score. "
        "Use action='activate' or 'deactivate' to control scheduling."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["create", "update", "score", "activate", "deactivate"],
                "description": "Action to perform on the Raven",
            },
            "name": {
                "type": "string",
                "description": "Raven name (e.g., huginn, muninn, geri)",
            },
            "persona": {
                "type": "string",
                "description": "Full persona content in Markdown (for create/update actions)",
            },
            "screener": {
                "type": "string",
                "description": "Updated screener parameters (for update action)",
            },
            "score_delta": {
                "type": "number",
                "description": "Score adjustment (e.g., +0.5 for good call, -1.0 for false signal)",
            },
            "score_note": {
                "type": "string",
                "description": "Reason for score change",
            },
            "interval_minutes": {
                "type": "integer",
                "description": "Scheduling interval in minutes (30/60/90). For activate/update actions.",
            },
            "sector": {
                "type": "string",
                "description": "Sector assignment (e.g., 'Technology'). For activate/update actions.",
            },
        },
        "required": ["action", "name"],
    },
}

DISPATCH_RAVEN_SCHEMA: dict[str, Any] = {
    "name": "dispatch_raven",
    "description": (
        "Dispatch a single Raven immediately. The Raven runs its mandate "
        "using market data tools and returns a report. "
        "Use for targeted investigation or when you need a specific perspective."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "name": {
                "type": "string",
                "description": "Raven name to dispatch",
            },
            "task": {
                "type": "string",
                "description": (
                    "Optional task override. If provided, the Raven focuses on this "
                    "instead of its default mandate (e.g., 'investigate NVDA catalyst')."
                ),
            },
            "urgent": {
                "type": "boolean",
                "description": "If true, skip rate limiting — for time-sensitive situations",
            },
        },
        "required": ["name"],
    },
}

DISPATCH_ALL_RAVENS_SCHEMA: dict[str, Any] = {
    "name": "dispatch_all_ravens",
    "description": (
        "Dispatch all active Ravens in parallel. Returns aggregated results. "
        "Use during morning scans or weekend research for broad market coverage. "
        "Takes 3-8 minutes. Convergences (≥3 Ravens flagging same ticker) are "
        "automatically pushed to Telegram."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "focus": {
                "type": "string",
                "description": (
                    "Optional focus instruction for all Ravens "
                    "(e.g., 'focus on names with earnings this week')"
                ),
            },
        },
        "required": [],
    },
}

LIST_RAVENS_SCHEMA: dict[str, Any] = {
    "name": "list_ravens",
    "description": (
        "List all Ravens in the network with their mandates, scores, and report status. "
        "Shows which Ravens have fresh reports and their reliability scores."
    ),
    "input_schema": {
        "type": "object",
        "properties": {},
        "required": [],
    },
}

READ_RAVEN_REPORT_SCHEMA: dict[str, Any] = {
    "name": "read_raven_report",
    "description": (
        "Read a specific Raven's most recent report. "
        "Returns flagged tickers, top ideas, macro notes, and summary."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "name": {
                "type": "string",
                "description": "Raven name",
            },
        },
        "required": ["name"],
    },
}

GET_RAVEN_THESIS_SCHEMA: dict[str, Any] = {
    "name": "get_raven_thesis",
    "description": (
        "Get consolidated Raven research on a specific ticker. "
        "Returns all Ravens that flagged it, their reasons, conviction, "
        "top ideas, and macro context. Use before evaluating a flagged name."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "ticker": {
                "type": "string",
                "description": "Ticker symbol (e.g., NVDA)",
            },
        },
        "required": ["ticker"],
    },
}

RAVEN_TOOL_SCHEMAS: list[dict] = [
    MANAGE_RAVEN_SCHEMA,
    DISPATCH_RAVEN_SCHEMA,
    DISPATCH_ALL_RAVENS_SCHEMA,
    LIST_RAVENS_SCHEMA,
    READ_RAVEN_REPORT_SCHEMA,
    GET_RAVEN_THESIS_SCHEMA,
]


# ---------------------------------------------------------------------------
# Executors
# ---------------------------------------------------------------------------

async def execute_manage_raven(input: dict) -> dict[str, Any]:
    """Execute manage_raven tool."""
    from backend.ravens.manager import (
        load_persona, save_persona, update_score, load_config, get_all_ravens
    )
    import json
    from pathlib import Path

    action = input.get("action", "")
    name = input.get("name", "").lower().strip()

    if not name:
        return {"error": "name is required"}

    if action == "create":
        persona = input.get("persona", "")
        if not persona:
            return {"error": "persona content required for create action"}
        save_persona(name, persona)
        return {"success": True, "action": "created", "name": name}

    elif action == "update":
        current = load_persona(name)
        if not current:
            return {"error": f"Raven '{name}' not found"}
        persona = input.get("persona")
        screener = input.get("screener")
        if persona:
            save_persona(name, persona)
        elif screener:
            # Replace Screener Parameters section
            import re
            updated = re.sub(
                r'## Screener Parameters\s*\n```[^`]*```',
                f'## Screener Parameters\n```\n{screener}\n```',
                current,
                flags=re.DOTALL,
            )
            if updated == current:
                # Append if section not found
                updated = current.rstrip() + f"\n\n## Screener Parameters\n```\n{screener}\n```\n"
            save_persona(name, updated)
        return {"success": True, "action": "updated", "name": name}

    elif action == "score":
        delta = float(input.get("score_delta", 0))
        note = input.get("score_note", "")
        new_score = update_score(name, delta, note)
        return {"success": True, "action": "scored", "name": name, "new_score": new_score}

    elif action in ("activate", "deactivate"):
        cfg_path = Path(__file__).parent.parent.parent.parent / "data" / "ravens" / "config.json"
        try:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8")) if cfg_path.exists() else {}
            active = cfg.get("active_ravens", [r["name"] for r in get_all_ravens()])
            metadata = cfg.get("raven_metadata", {})
            interval = input.get("interval_minutes") or metadata.get(name, {}).get("interval_minutes", 60)
            sector = input.get("sector") or metadata.get(name, {}).get("sector")

            if action == "activate" and name not in active:
                active.append(name)
            elif action == "deactivate" and name in active:
                active.remove(name)

            cfg["active_ravens"] = active
            # Update metadata
            if name not in metadata:
                metadata[name] = {}
            metadata[name]["interval_minutes"] = interval
            metadata[name]["sector"] = sector
            cfg["raven_metadata"] = metadata
            cfg_path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")

            # Dynamic job registration (Phase 5c)
            try:
                from backend.heartbeat.scheduler import get_heartbeat_scheduler
                scheduler = get_heartbeat_scheduler()
                if scheduler and scheduler.is_running:
                    if action == "activate":
                        scheduler.register_raven_job(name, interval)
                    else:
                        scheduler.reschedule_raven_job(name, 0)  # effectively removes
            except Exception:
                pass

            return {"success": True, "action": action, "name": name, "active_ravens": active}
        except Exception as e:
            return {"error": f"Failed to update config: {e}"}

    return {"error": f"Unknown action: {action}"}


async def execute_dispatch_raven(input: dict) -> dict[str, Any]:
    """Execute dispatch_raven tool — dispatches single Raven."""
    from backend.ravens.dispatcher import dispatch_raven

    name = input.get("name", "").lower().strip()
    task = input.get("task")
    urgent = bool(input.get("urgent", False))

    if not name:
        return {"error": "name is required"}

    try:
        report = await dispatch_raven(name, task=task, urgent=urgent)
        # Truncate for tool result size limit
        return _truncate_report(report)
    except Exception as e:
        logger.exception(f"dispatch_raven failed for {name}: {e}")
        return {"error": str(e)[:200], "raven": name}


async def execute_dispatch_all_ravens(input: dict) -> dict[str, Any]:
    """Execute dispatch_all_ravens tool — dispatches all active Ravens."""
    from backend.ravens.dispatcher import dispatch_all_ravens
    from backend.ravens.aggregator import run_aggregation

    focus = input.get("focus")
    force = bool(input.get("force", False))

    try:
        result = await dispatch_all_ravens(focus=focus, force=force)
        # Run aggregation immediately after
        aggregated = await run_aggregation()
        convergences = aggregated.get("convergences", [])

        return {
            "ravens_dispatched": result["ravens_dispatched"],
            "total_flagged": result["total_flagged"],
            "elapsed_seconds": result["elapsed_seconds"],
            "convergences": convergences[:10],
            "top_tickers": _extract_top_tickers(aggregated),
            "focus": focus,
        }
    except Exception as e:
        logger.exception(f"dispatch_all_ravens failed: {e}")
        return {"error": str(e)[:200]}


async def execute_list_ravens(input: dict) -> dict[str, Any]:
    """Execute list_ravens tool."""
    from backend.ravens.manager import get_all_ravens, get_active_ravens

    try:
        all_ravens = get_all_ravens()
        active = set(get_active_ravens())
        for r in all_ravens:
            r["active"] = r["name"] in active
        return {"ravens": all_ravens, "active_count": len(active)}
    except Exception as e:
        return {"error": str(e)[:200]}


async def execute_read_raven_report(input: dict) -> dict[str, Any]:
    """Execute read_raven_report tool."""
    from backend.ravens.manager import load_report

    name = input.get("name", "").lower().strip()
    if not name:
        return {"error": "name is required"}

    report = load_report(name)
    if not report:
        return {"error": f"No report found for Raven '{name}'. Dispatch it first."}

    return _truncate_report(report)


async def execute_get_raven_thesis(input: dict) -> dict[str, Any]:
    """Execute get_raven_thesis — consolidated raven research on a ticker (Phase 7a)."""
    from backend.ravens.aggregator import load_aggregated
    from backend.ravens.manager import load_report

    ticker = input.get("ticker", "").upper().strip()
    if not ticker:
        return {"error": "ticker is required"}

    aggregated = load_aggregated(max_age_hours=12.0)
    if not aggregated:
        return {"error": "No aggregated raven data. Dispatch ravens first."}

    all_flags = aggregated.get("all_flags", {})
    flag_data = all_flags.get(ticker)
    if not flag_data:
        return {"ticker": ticker, "found": False, "message": f"No ravens flagged {ticker}."}

    # Collect detailed info from each flagging raven's report
    raven_details = []
    for raven_flag in flag_data["ravens"]:
        raven_name = raven_flag["raven"]
        report = load_report(raven_name)
        top_ideas_for_ticker = []
        macro_notes = ""
        if report:
            macro_notes = report.get("macro_notes", "")[:200]
            for idea in report.get("top_ideas", []):
                if idea.get("ticker", "").upper() == ticker:
                    top_ideas_for_ticker.append(idea)
        raven_details.append({
            "raven": raven_name,
            "conviction": raven_flag["conviction"],
            "reason": raven_flag["reason"],
            "top_ideas": top_ideas_for_ticker[:2],
            "macro_notes": macro_notes,
        })

    # Check convergences
    convergences = aggregated.get("convergences", [])
    is_convergence = any(c["ticker"] == ticker for c in convergences)

    data_age_hours = 0.0
    try:
        from datetime import datetime, timezone
        ts_str = aggregated.get("updated_at", "").replace("Z", "+00:00")
        ts = datetime.fromisoformat(ts_str)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        data_age_hours = round((datetime.now(timezone.utc) - ts).total_seconds() / 3600, 1)
    except Exception:
        pass

    return {
        "ticker": ticker,
        "found": True,
        "raven_count": flag_data["count"],
        "avg_conviction": flag_data["avg_conviction"],
        "is_convergence": is_convergence,
        "ravens": raven_details,
        "data_age_hours": data_age_hours,
    }


RAVEN_TOOL_EXECUTORS: dict[str, Any] = {
    "manage_raven": execute_manage_raven,
    "dispatch_raven": execute_dispatch_raven,
    "dispatch_all_ravens": execute_dispatch_all_ravens,
    "list_ravens": execute_list_ravens,
    "read_raven_report": execute_read_raven_report,
    "get_raven_thesis": execute_get_raven_thesis,
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _truncate_report(report: dict[str, Any]) -> dict[str, Any]:
    """Truncate report fields to keep tool result under size limit."""
    result = dict(report)
    # Truncate long fields
    if "summary" in result and result["summary"]:
        result["summary"] = result["summary"][:500]
    if "macro_notes" in result and result["macro_notes"]:
        result["macro_notes"] = result["macro_notes"][:300]
    # Cap flagged list
    if "flagged" in result:
        result["flagged"] = result["flagged"][:15]
    if "top_ideas" in result:
        result["top_ideas"] = result["top_ideas"][:5]
    # Remove raw response if present
    result.pop("raw_response", None)
    return result


def _extract_top_tickers(aggregated: dict[str, Any]) -> list[str]:
    """Extract top tickers from aggregated data sorted by Raven count."""
    all_flags = aggregated.get("all_flags", {})
    sorted_tickers = sorted(
        all_flags.items(),
        key=lambda x: (-x[1]["count"], -x[1]["avg_conviction"]),
    )
    return [t for t, _ in sorted_tickers[:10]]
