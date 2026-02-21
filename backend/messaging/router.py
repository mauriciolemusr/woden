"""
Message Router for Woden Trading Assistant

Handles WebSocket communication with the TypeScript messaging gateway,
routing messages between the backend and messaging platforms.
"""

import asyncio
import json
import logging
import os
from datetime import datetime
from enum import Enum
from typing import Any, Callable, Optional
from dataclasses import dataclass, field
from uuid import uuid4

import websockets
from websockets.exceptions import ConnectionClosed

from .session import SessionManager
from .formatters import (
    format_trade_proposal,
    format_execution_result,
    format_position_alert,
    format_system_notification
)

logger = logging.getLogger(__name__)


class Platform(str, Enum):
    """Supported messaging platforms."""
    WHATSAPP = "whatsapp"
    DISCORD = "discord"
    TELEGRAM = "telegram"
    WEB = "web"


class ConnectionStatus(str, Enum):
    """Platform connection status."""
    CONNECTED = "connected"
    CONNECTING = "connecting"
    DISCONNECTED = "disconnected"
    ERROR = "error"


@dataclass
class PlatformStatus:
    """Status of a messaging platform."""
    platform: Platform
    status: ConnectionStatus
    last_seen: Optional[datetime] = None
    error: Optional[str] = None


@dataclass
class InboundMessage:
    """Message received from a platform."""
    id: str
    timestamp: datetime
    platform: Platform
    sender_id: str
    sender_name: Optional[str]
    chat_id: str
    content: str
    reply_to_id: Optional[str] = None
    metadata: dict = field(default_factory=dict)


@dataclass
class OutboundMessage:
    """Message to send to a platform."""
    id: str
    timestamp: datetime
    platform: Platform
    recipient_id: str
    chat_id: str
    content: str
    reply_to_id: Optional[str] = None


@dataclass
class ConfirmationResponse:
    """Trade confirmation response from user."""
    proposal_id: str
    confirmed: bool
    sender_id: str
    platform: Platform
    modified_quantity: Optional[int] = None
    timestamp: datetime = field(default_factory=datetime.now)


# Type aliases for callbacks
MessageCallback = Callable[[InboundMessage], None]
ConfirmationCallback = Callable[[ConfirmationResponse], None]


