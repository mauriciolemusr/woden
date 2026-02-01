"""
Woden Trading Assistant - FastAPI Application Entry Point

This module provides the main FastAPI application with:
- Ordered startup/shutdown lifecycle
- All API routers wired
- WebSocket endpoint for real-time UI updates
"""

import asyncio
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, status
from fastapi.middleware.cors import CORSMiddleware

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("woden")


# =============================================================================
# Application State - Global singletons initialized during lifespan
# =============================================================================
class AppState:
    """Container for application-wide state and services."""

    def __init__(self) -> None:
        self.config: Any = None
        self.token_store: Any = None
        self.broker_client: Any = None
        self.quote_provider: Any = None
        self.ai_client: Any = None
        self.message_router: Any = None
        self.scheduler: Any = None
        self.websocket_manager: "WebSocketManager | None" = None
        self.startup_time: datetime | None = None
        self.is_ready: bool = False


app_state = AppState()


# =============================================================================
# WebSocket Connection Manager
# =============================================================================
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

    async def send_to_connection(self, websocket: WebSocket, message: dict[str, Any]) -> None:
        """Send a message to a specific connection."""
        try:
            await websocket.send_json(message)
        except Exception:
            self.disconnect(websocket)


# =============================================================================
# Lifespan - Ordered Startup and Shutdown
# =============================================================================
async def _startup_config() -> Any:
    """Load configuration."""
    logger.info("Loading configuration...")
    try:
        from backend.config import ConfigManager

        config = ConfigManager()
        await config.load()
        logger.info("✓ Configuration loaded")
        return config
    except ImportError:
        logger.warning("ConfigManager not available - using stub")
        return None


async def _startup_tokens(config: Any) -> Any:
    """Initialize token store."""
    logger.info("Initializing token store...")
    try:
        from backend.broker.token_store import TokenStore

        token_store = TokenStore(config)
        await token_store.initialize()
        logger.info("✓ Token store initialized")
        return token_store
    except ImportError:
        logger.warning("TokenStore not available - using stub")
        return None


async def _startup_broker(config: Any, token_store: Any) -> Any:
    """Initialize broker client."""
    logger.info("Initializing broker client...")
    try:
        from backend.broker.client import ETradeClient

        broker_client = ETradeClient(config, token_store)
        await broker_client.initialize()
        logger.info("✓ Broker client initialized")
        return broker_client
    except ImportError:
        logger.warning("ETradeClient not available - using stub")
        return None


async def _startup_market(config: Any, broker_client: Any) -> Any:
    """Initialize market data provider."""
    logger.info("Initializing market data provider...")
    try:
        from backend.market.quotes import QuoteProvider

        quote_provider = QuoteProvider(config, broker_client)
        await quote_provider.initialize()
        logger.info("✓ Market data provider initialized")
        return quote_provider
    except ImportError:
        logger.warning("QuoteProvider not available - using stub")
        return None


async def _startup_ai(config: Any) -> Any:
    """Initialize AI client."""
    logger.info("Initializing AI client...")
    try:
        from backend.ai.client import ClaudeClient

        ai_client = ClaudeClient(config)
        await ai_client.initialize()
        logger.info("✓ AI client initialized")
        return ai_client
    except ImportError:
        logger.warning("ClaudeClient not available - using stub")
        return None


async def _startup_gateway(config: Any) -> Any:
    """Initialize messaging gateway."""
    logger.info("Initializing messaging gateway...")
    try:
        from backend.messaging.router import MessageRouter

        message_router = MessageRouter(config)
        await message_router.initialize()
        logger.info("✓ Messaging gateway initialized")
        return message_router
    except ImportError:
        logger.warning("MessageRouter not available - using stub")
        return None


async def _startup_scheduler(config: Any) -> Any:
    """Initialize scheduler."""
    logger.info("Initializing scheduler...")
    try:
        from backend.coordinator.scheduler import TradingScheduler

        scheduler = TradingScheduler(config)
        await scheduler.start()
        logger.info("✓ Scheduler initialized")
        return scheduler
    except ImportError:
        logger.warning("TradingScheduler not available - using stub")
        return None


async def _shutdown_scheduler(scheduler: Any, timeout: float = 5.0) -> None:
    """Shutdown scheduler."""
    if scheduler is None:
        return
    logger.info("Stopping scheduler...")
    try:
        await asyncio.wait_for(scheduler.stop(), timeout=timeout)
        logger.info("✓ Scheduler stopped")
    except asyncio.TimeoutError:
        logger.warning("Scheduler shutdown timed out")
    except Exception as e:
        logger.error(f"Error stopping scheduler: {e}")


