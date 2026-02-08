"""
Woden v2 - Heartbeat Feed Publisher

Takes heartbeat results and publishes them to the living feed:
1. Broadcasts via WebSocket so the UI updates in real time
2. Saves to conversation_messages DB table with message_type='heartbeat'

Every autonomous Woden activity flows through here so the user
sees it in the conversation stream, clearly tagged as heartbeat-sourced.
"""

import logging
import uuid
from datetime import datetime, timezone
from typing import Any

from backend.db.connection import get_db
from backend.db.repositories.conversation_repo import ConversationRepository

logger = logging.getLogger("woden.heartbeat")

# Heartbeat source tags — used to label autonomous messages in the feed
HEARTBEAT_SOURCES = {
    "morning_scan": "heartbeat_morning_scan",
    "position_check": "heartbeat_position_check",
    "eod_review": "heartbeat_eod_review",
    "research": "heartbeat_research",
    "daily_suggestion": "heartbeat_daily_suggestion",
}

# Human-readable headers for each heartbeat source
_SOURCE_HEADERS = {
    "heartbeat_morning_scan": "Morning Market Scan",
    "heartbeat_position_check": "Position Check",
    "heartbeat_eod_review": "End-of-Day Review",
    "heartbeat_research": "Research Update",
    "heartbeat_daily_suggestion": "Daily Trade Suggestion",
}

# Re-use the chat_router's single-user session.
# Heartbeat messages share the same conversation feed.
_heartbeat_session_id: uuid.UUID | None = None


def _get_session_id() -> uuid.UUID:
    """Get the shared session ID from the chat router (single-user model)."""
    global _heartbeat_session_id
    if _heartbeat_session_id is not None:
        return _heartbeat_session_id
    try:
        from backend.api.chat_router import _session_id
        _heartbeat_session_id = _session_id
        return _heartbeat_session_id
    except ImportError:
        # Chat router not available — create our own session
        _heartbeat_session_id = uuid.uuid4()
        return _heartbeat_session_id


def _get_ws_manager():
    """Get the WebSocket manager from app state (lazy to avoid circular imports)."""
    try:
        from backend.main import app_state
        return app_state.websocket_manager
    except ImportError:
        return None


def _format_header(source: str) -> str:
    """Get the human-readable header for a heartbeat source."""
    return _SOURCE_HEADERS.get(source, "Woden Heartbeat")


async def publish_heartbeat_message(
    content: str,
    source: str,
    metadata: dict[str, Any] | None = None,
) -> str | None:
    """
    Publish a heartbeat message to the living feed.

    This is the main entry point for all heartbeat-generated content.
    It broadcasts over WebSocket AND persists to the DB so the message
    appears in conversation history.

    Args:
        content: The message text Woden wants to share.
        source: One of the HEARTBEAT_SOURCES values (e.g. 'heartbeat_morning_scan').
        metadata: Optional extra data (symbols scanned, trigger details, etc.)

    Returns:
        The message ID as a string, or None if saving failed.
    """
    session_id = _get_session_id()
    header = _format_header(source)

    # Build metadata with heartbeat-specific fields
    msg_metadata = {
        "source": source,
        "header": header,
        "autonomous": True,
        **(metadata or {}),
    }

    # 1. Save to database
    message_id: str | None = None
    try:
        async with get_db() as session:
            repo = ConversationRepository(session)
            msg = await repo.add_message(
                session_id=session_id,
                role="assistant",
                message_type="heartbeat",
                content=content,
                metadata=msg_metadata,
            )
            message_id = str(msg.id)
    except Exception as e:
        logger.error(f"Failed to save heartbeat message to DB: {e}")

    # 2. Broadcast over WebSocket
    ws = _get_ws_manager()
    if ws:
        try:
            await ws.broadcast_event("heartbeat", {
                "message_id": message_id,
                "source": source,
                "header": header,
                "content": content,
                "autonomous": True,
                **(metadata or {}),
            })
        except Exception as e:
            logger.error(f"Failed to broadcast heartbeat event: {e}")

    logger.info(f"Heartbeat published [{source}]: {content[:80]}...")
    return message_id


async def publish_heartbeat_results(
    source: str,
    summary: str,
    details: dict[str, Any] | None = None,
    suggestions: list[dict[str, Any]] | None = None,
) -> str | None:
    """
    Higher-level publisher for structured heartbeat results.

    Formats the output into a clean, readable message for the feed
    and includes structured data in metadata for the frontend to render.

    Args:
        source: Heartbeat source tag.
        summary: One-line summary of what Woden found.
        details: Structured data (positions checked, signals found, etc.)
        suggestions: Trade suggestions, if any.

    Returns:
        The message ID as a string, or None if saving failed.
    """
    # Build readable content
    content = summary

    if suggestions:
        content += "\n\n"
        for i, s in enumerate(suggestions, 1):
            symbol = s.get("symbol", "???")
            action = s.get("action", "watch")
            reason = s.get("reason", "")
            content += f"{i}. **{symbol}** — {action}"
            if reason:
                content += f" ({reason})"
            content += "\n"

    metadata = {}
    if details:
        metadata["details"] = details
    if suggestions:
        metadata["suggestions"] = suggestions

    return await publish_heartbeat_message(
        content=content,
        source=source,
        metadata=metadata,
    )


async def publish_heartbeat_error(
    source: str,
    error: str,
) -> None:
    """
    Publish a heartbeat error to the feed.

    Errors are logged but kept concise in the feed to avoid noise.
    """
    ws = _get_ws_manager()
    if ws:
        try:
            await ws.broadcast_event("heartbeat", {
                "source": source,
                "header": f"{_format_header(source)} - Error",
                "content": f"Heartbeat encountered an issue: {error}",
                "autonomous": True,
                "error": True,
            })
        except Exception:
            pass

    logger.warning(f"Heartbeat error [{source}]: {error}")