class MessageRouter:
    """
    Manages WebSocket communication with the messaging gateway.

    Handles:
    - Connection management with automatic reconnection
    - Platform status tracking
    - Message routing (inbound and outbound)
    - Confirmation handling
    """

    def __init__(
        self,
        gateway_url: str = "ws://localhost:18789",
        reconnect_interval: float = 5.0,
        max_reconnect_attempts: int = 10
    ):
        self.gateway_url = gateway_url
        self.reconnect_interval = reconnect_interval
        self.max_reconnect_attempts = max_reconnect_attempts

        self._websocket: Optional[websockets.WebSocketClientProtocol] = None
        self._connected = False
        self._shutting_down = False
        self._reconnect_attempts = 0
        self._message_queue: asyncio.Queue = asyncio.Queue()

        # Platform statuses
        self._platform_statuses: dict[Platform, PlatformStatus] = {}

        # Callbacks
        self._message_callbacks: list[MessageCallback] = []
        self._confirmation_callbacks: list[ConfirmationCallback] = []

        # Session manager
        self._session_manager = SessionManager()

        # Background tasks
        self._tasks: list[asyncio.Task] = []

    async def start(self) -> None:
        """Start the message router."""
        logger.info("Starting message router")
        self._shutting_down = False

        # Start connection task
        connect_task = asyncio.create_task(self._connection_loop())
        self._tasks.append(connect_task)

        # Start message sender task
        sender_task = asyncio.create_task(self._message_sender_loop())
        self._tasks.append(sender_task)

    async def stop(self) -> None:
        """Stop the message router."""
        logger.info("Stopping message router")
        self._shutting_down = True

        # Cancel all tasks
        for task in self._tasks:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

        self._tasks.clear()

        # Close WebSocket
        if self._websocket:
            await self._websocket.close()
            self._websocket = None

        self._connected = False

    async def _connection_loop(self) -> None:
        """Maintain connection to the gateway."""
        while not self._shutting_down:
            try:
                await self._connect()
                await self._receive_loop()
            except ConnectionClosed as e:
                logger.warning(f"Gateway connection closed: {e}")
            except Exception as e:
                logger.error(f"Gateway connection error: {e}")

            self._connected = False

            if not self._shutting_down:
                self._reconnect_attempts += 1
                if self._reconnect_attempts > self.max_reconnect_attempts:
                    logger.error("Max reconnection attempts reached")
                    break

                delay = self.reconnect_interval * min(self._reconnect_attempts, 5)
                logger.info(f"Reconnecting in {delay}s (attempt {self._reconnect_attempts})")
                await asyncio.sleep(delay)

    async def _connect(self) -> None:
        """Connect to the gateway."""
        logger.info(f"Connecting to gateway at {self.gateway_url}")

        self._websocket = await websockets.connect(
            self.gateway_url,
            ping_interval=30,
            ping_timeout=10
        )

        self._connected = True
        self._reconnect_attempts = 0
        logger.info("Connected to gateway")

        # Send backend connected message
        await self._send({
            "type": "backend.connected",
            "backendVersion": "1.0.0",
            "timestamp": int(datetime.now().timestamp() * 1000)
        })

    async def _receive_loop(self) -> None:
        """Receive and process messages from gateway."""
        if not self._websocket:
            return

        async for message in self._websocket:
            try:
                data = json.loads(message)
                await self._handle_message(data)
            except json.JSONDecodeError as e:
                logger.error(f"Invalid JSON from gateway: {e}")
            except Exception as e:
                logger.error(f"Error handling gateway message: {e}")

    async def _handle_message(self, data: dict[str, Any]) -> None:
        """Handle a message from the gateway."""
        msg_type = data.get("type")

        if msg_type == "gateway.connect":
            await self._handle_gateway_connect(data)

        elif msg_type == "gateway.disconnect":
            await self._handle_gateway_disconnect(data)

        elif msg_type == "platform.status":
            await self._handle_platform_status(data)

        elif msg_type == "message.inbound":
            await self._handle_inbound_message(data)

        elif msg_type == "confirmation.response":
            await self._handle_confirmation_response(data)

        elif msg_type == "ping":
            await self._send({
                "type": "pong",
                "timestamp": int(datetime.now().timestamp() * 1000)
            })

        else:
            logger.warning(f"Unknown message type from gateway: {msg_type}")

    async def _handle_gateway_connect(self, data: dict[str, Any]) -> None:
        """Handle gateway connection notification."""
        gateway_id = data.get("gatewayId")
        platforms = data.get("platforms", [])
        logger.info(f"Gateway connected: {gateway_id}, platforms: {platforms}")

    async def _handle_gateway_disconnect(self, data: dict[str, Any]) -> None:
        """Handle gateway disconnection notification."""
        gateway_id = data.get("gatewayId")
        reason = data.get("reason")
        logger.info(f"Gateway disconnected: {gateway_id}, reason: {reason}")

    async def _handle_platform_status(self, data: dict[str, Any]) -> None:
        """Handle platform status update."""
        status_data = data.get("status", {})
        platform = Platform(status_data.get("platform"))
        status = ConnectionStatus(status_data.get("status"))

        self._platform_statuses[platform] = PlatformStatus(
            platform=platform,
            status=status,
            last_seen=datetime.now(),
            error=status_data.get("error")
        )

        logger.info(f"Platform status update: {platform.value} -> {status.value}")

    async def _handle_inbound_message(self, data: dict[str, Any]) -> None:
        """Handle inbound message from a platform."""
        msg_data = data.get("message", {})

        message = InboundMessage(
            id=msg_data.get("id"),
            timestamp=datetime.fromtimestamp(msg_data.get("timestamp", 0) / 1000),
            platform=Platform(msg_data.get("platform")),
            sender_id=msg_data.get("senderId"),
            sender_name=msg_data.get("senderName"),
            chat_id=msg_data.get("chatId"),
            content=msg_data.get("content"),
            reply_to_id=msg_data.get("replyToId"),
            metadata=msg_data.get("metadata", {})
        )

        logger.info(
            f"Inbound message from {message.platform.value}: "
            f"{message.sender_id} - {message.content[:50]}..."
        )

        # Update session
        self._session_manager.update_session(
            platform=message.platform,
            user_id=message.sender_id,
            chat_id=message.chat_id
        )

        # Notify callbacks
        for callback in self._message_callbacks:
            try:
                callback(message)
            except Exception as e:
                logger.error(f"Message callback error: {e}")

    async def _handle_confirmation_response(self, data: dict[str, Any]) -> None:
        """Handle trade confirmation response."""
        response = ConfirmationResponse(
            proposal_id=data.get("proposalId"),
            confirmed=data.get("confirmed", False),
            sender_id=data.get("senderId"),
            platform=Platform(data.get("platform")),
            modified_quantity=data.get("modifiedQuantity"),
            timestamp=datetime.fromtimestamp(data.get("timestamp", 0) / 1000)
        )

        logger.info(
            f"Confirmation response for {response.proposal_id}: "
            f"{'confirmed' if response.confirmed else 'rejected'} "
            f"by {response.sender_id} on {response.platform.value}"
        )

        # Notify callbacks
        for callback in self._confirmation_callbacks:
            try:
                callback(response)
            except Exception as e:
                logger.error(f"Confirmation callback error: {e}")

    async def _message_sender_loop(self) -> None:
        """Send queued messages to gateway."""
        while not self._shutting_down:
            try:
                message = await asyncio.wait_for(
                    self._message_queue.get(),
                    timeout=1.0
                )

                if self._connected and self._websocket:
                    await self._send(message)
                else:
                    # Re-queue if not connected
                    await self._message_queue.put(message)
                    await asyncio.sleep(0.5)

            except asyncio.TimeoutError:
                continue
            except Exception as e:
                logger.error(f"Message sender error: {e}")

    async def _send(self, data: dict[str, Any]) -> None:
        """Send a message to the gateway."""
        if not self._websocket:
            logger.warning("Cannot send - not connected")
            return

        try:
            await self._websocket.send(json.dumps(data))
        except Exception as e:
            logger.error(f"Failed to send to gateway: {e}")
            raise

    # Public API

    def register_message_callback(self, callback: MessageCallback) -> None:
        """Register a callback for inbound messages."""
        self._message_callbacks.append(callback)

    def register_confirmation_callback(self, callback: ConfirmationCallback) -> None:
        """Register a callback for confirmation responses."""
        self._confirmation_callbacks.append(callback)

    async def send_message(
        self,
        platform: Platform,
        recipient_id: str,
        chat_id: str,
        content: str,
        reply_to_id: Optional[str] = None
    ) -> str:
        """Send a message to a platform."""
        message_id = f"msg_{uuid4().hex[:12]}"

        message = {
            "type": "message.outbound",
            "message": {
                "id": message_id,
                "timestamp": int(datetime.now().timestamp() * 1000),
                "platform": platform.value,
                "direction": "outbound",
                "recipientId": recipient_id,
                "chatId": chat_id,
                "content": content,
                "replyToId": reply_to_id
            }
        }

        await self._message_queue.put(message)
        logger.debug(f"Queued outbound message: {message_id}")

        return message_id

    async def send_trade_proposal(
        self,
        proposal_id: str,
        symbol: str,
        side: str,
        quantity: int,
        price: Optional[float],
        confidence: float,
        reasoning: str,
        expires_at: datetime,
        recipients: list[tuple[Platform, str]]  # (platform, chat_id)
    ) -> None:
        """Send a trade proposal notification to recipients."""
        content = format_trade_proposal(
            proposal_id=proposal_id,
            symbol=symbol,
            side=side,
            quantity=quantity,
            price=price,
            confidence=confidence,
            reasoning=reasoning,
            expires_at=expires_at
        )

        notification = {
            "type": "notification.send",
            "notification": {
                "type": "trade_proposal",
                "proposalId": proposal_id,
                "symbol": symbol,
                "side": side,
                "quantity": quantity,
                "price": price,
                "confidence": confidence,
                "reasoning": reasoning,
                "expiresAt": int(expires_at.timestamp() * 1000)
            },
            "recipients": [
                {"platform": p.value, "chatId": c}
                for p, c in recipients
            ],
            "timestamp": int(datetime.now().timestamp() * 1000)
        }

        await self._message_queue.put(notification)
        logger.info(f"Sent trade proposal {proposal_id} to {len(recipients)} recipients")

    async def forward_proposal_to_telegram(
        self,
        proposal_id: str,
        tool_input: dict[str, Any],
    ) -> None:
        """
        Forward an unanswered trade proposal to Telegram.

        Called by ApprovalGate's timer when no UI response is received
        within MOBILE_FORWARD_DELAY_MINUTES.
        """
        telegram_chat_id = os.environ.get("TELEGRAM_CHAT_ID", "")
        if not telegram_chat_id:
            logger.warning(
                "Cannot forward proposal to Telegram: TELEGRAM_CHAT_ID not set"
            )
            return

        # Build plain-text message
        ticker = tool_input.get("ticker", "???")
        action = tool_input.get("action", "trade").upper()
        quantity = tool_input.get("quantity", "?")
        order_type = tool_input.get("order_type", "market")
        limit_price = tool_input.get("limit_price")
        stop_loss = tool_input.get("stop_loss")
        take_profit = tool_input.get("take_profit")
        confidence = tool_input.get("confidence")

        lines = [
            f"TRADE PROPOSAL [{proposal_id[:8]}]",
            f"{action} {quantity} {ticker} ({order_type})",
        ]
        if limit_price:
            lines.append(f"Price: ${limit_price:,.2f}")
        if stop_loss:
            lines.append(f"Stop: ${stop_loss:,.2f}")
        if take_profit:
            lines.append(f"Target: ${take_profit:,.2f}")
        if confidence is not None:
            lines.append(f"Confidence: {confidence * 100:.0f}%")
        lines.append("")
        lines.append("Reply Y to approve, N to reject")

        content = "\n".join(lines)

        import time
        from uuid import uuid4
        from backend.main import app_state

        ws = app_state.websocket_manager
        if ws:
            await ws.broadcast({
                "type": "message.outbound",
                "message": {
                    "id": f"prop_{uuid4().hex[:12]}",
                    "timestamp": int(time.time() * 1000),
                    "platform": "telegram",
                    "direction": "outbound",
                    "recipientId": telegram_chat_id,
                    "chatId": telegram_chat_id,
                    "content": content,
                },
            })
            logger.info(f"Forwarded proposal {proposal_id[:8]} to Telegram")
        else:
            logger.warning("Cannot forward proposal: WebSocket manager not available")

    async def send_execution_result(
        self,
        proposal_id: str,
        order_id: str,
        symbol: str,
        side: str,
        quantity: int,
        executed_price: float,
        recipients: list[tuple[Platform, str]]
    ) -> None:
        """Send trade execution result notification."""
        notification = {
            "type": "notification.send",
            "notification": {
                "type": "trade_executed",
                "proposalId": proposal_id,
                "orderId": order_id,
                "symbol": symbol,
                "side": side,
                "quantity": quantity,
                "executedPrice": executed_price,
                "executedAt": int(datetime.now().timestamp() * 1000)
            },
            "recipients": [
                {"platform": p.value, "chatId": c}
                for p, c in recipients
            ],
            "timestamp": int(datetime.now().timestamp() * 1000)
        }

        await self._message_queue.put(notification)
        logger.info(f"Sent execution result for {proposal_id}")

    async def send_position_alert(
        self,
        alert_type: str,
        symbol: str,
        current_price: float,
        trigger_price: float,
        recipients: list[tuple[Platform, str]],
        position_id: Optional[str] = None
    ) -> None:
        """Send position alert notification."""
        notification = {
            "type": "notification.send",
            "notification": {
                "type": "position_alert",
                "alertType": alert_type,
                "symbol": symbol,
                "currentPrice": current_price,
                "triggerPrice": trigger_price,
                "positionId": position_id
            },
            "recipients": [
                {"platform": p.value, "chatId": c}
                for p, c in recipients
            ],
            "timestamp": int(datetime.now().timestamp() * 1000)
        }

        await self._message_queue.put(notification)
        logger.info(f"Sent position alert for {symbol}")

    async def send_system_notification(
        self,
        level: str,
        title: str,
        message: str,
        recipients: list[tuple[Platform, str]],
        source: Optional[str] = None
    ) -> None:
        """Send system notification."""
        notification = {
            "type": "notification.send",
            "notification": {
                "type": "system_notification",
                "level": level,
                "title": title,
                "message": message,
                "source": source
            },
            "recipients": [
                {"platform": p.value, "chatId": c}
                for p, c in recipients
            ],
            "timestamp": int(datetime.now().timestamp() * 1000)
        }

        await self._message_queue.put(notification)
        logger.info(f"Sent system notification: {title}")

    async def broadcast(
        self,
        content: str,
        platforms: Optional[list[Platform]] = None
    ) -> None:
        """Broadcast a message to all connected platforms."""
        if platforms is None:
            platforms = list(Platform)

        broadcast = {
            "type": "broadcast.send",
            "content": content,
            "platforms": [p.value for p in platforms],
            "timestamp": int(datetime.now().timestamp() * 1000)
        }

        await self._message_queue.put(broadcast)
        logger.info(f"Broadcast message to {len(platforms)} platforms")

    def get_platform_status(self, platform: Platform) -> Optional[PlatformStatus]:
        """Get the status of a platform."""
        return self._platform_statuses.get(platform)

    def get_all_platform_statuses(self) -> dict[Platform, PlatformStatus]:
        """Get all platform statuses."""
        return dict(self._platform_statuses)

    def is_connected(self) -> bool:
        """Check if connected to gateway."""
        return self._connected

    @property
    def session_manager(self) -> SessionManager:
        """Get the session manager."""
        return self._session_manager
