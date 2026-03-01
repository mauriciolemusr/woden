"""
Woden Trading Assistant - FastAPI Application Entry Point

This module provides the main FastAPI application with:
- Ordered startup/shutdown lifecycle
- All API routers wired
- WebSocket endpoint for real-time UI updates
"""

import asyncio
import logging
import sys
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any

from dotenv import load_dotenv
load_dotenv()  # Load .env before any config imports

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import select, desc
from sqlalchemy.orm import selectinload

# When run as `python -m backend.main`, this module is loaded as "__main__".
# Register it under "backend.main" too so that `from backend.main import ...`
# in other modules finds the *already-loaded* module instead of reimporting it
# (which would re-execute all router registrations and other side effects).
if __name__ == "__main__":
    sys.modules.setdefault("backend.main", sys.modules[__name__])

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
        self.heartbeat: Any = None
        self.websocket_manager: "WebSocketManager | None" = None
        self.approval_gate: Any = None
        self.alert_service: Any = None
        self.startup_time: datetime | None = None
        self.is_ready: bool = False


app_state = AppState()

# Reference to the currently running agent task — used by the "stop" handler
_current_agent_task: "asyncio.Task | None" = None


# =============================================================================
# WebSocket Connection Manager (extracted to backend/api/websocket_manager.py)
# =============================================================================
from backend.api.websocket_manager import WebSocketManager


# =============================================================================
# Lifespan - Ordered Startup and Shutdown
# =============================================================================
async def _startup_database() -> bool:
    """Initialize database connection pool."""
    logger.info("Initializing database connection...")
    try:
        from backend.db import init_db

        await init_db()
        logger.info("Database connected")
        return True
    except ImportError:
        logger.warning("Database module not available - skipping")
        return False
    except Exception as e:
        logger.error(f"Database connection failed: {e}")
        return False


async def _shutdown_database() -> None:
    """Close database connection pool."""
    logger.info("Closing database connection...")
    try:
        from backend.db import close_db

        await close_db()
        logger.info("Database disconnected")
    except ImportError:
        pass
    except Exception as e:
        logger.error(f"Error closing database: {e}")


async def _startup_config() -> Any:
    """Load configuration."""
    logger.info("Loading configuration...")
    try:
        from backend.config import ConfigManager

        config = ConfigManager()
        logger.info("✓ Configuration loaded")
        return config
    except ImportError:
        logger.warning("ConfigManager not available - using stub")
        return None


async def _startup_tokens() -> Any:
    """Initialize token store."""
    logger.info("Initializing token store...")
    try:
        from backend.broker.token_store import SecureTokenStore

        token_store = SecureTokenStore()
        logger.info("✓ Token store initialized")
        return token_store
    except ImportError:
        logger.warning("SecureTokenStore not available - using stub")
        return None


async def _startup_broker(token_store: Any) -> Any:
    """Initialize broker client."""
    logger.info("Initializing broker client...")
    try:
        from backend.broker.client import ETradeClient

        broker_client = ETradeClient(token_store=token_store)
        await broker_client.initialize()
        logger.info("✓ Broker client initialized")
        return broker_client
    except ImportError:
        logger.warning("ETradeClient not available - using stub")
        return None


async def _startup_market(broker_client: Any) -> Any:
    """Initialize market data provider."""
    logger.info("Initializing market data provider...")
    try:
        from backend.market.quotes import QuoteProvider

        quote_provider = QuoteProvider(broker_client=broker_client)
        logger.info("✓ Market data provider initialized")
        return quote_provider
    except ImportError:
        logger.warning("QuoteProvider not available - using stub")
        return None


async def _startup_ai(config: Any) -> Any:
    """Initialize AI client."""
    logger.info("Initializing AI client...")
    try:
        from backend.ai.client import get_claude_client

        ai_client = await get_claude_client()
        logger.info("✓ AI client initialized")
        return ai_client
    except ImportError:
        logger.warning("ClaudeClient not available - using stub")
        return None
    except Exception as e:
        logger.warning(f"AI client initialization failed (will retry later): {e}")
        return None


async def _startup_gateway(config: Any) -> Any:
    """Initialize messaging gateway."""
    logger.info("Initializing messaging gateway...")
    try:
        from backend.messaging.router import MessageRouter

        message_router = MessageRouter(config)
        logger.info("✓ Messaging gateway initialized")
        return message_router
    except ImportError:
        logger.warning("MessageRouter not available - using stub")
        return None