async def _shutdown_gateway(message_router: Any, timeout: float = 5.0) -> None:
    """Shutdown messaging gateway."""
    if message_router is None:
        return
    logger.info("Stopping messaging gateway...")
    try:
        await asyncio.wait_for(message_router.shutdown(), timeout=timeout)
        logger.info("✓ Messaging gateway stopped")
    except asyncio.TimeoutError:
        logger.warning("Gateway shutdown timed out")
    except Exception as e:
        logger.error(f"Error stopping gateway: {e}")


async def _shutdown_ai(ai_client: Any, timeout: float = 3.0) -> None:
    """Shutdown AI client."""
    if ai_client is None:
        return
    logger.info("Stopping AI client...")
    try:
        if hasattr(ai_client, "shutdown"):
            await asyncio.wait_for(ai_client.shutdown(), timeout=timeout)
        logger.info("✓ AI client stopped")
    except asyncio.TimeoutError:
        logger.warning("AI client shutdown timed out")
    except Exception as e:
        logger.error(f"Error stopping AI client: {e}")


async def _shutdown_market(quote_provider: Any, timeout: float = 3.0) -> None:
    """Shutdown market data provider."""
    if quote_provider is None:
        return
    logger.info("Stopping market data provider...")
    try:
        if hasattr(quote_provider, "shutdown"):
            await asyncio.wait_for(quote_provider.shutdown(), timeout=timeout)
        logger.info("✓ Market data provider stopped")
    except asyncio.TimeoutError:
        logger.warning("Market provider shutdown timed out")
    except Exception as e:
        logger.error(f"Error stopping market provider: {e}")


async def _shutdown_broker(broker_client: Any, timeout: float = 3.0) -> None:
    """Shutdown broker client."""
    if broker_client is None:
        return
    logger.info("Stopping broker client...")
    try:
        if hasattr(broker_client, "shutdown"):
            await asyncio.wait_for(broker_client.shutdown(), timeout=timeout)
        logger.info("✓ Broker client stopped")
    except asyncio.TimeoutError:
        logger.warning("Broker client shutdown timed out")
    except Exception as e:
        logger.error(f"Error stopping broker client: {e}")


