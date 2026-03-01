"""
Woden Trading Assistant - Messaging Tool Definitions

Claude tool_use schema and executor for sending Telegram messages.

Routes outbound messages via HTTP POST to the gateway's /api/telegram/send
endpoint, giving real delivery confirmation instead of fire-and-forget.
"""

import logging
import os
from typing import Any

import httpx

logger = logging.getLogger(__name__)

GATEWAY_API_URL = os.getenv("GATEWAY_API_URL", "http://gateway:18789")

# ---------------------------------------------------------------------------
# Tool schemas
# ---------------------------------------------------------------------------

SEND_TELEGRAM_SCHEMA: dict[str, Any] = {
    "name": "send_telegram_message",
    "description": "Send a message to the user via Telegram. Requires TELEGRAM_CHAT_ID env var to be set.",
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
    """Send a Telegram message via HTTP POST to the gateway."""
    if not chat_id:
        chat_id = input.get("chat_id", "")
    if not chat_id:
        chat_id = os.environ.get("TELEGRAM_CHAT_ID", "")
    if not chat_id:
        return {"error": "No Telegram chat_id available (set TELEGRAM_CHAT_ID)"}

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(
                f"{GATEWAY_API_URL}/api/telegram/send",
                json={"chatId": chat_id, "message": input["message"]},
            )
            data = response.json()
            if response.status_code == 200:
                return {"status": "sent", "recipient": chat_id}
            else:
                logger.error(f"Telegram send failed: {data}")
                return {"error": data.get("error", "Unknown error")}
    except Exception as e:
        logger.error(f"Telegram send exception: {e}")
        return {"error": str(e)}


MESSAGING_TOOL_EXECUTORS: dict[str, Any] = {
    "send_telegram_message": execute_send_telegram,
}
