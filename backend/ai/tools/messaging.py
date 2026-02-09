"""
Woden Trading Assistant - Messaging Tool Definitions

Claude tool_use schema and executor for sending WhatsApp messages.

Routes outbound messages through the backend /ws broadcast.
The gateway's handleBackendMessage handler picks up message.outbound
events and delivers them via WhatsApp.
"""

import logging
import os
import time
from typing import Any
from uuid import uuid4

import httpx

logger = logging.getLogger(__name__)

GATEWAY_API_URL = os.getenv("GATEWAY_API_URL", "http://gateway:18790")

# ---------------------------------------------------------------------------
# Tool schemas
# ---------------------------------------------------------------------------

SEND_WHATSAPP_SCHEMA: dict[str, Any] = {
    "name": "send_whatsapp_message",
    "description": "Send a message to the user via WhatsApp.",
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

MESSAGING_TOOL_SCHEMAS = [SEND_WHATSAPP_SCHEMA]

# ---------------------------------------------------------------------------
# Executors
# ---------------------------------------------------------------------------


async def execute_send_whatsapp(input: dict, chat_id: str = "") -> dict:
    """Send a WhatsApp message via /ws broadcast to the gateway."""
    from backend.main import app_state

    ws = app_state.websocket_manager
    if not ws:
        return {"error": "WebSocket manager not available"}

    # Resolve chat_id: explicit param → input dict → WHATSAPP_CHAT_ID env → derive from WHATSAPP_OWNER_PHONE
    if not chat_id:
        chat_id = input.get("chat_id", "")
    if not chat_id:
        chat_id = os.environ.get("WHATSAPP_CHAT_ID", "")
    if not chat_id:
        owner_phone = os.environ.get("WHATSAPP_OWNER_PHONE", "")
        if owner_phone:
            chat_id = owner_phone.lstrip("+")
            logger.info(f"Derived chat_id from WHATSAPP_OWNER_PHONE: {chat_id}")
    if not chat_id:
        return {"error": "No WhatsApp chat_id available (set WHATSAPP_CHAT_ID or WHATSAPP_OWNER_PHONE)"}

    # Normalize to JID format if needed
    if "@" not in chat_id:
        chat_id = f"{chat_id}@s.whatsapp.net"

    # Pre-check: verify WhatsApp is connected before attempting send
    try:
        async with httpx.AsyncClient(timeout=3.0) as client:
            resp = await client.get(f"{GATEWAY_API_URL}/api/whatsapp/status")
            status_data = resp.json()
            if not status_data.get("connected"):
                state = status_data.get("status", "unknown")
                return {"error": f"WhatsApp is not connected (status: {state})"}
    except Exception as e:
        # Gateway unreachable — log warning but proceed with broadcast
        # (gateway may recover by the time the WS message arrives)
        logger.warning(f"Could not check WhatsApp status: {e}")

    # Send via raw broadcast — gateway expects top-level {type, message}
    # NOT broadcast_event() which wraps in {type, payload, timestamp}
    await ws.broadcast({
        "type": "message.outbound",
        "message": {
            "id": f"msg_{uuid4().hex[:12]}",
            "timestamp": int(time.time() * 1000),
            "platform": "whatsapp",
            "direction": "outbound",
            "recipientId": chat_id,
            "chatId": chat_id,
            "content": input["message"],
        },
    })

    return {"status": "sent", "recipient": chat_id.split("@")[0]}


MESSAGING_TOOL_EXECUTORS: dict[str, Any] = {
    "send_whatsapp_message": execute_send_whatsapp,
}
