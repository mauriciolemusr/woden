"""
Woden Trading Assistant - WebSocket Connection Manager

Manages WebSocket connections for real-time UI updates.
Extracted from main.py for clean module separation.
"""

import logging
from datetime import datetime, timezone
from typing import Any

from fastapi import WebSocket

logger = logging.getLogger("woden")


class WebSocketManager:
    """Manages WebSocket connections for real-time UI updates."""

    def __init__(self) -> None:
        self.active_connections: list[WebSocket] = []
        self.subscriptions: dict[WebSocket, set[str]] = {}

    async def connect(self, websocket: WebSocket) -> None:
        """Accept and register a new WebSocket connection."""
        await websocket.accept()
        self.active_connections.append(websocket)
        self.subscriptions[websocket] = set()
        logger.info(f"WebSocket connected. Total connections: {len(self.active_connections)}")

    def disconnect(self, websocket: WebSocket) -> None:
        """Remove a WebSocket connection."""
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)
        if websocket in self.subscriptions:
            del self.subscriptions[websocket]
        logger.info(f"WebSocket disconnected. Total connections: {len(self.active_connections)}")

    def subscribe(self, websocket: WebSocket, channels: list[str]) -> None:
        """Subscribe a connection to specified channels."""
        if websocket in self.subscriptions:
            self.subscriptions[websocket].update(channels)
            logger.debug(f"WebSocket subscribed to: {channels}")

    def unsubscribe(self, websocket: WebSocket, channels: list[str]) -> None:
        """Unsubscribe a connection from specified channels."""
        if websocket in self.subscriptions:
            self.subscriptions[websocket].difference_update(channels)

    async def broadcast(self, message: dict[str, Any], channel: str | None = None) -> None:
        """Broadcast a message to all connections (optionally filtered by channel)."""
        disconnected: list[WebSocket] = []
        for websocket in self.active_connections:
            # If channel specified, only send to subscribers
            if channel and websocket in self.subscriptions:
                if channel not in self.subscriptions[websocket]:
                    continue
            try:
                await websocket.send_json(message)
            except Exception:
                disconnected.append(websocket)

        # Clean up disconnected clients
        for ws in disconnected:
            self.disconnect(ws)

    async def broadcast_event(self, event_type: str, payload: dict[str, Any]) -> None:
        """
        Broadcast a typed agent event to all connected clients.

        Uses the v2 event schema:
        {
            "type": "tool_start" | "tool_end" | "thinking" | "response_chunk"
                   | "approval_required" | "heartbeat" | "system" | "error",
            "payload": { ... },
            "timestamp": "ISO 8601"
        }
        """
        message = {
            "type": event_type,
            "payload": payload,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        await self.broadcast(message)

    async def send_to_connection(self, websocket: WebSocket, message: dict[str, Any]) -> None:
        """Send a message to a specific connection."""
        try:
            await websocket.send_json(message)
        except Exception:
            self.disconnect(websocket)