async def _shutdown_tokens(token_store: Any, timeout: float = 2.0) -> None:
    """Shutdown token store."""
    if token_store is None:
        return
    logger.info("Stopping token store...")
    try:
        if hasattr(token_store, "shutdown"):
            await asyncio.wait_for(token_store.shutdown(), timeout=timeout)
        logger.info("✓ Token store stopped")
    except asyncio.TimeoutError:
        logger.warning("Token store shutdown timed out")
    except Exception as e:
        logger.error(f"Error stopping token store: {e}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Manage application lifespan with ordered startup and shutdown.

    Startup order:
    1. Configuration
    2. Token Store
    3. Broker Client
    4. Market Data
    5. AI Client
    6. Messaging Gateway
    7. Scheduler

    Shutdown order: Reverse of startup
    """
    logger.info("=" * 60)
    logger.info("WODEN TRADING ASSISTANT - STARTING UP")
    logger.info("=" * 60)

    # Initialize WebSocket manager first (always available)
    app_state.websocket_manager = WebSocketManager()

    # Ordered startup
    try:
        app_state.config = await _startup_config()
        app_state.token_store = await _startup_tokens(app_state.config)
        app_state.broker_client = await _startup_broker(app_state.config, app_state.token_store)
        app_state.quote_provider = await _startup_market(app_state.config, app_state.broker_client)
        app_state.ai_client = await _startup_ai(app_state.config)
        app_state.message_router = await _startup_gateway(app_state.config)
        app_state.scheduler = await _startup_scheduler(app_state.config)

        app_state.startup_time = datetime.now(timezone.utc)
        app_state.is_ready = True

        logger.info("=" * 60)
        logger.info("WODEN TRADING ASSISTANT - READY")
        logger.info("=" * 60)

        yield

    finally:
        logger.info("=" * 60)
        logger.info("WODEN TRADING ASSISTANT - SHUTTING DOWN")
        logger.info("=" * 60)

        app_state.is_ready = False

        # Ordered shutdown (reverse of startup)
        await _shutdown_scheduler(app_state.scheduler)
        await _shutdown_gateway(app_state.message_router)
        await _shutdown_ai(app_state.ai_client)
        await _shutdown_market(app_state.quote_provider)
        await _shutdown_broker(app_state.broker_client)
        await _shutdown_tokens(app_state.token_store)

        # Close all WebSocket connections
        if app_state.websocket_manager:
            for ws in app_state.websocket_manager.active_connections[:]:
                try:
                    await ws.close(code=status.WS_1001_GOING_AWAY)
                except Exception:
                    pass

        logger.info("=" * 60)
        logger.info("WODEN TRADING ASSISTANT - STOPPED")
        logger.info("=" * 60)


# =============================================================================
# FastAPI Application
# =============================================================================
app = FastAPI(
    title="Woden Trading Assistant",
    description="AI-powered trading assistant with E*Trade integration",
    version="1.0.0",
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
)

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# =============================================================================
# Import and Wire Routers
# =============================================================================
def _try_include_router(module_path: str, router_name: str, prefix: str, tags: list[str]) -> bool:
    """Attempt to import and include a router, logging if unavailable."""
    try:
        module = __import__(module_path, fromlist=[router_name])
        router = getattr(module, router_name)
        app.include_router(router, prefix=prefix, tags=tags)
        logger.info(f"✓ Loaded router: {module_path}.{router_name}")
        return True
    except (ImportError, AttributeError) as e:
        logger.warning(f"Router not available: {module_path}.{router_name} - {e}")
        return False


# Wire all routers - these will be populated by other agents
_try_include_router("backend.api.auth_router", "router", "/api/auth", ["Authentication"])
_try_include_router("backend.api.trade_router", "router", "/api/trades", ["Trades"])
_try_include_router("backend.api.position_router", "router", "/api/positions", ["Positions"])
_try_include_router("backend.api.market_router", "router", "/api/market", ["Market"])
_try_include_router("backend.api.health_router", "router", "/api/health", ["Health"])


# =============================================================================
# Core API Endpoints
# =============================================================================
@app.get("/")
async def root() -> dict[str, str]:
    """Root endpoint with basic info."""
    return {
        "service": "Woden Trading Assistant",
        "version": "1.0.0",
        "status": "ready" if app_state.is_ready else "starting",
    }


@app.get("/api/status")
async def get_status() -> dict[str, Any]:
    """Get comprehensive system status."""
    uptime_seconds = 0
    if app_state.startup_time:
        uptime_seconds = (datetime.now(timezone.utc) - app_state.startup_time).total_seconds()

    return {
        "status": "ready" if app_state.is_ready else "starting",
        "uptime_seconds": int(uptime_seconds),
        "startup_time": app_state.startup_time.isoformat() if app_state.startup_time else None,
        "services": {
            "config": app_state.config is not None,
            "broker": app_state.broker_client is not None,
            "market": app_state.quote_provider is not None,
            "ai": app_state.ai_client is not None,
            "messaging": app_state.message_router is not None,
            "scheduler": app_state.scheduler is not None,
        },
        "websocket_connections": (
            len(app_state.websocket_manager.active_connections)
            if app_state.websocket_manager
            else 0
        ),
    }


# =============================================================================
# WebSocket Endpoint for UI
# =============================================================================
@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket) -> None:
    """
    WebSocket endpoint for real-time UI updates.

    Message Protocol:
    - Client sends: {"type": "subscribe", "channels": ["portfolio", "positions", ...]}
    - Client sends: {"type": "unsubscribe", "channels": ["logs"]}
    - Client sends: {"type": "confirm_proposal", "proposalId": "xxx"}
    - Client sends: {"type": "reject_proposal", "proposalId": "xxx", "reason": "..."}

    Server broadcasts:
    - {"type": "portfolio.update", "data": {...}}
    - {"type": "position.update", "data": {...}}
    - {"type": "proposal.created", "data": {...}}
    - {"type": "system.status", "data": {...}}
    - etc.
    """
    if not app_state.websocket_manager:
        await websocket.close(code=status.WS_1013_TRY_AGAIN_LATER)
        return

    await app_state.websocket_manager.connect(websocket)

    # Send initial status
    await websocket.send_json(
        {
            "type": "system.status",
            "data": {
                "brokerConnected": app_state.broker_client is not None,
                "claudeConnected": app_state.ai_client is not None,
                "gatewayConnected": app_state.message_router is not None,
                "tradingMode": "supervised",  # Default mode
            },
        }
    )

    try:
        while True:
            data = await websocket.receive_json()
            await _handle_websocket_message(websocket, data)
    except WebSocketDisconnect:
        app_state.websocket_manager.disconnect(websocket)
    except Exception as e:
        logger.error(f"WebSocket error: {e}")
        app_state.websocket_manager.disconnect(websocket)


async def _handle_websocket_message(websocket: WebSocket, data: dict[str, Any]) -> None:
    """Handle incoming WebSocket messages."""
    msg_type = data.get("type", "")

    if msg_type == "subscribe":
        channels = data.get("channels", [])
        if app_state.websocket_manager:
            app_state.websocket_manager.subscribe(websocket, channels)
        await websocket.send_json({"type": "subscribed", "channels": channels})

    elif msg_type == "unsubscribe":
        channels = data.get("channels", [])
        if app_state.websocket_manager:
            app_state.websocket_manager.unsubscribe(websocket, channels)
        await websocket.send_json({"type": "unsubscribed", "channels": channels})

    elif msg_type == "confirm_proposal":
        proposal_id = data.get("proposalId")
        if proposal_id:
            # Delegate to trading engine (stub for now)
            logger.info(f"Proposal confirmed via WebSocket: {proposal_id}")
            await websocket.send_json(
                {"type": "proposal.confirmed", "data": {"id": proposal_id}}
            )

    elif msg_type == "reject_proposal":
        proposal_id = data.get("proposalId")
        reason = data.get("reason", "")
        if proposal_id:
            logger.info(f"Proposal rejected via WebSocket: {proposal_id} - {reason}")
            await websocket.send_json(
                {"type": "proposal.rejected", "data": {"id": proposal_id, "reason": reason}}
            )

    elif msg_type == "close_position":
        position_id = data.get("positionId")
        percentage = data.get("percentage", 100)
        if position_id:
            logger.info(f"Close position request: {position_id} ({percentage}%)")
            # Delegate to position manager (stub for now)

    elif msg_type == "update_stop":
        position_id = data.get("positionId")
        new_stop = data.get("newStop")
        if position_id and new_stop:
            logger.info(f"Update stop request: {position_id} -> {new_stop}")
            # Delegate to position manager (stub for now)

    elif msg_type == "request_analysis":
        symbol = data.get("symbol")
        if symbol:
            logger.info(f"Analysis request for: {symbol}")
            # Delegate to AI analyst (stub for now)

    elif msg_type == "trigger_reflection":
        logger.info("Manual reflection trigger requested")
        # Delegate to evolution engine (stub for now)

    elif msg_type == "ping":
        await websocket.send_json({"type": "pong", "timestamp": datetime.now(timezone.utc).isoformat()})

    else:
        logger.warning(f"Unknown WebSocket message type: {msg_type}")


# =============================================================================
# Broadcast Helpers (for use by other modules)
# =============================================================================
async def broadcast_portfolio_update(data: dict[str, Any]) -> None:
    """Broadcast portfolio update to all subscribers."""
    if app_state.websocket_manager:
        await app_state.websocket_manager.broadcast(
            {"type": "portfolio.update", "data": data}, channel="portfolio"
        )


async def broadcast_position_update(data: dict[str, Any]) -> None:
    """Broadcast position update to all subscribers."""
    if app_state.websocket_manager:
        await app_state.websocket_manager.broadcast(
            {"type": "position.update", "data": data}, channel="positions"
        )


async def broadcast_proposal(event_type: str, data: dict[str, Any]) -> None:
    """Broadcast proposal event to all subscribers."""
    if app_state.websocket_manager:
        await app_state.websocket_manager.broadcast(
            {"type": f"proposal.{event_type}", "data": data}, channel="proposals"
        )


async def broadcast_trade_executed(data: dict[str, Any]) -> None:
    """Broadcast trade execution to all subscribers."""
    if app_state.websocket_manager:
        await app_state.websocket_manager.broadcast(
            {"type": "trade.executed", "data": data}, channel="trades"
        )


async def broadcast_system_alert(level: str, message: str, source: str) -> None:
    """Broadcast system alert to all connections."""
    if app_state.websocket_manager:
        await app_state.websocket_manager.broadcast(
            {"type": "system.alert", "data": {"level": level, "message": message, "source": source}}
        )


async def broadcast_log_entry(level: str, category: str, message: str) -> None:
    """Broadcast log entry to log subscribers."""
    if app_state.websocket_manager:
        await app_state.websocket_manager.broadcast(
            {
                "type": "log.entry",
                "data": {
                    "level": level,
                    "category": category,
                    "message": message,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                },
            },
            channel="logs",
        )


# =============================================================================
# Main Entry Point
# =============================================================================
def main() -> None:
    """Run the Woden Trading Assistant."""
    import uvicorn

    uvicorn.run(
        "backend.main:app",
        host="0.0.0.0",
        port=8765,
        reload=False,
        log_level="info",
    )


if __name__ == "__main__":
    main()
