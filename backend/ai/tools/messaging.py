"""
Woden Trading Assistant - Messaging Tool Definitions

Claude tool_use schema and executor for sending Telegram messages.

Routes outbound messages through the backend /ws broadcast.
The gateway's handleBackendMessage handler picks up message.outbound
events and delivers them via Telegram.
"""

import logging
import os
import time
from typing import Any
from uuid import uuid4

logger = logging.getLogger(__name__)

GATEWAY_API_URL = os.getenv("GATEWAY_API_URL", "http://gateway:18790")

# ---------------------------------------------------------------------------
# Tool schemas
# ---------------------------------------------------------------------------

SEND_TELEGRAM_SCHEMA: dict[str, Any] = {
    "name": "send_telegram_message",
    "description": "Send a message to the user via Telegram.",
    "input_schema": {
        "type": "object",
        "properties": {
            "message": {
                "type": "string",
                "description": "The message text to send",
            },
        },
        "required": ["message"],
    },
}

MESSAGING_TOOL_SCHEMAS = [SEND_TELEGRAM_SCHEMA]

# ---------------------------------------------------------------------------
# Executors
# ---------------------------------------------------------------------------


async def execute_send_telegram(input: dict, chat_id: str = "") -> dict:
    """Send a Telegram message via /ws broadcast to the gateway."""
    from backend.main import app_state

    ws = app_state.websocket_manager
    if not ws:
        return {"error": "WebSocket manager not available"}

    # Resolve chat_id: explicit param → input dict → TELEGRAM_CHAT_ID env
    if not chat_id:
        chat_id = input.get("chat_id", "")
    if not chat_id:
        chat_id = os.environ.get("TELEGRAM_CHAT_ID", "")
    if not chat_id:
        return {"error": "No Telegram chat_id available (set TELEGRAM_CHAT_ID)"}

    # Send via raw broadcast — gateway expects top-level {type, message}
    await ws.broadcast({
        "type": "message.outbound",
        "message": {
            "id": f"msg_{uuid4().hex[:12]}",
            "timestamp": int(time.time() * 1000),
            "platform": "telegram",
            "direction": "outbound",
            "recipientId": chat_id,
            "chatId": chat_id,
            "content": input["message"],
        },
    })

    return {"status": "sent", "recipient": chat_id}


MESSAGING_TOOL_EXECUTORS: dict[str, Any] = {
    "send_telegram_message": execute_send_telegram,
}