async def _startup_scheduler(config: Any) -> Any:
    """Initialize scheduler. DISABLED for v2 — replaced by heartbeat engine (D3)."""
    logger.info("v1 TradingScheduler disabled — replaced by v2 heartbeat engine")
    return None


async def _startup_heartbeat() -> Any:
    """Initialize and start the v2 heartbeat engine."""
    logger.info("Starting v2 heartbeat engine...")
    try:
        from backend.heartbeat.scheduler import HeartbeatScheduler, set_heartbeat_scheduler

        scheduler = HeartbeatScheduler()
        set_heartbeat_scheduler(scheduler)
        await scheduler.start()
        logger.info("✓ Heartbeat engine started")
        return scheduler
    except ImportError as e:
        logger.warning(f"Heartbeat engine not available: {e}")
        return None
    except Exception as e:
        logger.error(f"Heartbeat engine failed to start: {e}")
        return None


async def _shutdown_heartbeat(heartbeat: Any, timeout: float = 5.0) -> None:
    """Stop the heartbeat engine."""
    if heartbeat is None:
        return
    logger.info("Stopping heartbeat engine...")
    try:
        from backend.heartbeat.scheduler import set_heartbeat_scheduler

        await asyncio.wait_for(heartbeat.stop(), timeout=timeout)
        set_heartbeat_scheduler(None)
        logger.info("✓ Heartbeat engine stopped")
    except asyncio.TimeoutError:
        logger.warning("Heartbeat engine shutdown timed out")
    except Exception as e:
        logger.error(f"Error stopping heartbeat engine: {e}")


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
        await asyncio.wait_for(message_router.stop(), timeout=timeout)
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


async def _startup_data_sync() -> bool:
    """Initialize and start DataSyncService. DISABLED for v2 — replaced by heartbeat engine."""
    logger.info("v1 DataSyncService disabled — will be replaced by v2 heartbeat engine")
    return False


async def _shutdown_data_sync(timeout: float = 10.0) -> None:
    """Stop DataSyncService."""
    logger.info("Stopping DataSyncService...")
    try:
        from backend.data_sync.service import get_data_sync_service, set_data_sync_service

        service = get_data_sync_service()
        if service is not None:
            await asyncio.wait_for(service.stop(), timeout=timeout)
            set_data_sync_service(None)
        logger.info("✓ DataSyncService stopped")
    except asyncio.TimeoutError:
        logger.warning("DataSyncService shutdown timed out")
    except ImportError:
        pass
    except Exception as e:
        logger.error(f"Error stopping DataSyncService: {e}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Manage application lifespan with ordered startup and shutdown.

    Startup order:
    1. Database
    2. Configuration
    3. Token Store
    4. Broker Client
    5. Market Data
    6. AI Client
    7. Messaging Gateway
    8. Scheduler (v1 disabled)
    9. DataSyncService (v1 disabled)
    10. Heartbeat Engine (v2)

    Shutdown order: Reverse of startup
    """
    logger.info("=" * 60)
    logger.info("WODEN TRADING ASSISTANT - STARTING UP")
    logger.info("=" * 60)

    # Initialize WebSocket manager first (always available)
    app_state.websocket_manager = WebSocketManager()

    # Initialize approval gate with WebSocket broadcasting
    from backend.trading.approval_gate import ApprovalGate
    app_state.approval_gate = ApprovalGate(
        websocket_broadcast=app_state.websocket_manager.broadcast_event,
    )

    # Track database state for proper shutdown ordering
    db_connected = False
    data_sync_started = False

    # Ordered startup
    try:
        # 1. Database first
        db_connected = await _startup_database()

        # 2-8. Other services
        app_state.config = await _startup_config()

        # Load DB-persisted settings into ConfigManager + os.environ
        if db_connected and app_state.config:
            try:
                await app_state.config.load_from_db()
            except Exception as e:
                logger.warning(f"Failed to load DB settings: {e}")

        app_state.token_store = await _startup_tokens()
        app_state.broker_client = await _startup_broker(app_state.token_store)

        # Wire broker tools to the authenticated client
        if app_state.broker_client:
            try:
                from backend.broker.accounts import AccountOperations
                from backend.ai.tools.broker import configure as configure_broker_tools

                ops = AccountOperations(app_state.broker_client)
                primary = await ops.get_primary_account()
                if primary:
                    configure_broker_tools(app_state.broker_client, primary.account_id_key)
                    logger.info(f"✓ Broker tools configured (account: {primary.account_id_key[:8]}...)")
                else:
                    logger.warning("No E*Trade accounts found — broker tools unavailable")
            except Exception as e:
                logger.warning(f"Failed to configure broker tools: {e}")

        app_state.quote_provider = await _startup_market(app_state.broker_client)

        # Wire the module-level quote provider singleton so tools can find it
        if app_state.quote_provider:
            from backend.market.quotes import set_quote_provider
            set_quote_provider(app_state.quote_provider)

        app_state.ai_client = await _startup_ai(app_state.config)
        app_state.message_router = await _startup_gateway(app_state.config)

        # Wire Telegram forwarding into the approval gate
        if app_state.message_router and app_state.approval_gate:
            app_state.approval_gate.set_mobile_forward(
                app_state.message_router.forward_proposal_to_telegram
            )

            # Wire confirmation routing (Telegram replies → approval gate)
            try:
                from backend.messaging.confirmation_handler import ConfirmationRouter
                confirm_router = ConfirmationRouter(app_state.approval_gate)
                app_state.message_router.register_message_callback(
                    lambda msg: asyncio.create_task(confirm_router.handle_inbound(msg))
                )
                logger.info("Telegram confirmation router wired")
            except ImportError as e:
                logger.warning(f"Confirmation handler not available: {e}")

            # Start Telegram alert service
            try:
                from backend.messaging.alert_service import TelegramAlertService
                app_state.alert_service = TelegramAlertService(app_state.message_router)
                await app_state.alert_service.start()
                logger.info("Telegram alert service started")
            except ImportError as e:
                logger.warning(f"Telegram alert service not available: {e}")

        app_state.scheduler = await _startup_scheduler(app_state.config)

        # 9. DataSyncService (after DB init)
        data_sync_started = await _startup_data_sync()

        # Initialize CustomJobStore singleton (loads persisted jobs from disk)
        try:
            from backend.heartbeat.custom_jobs import get_custom_job_store
            get_custom_job_store()
            logger.info("✓ CustomJobStore initialized")
        except Exception as e:
            logger.warning(f"CustomJobStore init failed (non-critical): {e}")

        # 10. Heartbeat engine (after DB + AI + Market)
        app_state.heartbeat = await _startup_heartbeat()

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
        # 1. Heartbeat engine first (depends on DB + WS)
        await _shutdown_heartbeat(app_state.heartbeat)

        # 2. DataSyncService (before DB close)
        if data_sync_started:
            await _shutdown_data_sync()

        # Alert service (before gateway)
        if app_state.alert_service:
            try:
                await app_state.alert_service.stop()
            except Exception as e:
                logger.error(f"Error stopping alert service: {e}")

        # 3-8. Other services
        await _shutdown_scheduler(app_state.scheduler)
        await _shutdown_gateway(app_state.message_router)
        await _shutdown_ai(app_state.ai_client)
        await _shutdown_market(app_state.quote_provider)
        await _shutdown_broker(app_state.broker_client)
        await _shutdown_tokens(app_state.token_store)

        # 8. Database last
        if db_connected:
            await _shutdown_database()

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
    allow_origins=[
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:18789",
        "http://localhost:18790",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Global exception handlers — convert broker exceptions to JSON responses
# *inside* the CORS boundary so CORSMiddleware can add headers.
from fastapi.responses import JSONResponse
from backend.broker.client import AuthenticationError as BrokerAuthError, ETradeAPIError

@app.exception_handler(BrokerAuthError)
async def broker_auth_error_handler(request, exc):
    return JSONResponse(status_code=401, content={"detail": str(exc), "error": "broker_auth_required"})

@app.exception_handler(ETradeAPIError)
async def broker_api_error_handler(request, exc):
    return JSONResponse(status_code=502, content={"detail": str(exc), "error": "broker_error"})

@app.exception_handler(Exception)
async def generic_error_handler(request, exc):
    logger.error(f"Unhandled exception: {exc}", exc_info=True)
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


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
_try_include_router("backend.api.config_router", "router", "/api/config", ["Configuration"])
_try_include_router("backend.api.persona_router", "router", "/api/persona", ["Persona"])
_try_include_router("backend.api.log_router", "router", "/api/logs", ["Logs"])
_try_include_router("backend.api.memory_router", "router", "/api", ["Memory"])
_try_include_router("backend.api.chat_router", "router", "/api", ["Chat"])
_try_include_router("backend.api.heartbeat_router", "router", "/api", ["Heartbeat"])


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
            "heartbeat": app_state.heartbeat is not None,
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

    v2 Message Protocol:
    - Client sends: {"type": "user_message", "payload": {"content": "..."}}
    - Client sends: {"type": "approval_response", "payload": {"proposalId": "...", "approved": true}}
    - Client sends: {"type": "subscribe", "channels": [...]}
    - Client sends: {"type": "ping"}

    Server broadcasts (v2 event schema):
    - {"type": "thinking"|"response_chunk"|"tool_start"|"tool_end"|..., "payload": {...}, "timestamp": "..."}
    """
    if not app_state.websocket_manager:
        await websocket.close(code=status.WS_1013_TRY_AGAIN_LATER)
        return

    await app_state.websocket_manager.connect(websocket)

    # Send initial status using v2 event schema
    await app_state.websocket_manager.broadcast_event("system", {
        "event": "connected",
        "brokerConnected": app_state.broker_client is not None,
        "claudeConnected": app_state.ai_client is not None,
        "gatewayConnected": app_state.message_router is not None,
        "tradingMode": "supervised",
    })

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

    if msg_type == "user_message":
        # v2: frontend sends chat messages via WebSocket
        payload = data.get("payload", {})
        content = payload.get("content", "").strip()
        if content:
            logger.info(f"User message via WebSocket: {content[:80]}")
            # Delegate to chat endpoint asynchronously
            try:
                from backend.api.chat_router import chat, ChatRequest
                task = asyncio.create_task(chat(ChatRequest(message=content)))

                global _current_agent_task
                _current_agent_task = task

                def _on_chat_done(t: asyncio.Task) -> None:
                    global _current_agent_task
                    if _current_agent_task is t:
                        _current_agent_task = None
                    if t.cancelled():
                        return
                    exc = t.exception()
                    if exc:
                        from fastapi import HTTPException as _HTTPException
                        ws = app_state.websocket_manager
                        if isinstance(exc, _HTTPException):
                            # Send error to frontend so it clears loading state
                            if ws:
                                asyncio.create_task(ws.broadcast_event("error", {
                                    "message": exc.detail,
                                }))
                        else:
                            logger.error(f"Chat task failed: {exc}")
                            if ws:
                                asyncio.create_task(ws.broadcast_event("error", {
                                    "message": str(exc),
                                }))

                task.add_done_callback(_on_chat_done)
            except Exception as e:
                logger.error(f"Failed to process user_message: {e}")
                if app_state.websocket_manager:
                    await app_state.websocket_manager.broadcast_event("error", {
                        "message": f"Failed to process message: {e}",
                    })

    elif msg_type == "approval_response":
        # v2: frontend sends approval decisions via WebSocket
        payload = data.get("payload", {})
        proposal_id = payload.get("proposalId")
        approved = payload.get("approved", False)
        reason = payload.get("reason", "")
        if proposal_id:
            gate = getattr(app_state, "approval_gate", None)
            if gate is not None:
                if approved:
                    await gate.approve(proposal_id, source="ui")
                    logger.info(f"Proposal approved via WebSocket: {proposal_id}")
                else:
                    await gate.reject(proposal_id, reason=reason or "User rejected", source="ui")
                    logger.info(f"Proposal rejected via WebSocket: {proposal_id} - {reason}")
            else:
                logger.warning(f"Approval gate not initialized, cannot process approval for {proposal_id}")

    elif msg_type == "subscribe":
        channels = data.get("channels", [])
        if app_state.websocket_manager:
            app_state.websocket_manager.subscribe(websocket, channels)
        await websocket.send_json({"type": "subscribed", "channels": channels})
        # Send initial state for each subscribed channel
        for channel in channels:
            await _send_initial_state(websocket, channel)

    elif msg_type == "unsubscribe":
        channels = data.get("channels", [])
        if app_state.websocket_manager:
            app_state.websocket_manager.unsubscribe(websocket, channels)
        await websocket.send_json({"type": "unsubscribed", "channels": channels})

    elif msg_type == "confirm_proposal":
        # Legacy v1 format — kept for backwards compatibility
        proposal_id = data.get("proposalId")
        if proposal_id:
            logger.info(f"Proposal confirmed via WebSocket: {proposal_id}")

    elif msg_type == "reject_proposal":
        # Legacy v1 format — kept for backwards compatibility
        proposal_id = data.get("proposalId")
        reason = data.get("reason", "")
        if proposal_id:
            logger.info(f"Proposal rejected via WebSocket: {proposal_id} - {reason}")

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

    elif msg_type == "stop":
        if _current_agent_task and not _current_agent_task.done():
            _current_agent_task.cancel()
            logger.info("Agent task cancelled via stop signal")
        else:
            logger.info("Stop signal received but no active agent task")

    elif msg_type == "ping":
        await websocket.send_json({"type": "pong", "timestamp": datetime.now(timezone.utc).isoformat()})

    elif msg_type == "confirmation.response":
        # Telegram trade confirmation → approval gate
        proposal_id = data.get("proposalId")
        confirmed = data.get("confirmed", False)
        platform = data.get("platform", "telegram")
        if proposal_id:
            gate = getattr(app_state, "approval_gate", None)
            if gate:
                if confirmed:
                    await gate.approve(proposal_id, source=platform)
                    logger.info(f"{platform}: approved {proposal_id}")
                else:
                    await gate.reject(proposal_id, reason=f"Rejected via {platform}", source=platform)
                    logger.info(f"{platform}: rejected {proposal_id}")

    elif msg_type == "message.inbound":
        # Telegram chat message → ConfirmationRouter (yes/no) or agent
        msg_data = data.get("message", {})
        content = (msg_data.get("content") or "").strip()
        platform = msg_data.get("platform")
        chat_id = msg_data.get("chatId", "")
        if platform == "telegram" and content:
            from backend.messaging.confirmation_handler import (
                parse_confirmation_reply, ConfirmationRouter, handle_telegram_chat,
            )
            parsed = parse_confirmation_reply(content)
            if parsed["is_confirmation"] and app_state.approval_gate:
                from backend.messaging.router import InboundMessage, Platform as MsgPlatform
                inbound = InboundMessage(
                    id=f"tg_{int(datetime.now().timestamp() * 1000)}",
                    timestamp=datetime.now(),
                    platform=MsgPlatform.TELEGRAM,
                    sender_id=msg_data.get("senderId", "telegram"),
                    sender_name=msg_data.get("senderName"),
                    chat_id=chat_id,
                    content=content,
                )
                router = ConfirmationRouter(app_state.approval_gate)
                asyncio.create_task(router.handle_inbound(inbound))
            else:
                asyncio.create_task(handle_telegram_chat(content, chat_id=chat_id))

    elif msg_type == "platform.status":
        # Update message_router's platform status cache so other code can query it
        if app_state.message_router:
            try:
                from backend.messaging.router import Platform, ConnectionStatus, PlatformStatus
                status_data = data.get("status", {})
                platform = Platform(status_data.get("platform"))
                conn_status = ConnectionStatus(status_data.get("status"))
                app_state.message_router._platform_statuses[platform] = PlatformStatus(
                    platform=platform,
                    status=conn_status,
                    last_seen=datetime.now(),
                    error=status_data.get("error"),
                )
                logger.debug(f"Platform status updated: {platform.value} → {conn_status.value}")
            except Exception as e:
                logger.debug(f"Could not update platform status: {e}")

    elif msg_type in ("gateway.connect", "gateway.disconnect"):
        logger.debug(f"Gateway message on /ws: {msg_type}")

    else:
        logger.warning(f"Unknown WebSocket message type: {msg_type}")


# =============================================================================
# Initial State Handlers
# =============================================================================
async def _send_initial_state(websocket: WebSocket, channel: str) -> None:
    """Send initial state data for a channel upon subscription."""
    try:
        if channel == "portfolio":
            await _send_portfolio_initial_state(websocket)
        elif channel == "positions":
            await _send_positions_initial_state(websocket)
        elif channel == "trades":
            await _send_trades_initial_state(websocket)
        elif channel == "proposals":
            await _send_proposals_initial_state(websocket)
        elif channel == "logs":
            await _send_logs_initial_state(websocket)
        elif channel == "strategy":
            await _send_strategy_initial_state(websocket)
    except Exception as e:
        logger.error(f"Error sending initial state for channel '{channel}': {e}")


async def _send_portfolio_initial_state(websocket: WebSocket) -> None:
    """Send portfolio initial state: open positions and totals."""
    try:
        from backend.db.connection import get_db
        from backend.db.models import PositionModel

        async with get_db() as session:
            # Query open positions
            result = await session.execute(
                select(PositionModel)
                .where(PositionModel.status == "open")
                .order_by(desc(PositionModel.opened_at))
            )
            positions = result.scalars().all()

            # Calculate totals
            total_value = sum(
                (pos.current_price or pos.entry_price) * pos.quantity
                for pos in positions
            )
            total_pnl = sum(pos.unrealized_pnl for pos in positions)

            positions_data = [
                {
                    "id": str(pos.id),
                    "symbol": pos.symbol,
                    "quantity": pos.quantity,
                    "entryPrice": float(pos.entry_price),
                    "currentPrice": float(pos.current_price) if pos.current_price else None,
                    "unrealizedPnl": float(pos.unrealized_pnl),
                    "status": pos.status,
                    "openedAt": pos.opened_at.isoformat() if pos.opened_at else None,
                }
                for pos in positions
            ]

            await websocket.send_json({
                "type": "portfolio.update",
                "data": {
                    "positions": positions_data,
                    "totalValue": float(total_value),
                    "totalPnl": float(total_pnl),
                    "positionCount": len(positions),
                }
            })
            logger.debug(f"Sent portfolio initial state with {len(positions)} positions")
    except ImportError:
        logger.warning("Database modules not available for portfolio initial state")
    except Exception as e:
        logger.error(f"Error fetching portfolio initial state: {e}")


async def _send_positions_initial_state(websocket: WebSocket) -> None:
    """Send positions initial state: all positions by status."""
    try:
        from backend.db.connection import get_db
        from backend.db.models import PositionModel

        async with get_db() as session:
            # Query all positions (open, closing, closed)
            result = await session.execute(
                select(PositionModel)
                .order_by(desc(PositionModel.opened_at))
                .limit(100)  # Limit for performance
            )
            positions = result.scalars().all()

            for pos in positions:
                await websocket.send_json({
                    "type": "position.update",
                    "data": {
                        "id": str(pos.id),
                        "symbol": pos.symbol,
                        "quantity": pos.quantity,
                        "entryPrice": float(pos.entry_price),
                        "currentPrice": float(pos.current_price) if pos.current_price else None,
                        "unrealizedPnl": float(pos.unrealized_pnl),
                        "status": pos.status,
                        "openedAt": pos.opened_at.isoformat() if pos.opened_at else None,
                    }
                })
            logger.debug(f"Sent positions initial state with {len(positions)} positions")
    except ImportError:
        logger.warning("Database modules not available for positions initial state")
    except Exception as e:
        logger.error(f"Error fetching positions initial state: {e}")


async def _send_trades_initial_state(websocket: WebSocket) -> None:
    """Send trades initial state: recent 50 trade entries."""
    try:
        from backend.db.connection import get_db
        from backend.db.models import TradeEntryModel

        async with get_db() as session:
            # Query recent trade entries
            result = await session.execute(
                select(TradeEntryModel)
                .order_by(desc(TradeEntryModel.filled_at))
                .limit(50)
            )
            trades = result.scalars().all()

            for trade in trades:
                await websocket.send_json({
                    "type": "trade.executed",
                    "data": {
                        "id": str(trade.id),
                        "proposalId": str(trade.proposal_id),
                        "price": float(trade.actual_entry_price),
                        "quantity": trade.actual_quantity,
                        "filledAt": trade.filled_at.isoformat() if trade.filled_at else None,
                    }
                })
            logger.debug(f"Sent trades initial state with {len(trades)} trades")
    except ImportError:
        logger.warning("Database modules not available for trades initial state")
    except Exception as e:
        logger.error(f"Error fetching trades initial state: {e}")


async def _send_proposals_initial_state(websocket: WebSocket) -> None:
    """Send proposals initial state: pending proposals."""
    try:
        from backend.db.connection import get_db
        from backend.db.models import TradeProposalModel

        async with get_db() as session:
            # Query pending proposals (status = 'proposed')
            result = await session.execute(
                select(TradeProposalModel)
                .where(TradeProposalModel.status == "proposed")
                .order_by(desc(TradeProposalModel.created_at))
            )
            proposals = result.scalars().all()

            for proposal in proposals:
                await websocket.send_json({
                    "type": "proposal.created",
                    "data": {
                        "id": str(proposal.id),
                        "symbol": proposal.symbol,
                        "side": proposal.side,
                        "quantity": proposal.quantity,
                        "entryPrice": float(proposal.entry_price) if proposal.entry_price else None,
                        "stopLoss": float(proposal.stop_loss) if proposal.stop_loss else None,
                        "takeProfit": float(proposal.take_profit) if proposal.take_profit else None,
                        "rationale": proposal.rationale,
                        "status": proposal.status,
                        "createdAt": proposal.created_at.isoformat() if proposal.created_at else None,
                    }
                })
            logger.debug(f"Sent proposals initial state with {len(proposals)} proposals")
    except ImportError:
        logger.warning("Database modules not available for proposals initial state")
    except Exception as e:
        logger.error(f"Error fetching proposals initial state: {e}")


async def _send_logs_initial_state(websocket: WebSocket) -> None:
    """Send logs initial state: recent 100 log entries."""
    try:
        from backend.db.connection import get_db
        from backend.db.models import LogEntryModel

        async with get_db() as session:
            # Query recent log entries
            result = await session.execute(
                select(LogEntryModel)
                .order_by(desc(LogEntryModel.timestamp))
                .limit(100)
            )
            logs = result.scalars().all()

            for log in logs:
                await websocket.send_json({
                    "type": "log.entry",
                    "data": {
                        "id": str(log.id),
                        "level": log.level.value if hasattr(log.level, 'value') else str(log.level),
                        "category": log.category,
                        "message": log.message,
                        "timestamp": log.timestamp.isoformat() if log.timestamp else None,
                        "metadata": log.metadata_,
                    }
                })
            logger.debug(f"Sent logs initial state with {len(logs)} entries")
    except ImportError:
        logger.warning("Database modules not available for logs initial state")
    except Exception as e:
        logger.error(f"Error fetching logs initial state: {e}")


async def _send_strategy_initial_state(websocket: WebSocket) -> None:
    """Send strategy initial state: current persona and rules."""
    try:
        from backend.db.connection import get_db
        from backend.db.models import PersonaModel, EvolutionEventModel

        async with get_db() as session:
            # Query active persona with rules
            result = await session.execute(
                select(PersonaModel)
                .where(PersonaModel.is_active == True)
                .options(selectinload(PersonaModel.rules))
                .limit(1)
            )
            persona = result.scalars().first()

            if persona:
                # Send persona/strategy update
                await websocket.send_json({
                    "type": "strategy.update",
                    "data": {
                        "id": str(persona.id),
                        "name": persona.name,
                        "version": persona.version,
                        "traits": persona.traits,
                        "tradingStyle": persona.trading_style,
                        "rules": [
                            {
                                "id": str(rule.id),
                                "ruleType": rule.rule_type,
                                "condition": rule.condition,
                                "action": rule.action,
                                "isEnabled": rule.is_enabled,
                            }
                            for rule in persona.rules
                        ],
                    }
                })

                # Query recent evolution events
                result = await session.execute(
                    select(EvolutionEventModel)
                    .where(EvolutionEventModel.persona_id == persona.id)
                    .order_by(desc(EvolutionEventModel.created_at))
                    .limit(10)
                )
                events = result.scalars().all()

                for event in events:
                    await websocket.send_json({
                        "type": "persona.evolution",
                        "data": {
                            "id": str(event.id),
                            "personaId": str(event.persona_id),
                            "traitChanges": event.trait_changes,
                            "triggerReason": event.trigger_reason,
                            "createdAt": event.created_at.isoformat() if event.created_at else None,
                        }
                    })

                logger.debug(f"Sent strategy initial state for persona '{persona.name}'")
            else:
                logger.debug("No active persona found for strategy initial state")
    except ImportError:
        logger.warning("Database modules not available for strategy initial state")
    except Exception as e:
        logger.error(f"Error fetching strategy initial state: {e}")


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
        app,
        host="0.0.0.0",
        port=8765,
        log_level="info",
    )


if __name__ == "__main__":
    main()
