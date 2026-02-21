"""
Woden Trading Assistant - Health Check Router

This module implements health check endpoints for monitoring system status:
- Basic liveness check
- Detailed readiness check
- Component health status
- Dependency health monitoring
"""

import asyncio
import logging
from datetime import datetime
from enum import Enum
from typing import Any, Callable, Coroutine, Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

ET = ZoneInfo("America/New_York")

router = APIRouter(tags=["health"])


class HealthStatus(str, Enum):
    """Health status values."""
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    UNHEALTHY = "unhealthy"
    UNKNOWN = "unknown"


class ComponentHealth(BaseModel):
    """Health status of a single component."""
    name: str
    status: HealthStatus
    message: Optional[str] = None
    latency_ms: Optional[float] = None
    last_check: datetime
    details: dict[str, Any] = Field(default_factory=dict)


class SystemHealth(BaseModel):
    """Overall system health status."""
    status: HealthStatus
    version: str = "1.0.0"
    uptime_seconds: float
    timestamp: datetime
    components: list[ComponentHealth] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class LivenessResponse(BaseModel):
    """Response for liveness check."""
    status: str = "ok"
    timestamp: datetime


class ReadinessResponse(BaseModel):
    """Response for readiness check."""
    status: HealthStatus
    ready: bool
    timestamp: datetime
    checks: dict[str, bool] = Field(default_factory=dict)


# Health check callbacks - set by main app
_health_checks: dict[str, Callable[[], Coroutine[Any, Any, ComponentHealth]]] = {}
_startup_time: Optional[datetime] = None


def register_health_check(
    name: str, check: Callable[[], Coroutine[Any, Any, ComponentHealth]]
) -> None:
    """Register a health check callback for a component."""
    _health_checks[name] = check
    logger.info(f"Registered health check: {name}")


def unregister_health_check(name: str) -> bool:
    """Unregister a health check callback."""
    if name in _health_checks:
        del _health_checks[name]
        logger.info(f"Unregistered health check: {name}")
        return True
    return False


def set_startup_time(time: Optional[datetime] = None) -> None:
    """Set the application startup time."""
    global _startup_time
    _startup_time = time or datetime.now(ET)


def get_uptime_seconds() -> float:
    """Get application uptime in seconds."""
    if _startup_time is None:
        return 0.0
    return (datetime.now(ET) - _startup_time).total_seconds()


async def check_component_health(
    name: str, check_func: Callable[[], Coroutine[Any, Any, Any]], timeout: float = 5.0
) -> ComponentHealth:
    """
    Run a health check with timeout.

    Args:
        name: Component name
        check_func: Async function that returns health info or raises on failure
        timeout: Timeout in seconds

    Returns:
        ComponentHealth with status
    """
    start_time = datetime.now(ET)
    try:
        result = await asyncio.wait_for(check_func(), timeout=timeout)
        latency = (datetime.now(ET) - start_time).total_seconds() * 1000

        if isinstance(result, ComponentHealth):
            result.latency_ms = latency
            return result

        # If check_func returns a dict, convert it
        if isinstance(result, dict):
            return ComponentHealth(
                name=name,
                status=HealthStatus.HEALTHY,
                message="Check passed",
                latency_ms=latency,
                last_check=datetime.now(ET),
                details=result,
            )

        return ComponentHealth(
            name=name,
            status=HealthStatus.HEALTHY,
            message="Check passed",
            latency_ms=latency,
            last_check=datetime.now(ET),
        )

    except asyncio.TimeoutError:
        return ComponentHealth(
            name=name,
            status=HealthStatus.UNHEALTHY,
            message=f"Health check timed out after {timeout}s",
            latency_ms=timeout * 1000,
            last_check=datetime.now(ET),
        )
    except Exception as e:
        latency = (datetime.now(ET) - start_time).total_seconds() * 1000
        return ComponentHealth(
            name=name,
            status=HealthStatus.UNHEALTHY,
            message=str(e),
            latency_ms=latency,
            last_check=datetime.now(ET),
        )


@router.get("/live", response_model=LivenessResponse)
async def liveness_check() -> LivenessResponse:
    """
    Basic liveness check.

    Returns 200 if the application is running.
    Used by Kubernetes liveness probes.
    """
    return LivenessResponse(
        status="ok",
        timestamp=datetime.now(ET),
    )


@router.get("/ready", response_model=ReadinessResponse)
async def readiness_check() -> ReadinessResponse:
    """
    Readiness check for all critical components.

    Returns 200 if ready to serve traffic, 503 otherwise.
    Used by Kubernetes readiness probes.
    """
    checks: dict[str, bool] = {}
    all_healthy = True

    # Run all registered health checks in parallel
    if _health_checks:
        check_tasks = {
            name: check_component_health(name, check)
            for name, check in _health_checks.items()
        }

        results = await asyncio.gather(*check_tasks.values(), return_exceptions=True)

        for name, result in zip(check_tasks.keys(), results):
            if isinstance(result, Exception):
                checks[name] = False
                all_healthy = False
            elif isinstance(result, ComponentHealth):
                is_healthy = result.status == HealthStatus.HEALTHY
                checks[name] = is_healthy
                if not is_healthy:
                    all_healthy = False
            else:
                checks[name] = True

    response = ReadinessResponse(
        status=HealthStatus.HEALTHY if all_healthy else HealthStatus.UNHEALTHY,
        ready=all_healthy,
        timestamp=datetime.now(ET),
        checks=checks,
    )

    if not all_healthy:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=response.model_dump(),
        )

    return response


@router.get("/status", response_model=SystemHealth)
async def system_health_status() -> SystemHealth:
    """
    Detailed health status of all components.

    Returns comprehensive health information for monitoring dashboards.
    """
    components: list[ComponentHealth] = []
    warnings: list[str] = []
    overall_status = HealthStatus.HEALTHY

    # Run all registered health checks
    if _health_checks:
        check_tasks = [
            check_component_health(name, check)
            for name, check in _health_checks.items()
        ]
        results = await asyncio.gather(*check_tasks, return_exceptions=True)

        for result in results:
            if isinstance(result, Exception):
                components.append(ComponentHealth(
                    name="unknown",
                    status=HealthStatus.UNHEALTHY,
                    message=str(result),
                    last_check=datetime.now(ET),
                ))
                overall_status = HealthStatus.UNHEALTHY
            elif isinstance(result, ComponentHealth):
                components.append(result)
                if result.status == HealthStatus.UNHEALTHY:
                    overall_status = HealthStatus.UNHEALTHY
                    warnings.append(f"{result.name}: {result.message}")
                elif result.status == HealthStatus.DEGRADED and overall_status != HealthStatus.UNHEALTHY:
                    overall_status = HealthStatus.DEGRADED
                    warnings.append(f"{result.name}: {result.message}")

    return SystemHealth(
        status=overall_status,
        uptime_seconds=get_uptime_seconds(),
        timestamp=datetime.now(ET),
        components=components,
        warnings=warnings,
    )


@router.get("/component/{component_name}", response_model=ComponentHealth)
async def component_health(component_name: str) -> ComponentHealth:
    """
    Get health status of a specific component.

    Args:
        component_name: Name of the component to check
    """
    if component_name not in _health_checks:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Component '{component_name}' not found",
        )

    check = _health_checks[component_name]
    return await check_component_health(component_name, check)


# Pre-defined health check functions for common components


async def create_broker_health_check(
    broker_client: Any,
) -> Callable[[], Coroutine[Any, Any, ComponentHealth]]:
    """Create a health check for the broker connection."""

    async def check() -> ComponentHealth:
        try:
            # Assume broker_client has an is_authenticated method
            if hasattr(broker_client, "is_authenticated"):
                is_auth = broker_client.is_authenticated()
                if is_auth:
                    return ComponentHealth(
                        name="broker",
                        status=HealthStatus.HEALTHY,
                        message="Connected and authenticated",
                        last_check=datetime.now(ET),
                    )
                else:
                    return ComponentHealth(
                        name="broker",
                        status=HealthStatus.UNHEALTHY,
                        message="Not authenticated",
                        last_check=datetime.now(ET),
                    )
            return ComponentHealth(
                name="broker",
                status=HealthStatus.UNKNOWN,
                message="Unable to determine broker status",
                last_check=datetime.now(ET),
            )
        except Exception as e:
            return ComponentHealth(
                name="broker",
                status=HealthStatus.UNHEALTHY,
                message=str(e),
                last_check=datetime.now(ET),
            )

    return check


async def create_database_health_check(
    db_connection: Any,
) -> Callable[[], Coroutine[Any, Any, ComponentHealth]]:
    """Create a health check for database connectivity."""

    async def check() -> ComponentHealth:
        try:
            # Assume db_connection has an execute method for a simple query
            if hasattr(db_connection, "execute"):
                await db_connection.execute("SELECT 1")
                return ComponentHealth(
                    name="database",
                    status=HealthStatus.HEALTHY,
                    message="Connected",
                    last_check=datetime.now(ET),
                )
            return ComponentHealth(
                name="database",
                status=HealthStatus.UNKNOWN,
                message="Unable to determine database status",
                last_check=datetime.now(ET),
            )
        except Exception as e:
            return ComponentHealth(
                name="database",
                status=HealthStatus.UNHEALTHY,
                message=str(e),
                last_check=datetime.now(ET),
            )

    return check


async def create_scheduler_health_check(
    scheduler: Any,
) -> Callable[[], Coroutine[Any, Any, ComponentHealth]]:
    """Create a health check for the scheduler."""

    async def check() -> ComponentHealth:
        try:
            if hasattr(scheduler, "is_running"):
                is_running = scheduler.is_running
                if is_running:
                    # Get task status if available
                    details = {}
                    if hasattr(scheduler, "get_all_tasks_status"):
                        details["tasks"] = scheduler.get_all_tasks_status()

                    return ComponentHealth(
                        name="scheduler",
                        status=HealthStatus.HEALTHY,
                        message="Running",
                        last_check=datetime.now(ET),
                        details=details,
                    )
                else:
                    return ComponentHealth(
                        name="scheduler",
                        status=HealthStatus.UNHEALTHY,
                        message="Not running",
                        last_check=datetime.now(ET),
                    )
            return ComponentHealth(
                name="scheduler",
                status=HealthStatus.UNKNOWN,
                message="Unable to determine scheduler status",
                last_check=datetime.now(ET),
            )
        except Exception as e:
            return ComponentHealth(
                name="scheduler",
                status=HealthStatus.UNHEALTHY,
                message=str(e),
                last_check=datetime.now(ET),
            )

    return check


async def create_messaging_health_check(
    messaging_router: Any,
) -> Callable[[], Coroutine[Any, Any, ComponentHealth]]:
    """Create a health check for the messaging system."""

    async def check() -> ComponentHealth:
        try:
            details = {}

            if hasattr(messaging_router, "get_connected_channels"):
                channels = await messaging_router.get_connected_channels()
                details["connected_channels"] = channels

                if channels:
                    return ComponentHealth(
                        name="messaging",
                        status=HealthStatus.HEALTHY,
                        message=f"{len(channels)} channel(s) connected",
                        last_check=datetime.now(ET),
                        details=details,
                    )
                else:
                    return ComponentHealth(
                        name="messaging",
                        status=HealthStatus.DEGRADED,
                        message="No channels connected",
                        last_check=datetime.now(ET),
                        details=details,
                    )

            return ComponentHealth(
                name="messaging",
                status=HealthStatus.UNKNOWN,
                message="Unable to determine messaging status",
                last_check=datetime.now(ET),
            )
        except Exception as e:
            return ComponentHealth(
                name="messaging",
                status=HealthStatus.UNHEALTHY,
                message=str(e),
                last_check=datetime.now(ET),
            )

    return check


# =============================================================================
# Database Health Check
# =============================================================================

class DatabaseHealthResponse(BaseModel):
    """Response for database health check."""
    database: str
    status: HealthStatus
    latency_ms: Optional[float] = None
    message: Optional[str] = None
    timestamp: datetime


@router.get("/database", response_model=DatabaseHealthResponse)
async def database_health_check() -> DatabaseHealthResponse:
    """
    Check database connectivity.

    Returns 'connected' status if database is accessible, 'disconnected' otherwise.
    """
    start_time = datetime.now(ET)

    try:
        from backend.db.connection import get_engine
        from sqlalchemy import text

        engine = get_engine()
        async with engine.begin() as conn:
            await conn.execute(text("SELECT 1"))

        latency = (datetime.now(ET) - start_time).total_seconds() * 1000

        return DatabaseHealthResponse(
            database="connected",
            status=HealthStatus.HEALTHY,
            latency_ms=latency,
            message="Database connection successful",
            timestamp=datetime.now(ET),
        )

    except ImportError as e:
        return DatabaseHealthResponse(
            database="disconnected",
            status=HealthStatus.UNKNOWN,
            message=f"Database module not available: {e}",
            timestamp=datetime.now(ET),
        )
    except Exception as e:
        latency = (datetime.now(ET) - start_time).total_seconds() * 1000
        return DatabaseHealthResponse(
            database="disconnected",
            status=HealthStatus.UNHEALTHY,
            latency_ms=latency,
            message=str(e),
            timestamp=datetime.now(ET),
        )


class BrokerHealthResponse(BaseModel):
    """Response for broker health check."""
    status: HealthStatus
    message: str
    timestamp: datetime


@router.get("/broker", response_model=BrokerHealthResponse)
async def broker_health_check() -> BrokerHealthResponse:
    """Check broker connectivity."""
    try:
        from backend.main import app_state

        if app_state.broker_client is None:
            return BrokerHealthResponse(
                status=HealthStatus.UNKNOWN,
                message="Broker client not initialized",
                timestamp=datetime.now(ET),
            )

        if hasattr(app_state.broker_client, "is_authenticated"):
            is_auth = app_state.broker_client.is_authenticated()
            return BrokerHealthResponse(
                status=HealthStatus.HEALTHY if is_auth else HealthStatus.UNHEALTHY,
                message="Broker authenticated" if is_auth else "Not authenticated",
                timestamp=datetime.now(ET),
            )

        return BrokerHealthResponse(
            status=HealthStatus.UNKNOWN,
            message="Cannot determine broker status",
            timestamp=datetime.now(ET),
        )
    except ImportError:
        return BrokerHealthResponse(
            status=HealthStatus.UNKNOWN,
            message="App state module not available",
            timestamp=datetime.now(ET),
        )
    except Exception as e:
        return BrokerHealthResponse(
            status=HealthStatus.UNHEALTHY,
            message=str(e),
            timestamp=datetime.now(ET),
        )


# =============================================================================
# AI (Claude) Health Check
# =============================================================================

class AIHealthRequest(BaseModel):
    """Request for AI health check with custom API key."""
    api_key: str = Field(..., description="Anthropic API key to validate")


class AIHealthResponse(BaseModel):
    """Response for AI health check."""
    status: HealthStatus
    message: str
    latency_ms: Optional[float] = None
    timestamp: datetime


@router.post("/ai/validate", response_model=AIHealthResponse)
async def validate_ai_api_key(request: AIHealthRequest) -> AIHealthResponse:
    """
    Validate an Anthropic API key by making a test request.

    This endpoint allows the frontend to validate an API key before saving it.
    """
    start_time = datetime.now(ET)

    try:
        from backend.ai.client import ClaudeClient, ClaudeClientError

        # Create a client with the provided API key
        client = ClaudeClient(
            api_key=request.api_key,
            max_tokens=10,
        )

        # Try a minimal health check request
        is_valid = await client.health_check()
        await client.close()

        latency = (datetime.now(ET) - start_time).total_seconds() * 1000

        if is_valid:
            return AIHealthResponse(
                status=HealthStatus.HEALTHY,
                message="API key is valid",
                latency_ms=latency,
                timestamp=datetime.now(ET),
            )
        else:
            return AIHealthResponse(
                status=HealthStatus.UNHEALTHY,
                message="API key validation failed",
                latency_ms=latency,
                timestamp=datetime.now(ET),
            )

    except ClaudeClientError as e:
        latency = (datetime.now(ET) - start_time).total_seconds() * 1000
        return AIHealthResponse(
            status=HealthStatus.UNHEALTHY,
            message=str(e),
            latency_ms=latency,
            timestamp=datetime.now(ET),
        )
    except Exception as e:
        latency = (datetime.now(ET) - start_time).total_seconds() * 1000
        return AIHealthResponse(
            status=HealthStatus.UNHEALTHY,
            message=f"Validation failed: {str(e)}",
            latency_ms=latency,
            timestamp=datetime.now(ET),
        )


class DiagnosticComponent(BaseModel):
    """Health status of a single diagnostic component."""
    status: HealthStatus
    message: str
    latency_ms: Optional[float] = None
    details: dict[str, Any] = Field(default_factory=dict)


class DiagnosticsResponse(BaseModel):
    """Aggregated diagnostics for all system components."""
    timestamp: datetime
    uptime_seconds: float
    backend_api: DiagnosticComponent
    database: DiagnosticComponent
    broker: DiagnosticComponent
    claude_ai: DiagnosticComponent
    market_data: DiagnosticComponent
    heartbeat: DiagnosticComponent
    messaging_gateway: DiagnosticComponent
    env_completeness: DiagnosticComponent


@router.get("/diagnostics", response_model=DiagnosticsResponse)
async def diagnostics_check() -> DiagnosticsResponse:
    """
    Aggregated diagnostics for the frontend control panel.

    Returns status for all system components in a single call.
    """
    now = datetime.now(ET)

    # Backend API: always healthy (we responded)
    backend_api = DiagnosticComponent(
        status=HealthStatus.HEALTHY,
        message="Running",
    )

    # Database
    db_component = await _check_database_health()

    # Broker
    broker_component = await _check_broker_health()

    # Claude AI
    claude_component = _check_claude_health()

    # Market Data (FMP)
    market_data_component = await _check_fmp_health()

    # Heartbeat
    heartbeat_component = await _check_heartbeat_health()

    # Messaging Gateway
    gateway_component = await _check_gateway_health()

    # Env completeness
    env_component = _check_env_completeness()

    return DiagnosticsResponse(
        timestamp=now,
        uptime_seconds=get_uptime_seconds(),
        backend_api=backend_api,
        database=db_component,
        broker=broker_component,
        claude_ai=claude_component,
        market_data=market_data_component,
        heartbeat=heartbeat_component,
        messaging_gateway=gateway_component,
        env_completeness=env_component,
    )


async def _check_database_health() -> DiagnosticComponent:
    """Check database connectivity and latency."""
    start = datetime.now(ET)
    try:
        from backend.db.connection import get_engine
        from sqlalchemy import text

        engine = get_engine()
        async with engine.begin() as conn:
            await conn.execute(text("SELECT 1"))
        latency = (datetime.now(ET) - start).total_seconds() * 1000
        return DiagnosticComponent(
            status=HealthStatus.HEALTHY,
            message="Connected",
            latency_ms=round(latency, 1),
        )
    except Exception as e:
        latency = (datetime.now(ET) - start).total_seconds() * 1000
        return DiagnosticComponent(
            status=HealthStatus.UNHEALTHY,
            message=str(e),
            latency_ms=round(latency, 1),
        )


async def _check_broker_health() -> DiagnosticComponent:
    """Check E*Trade broker status."""
    try:
        from backend.main import app_state

        if app_state.broker_client is None:
            return DiagnosticComponent(
                status=HealthStatus.UNKNOWN,
                message="Not initialized",
            )

        if hasattr(app_state.broker_client, "is_authenticated"):
            is_auth = app_state.broker_client.is_authenticated()
            if is_auth:
                return DiagnosticComponent(
                    status=HealthStatus.HEALTHY,
                    message="Authenticated",
                )
            return DiagnosticComponent(
                status=HealthStatus.UNHEALTHY,
                message="Not authenticated",
            )

        return DiagnosticComponent(
            status=HealthStatus.UNKNOWN,
            message="Cannot determine status",
        )
    except ImportError:
        return DiagnosticComponent(
            status=HealthStatus.UNKNOWN,
            message="Module not available",
        )
    except Exception as e:
        return DiagnosticComponent(
            status=HealthStatus.UNHEALTHY,
            message=str(e),
        )


def _check_claude_health() -> DiagnosticComponent:
    """Check whether Claude API key is configured."""
    import os
    api_key = os.getenv("ANTHROPIC_API_KEY", "")
    model = os.getenv("CLAUDE_MODEL", "unknown")

    if not api_key:
        return DiagnosticComponent(
            status=HealthStatus.UNHEALTHY,
            message="API key not set",
            details={"model": model},
        )

    return DiagnosticComponent(
        status=HealthStatus.HEALTHY,
        message=f"Configured (model: {model})",
        details={"model": model, "key_set": True},
    )


async def _check_fmp_health() -> DiagnosticComponent:
    """Check FMP (Financial Modeling Prep) API connectivity."""
    import os

    api_key = os.getenv("FMP_API_KEY", "")
    if not api_key:
        return DiagnosticComponent(
            status=HealthStatus.UNHEALTHY,
            message="API key not set",
        )

    # Ping a lightweight endpoint to verify connectivity
    start = datetime.now(ET)
    try:
        import httpx
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(
                "https://financialmodelingprep.com/stable/sector-performance-snapshot",
                params={"apikey": api_key, "date": datetime.now(ET).strftime("%Y-%m-%d")},
            )
        latency = (datetime.now(ET) - start).total_seconds() * 1000

        if resp.status_code == 200:
            data = resp.json()
            sector_count = len(data) if isinstance(data, list) else 0
            return DiagnosticComponent(
                status=HealthStatus.HEALTHY,
                message=f"Connected ({sector_count} sectors)",
                latency_ms=round(latency, 1),
                details={"plan": "FMP Premium", "sectors": sector_count},
            )
        elif resp.status_code == 401 or resp.status_code == 403:
            return DiagnosticComponent(
                status=HealthStatus.UNHEALTHY,
                message="Invalid API key",
                latency_ms=round(latency, 1),
            )
        else:
            return DiagnosticComponent(
                status=HealthStatus.DEGRADED,
                message=f"HTTP {resp.status_code}",
                latency_ms=round(latency, 1),
            )
    except Exception as e:
        latency = (datetime.now(ET) - start).total_seconds() * 1000
        return DiagnosticComponent(
            status=HealthStatus.UNHEALTHY,
            message=f"Unreachable: {e}",
            latency_ms=round(latency, 1),
        )


async def _check_heartbeat_health() -> DiagnosticComponent:
    """Check heartbeat engine status."""
    try:
        from backend.heartbeat.scheduler import get_heartbeat_scheduler

        scheduler = get_heartbeat_scheduler()
        if scheduler is None:
            return DiagnosticComponent(
                status=HealthStatus.UNKNOWN,
                message="Not initialized",
            )

        health = scheduler.get_health()
        is_running = health.get("is_running", False)
        cb_status = health.get("circuit_breaker_status", "unknown")

        if cb_status == "open":
            return DiagnosticComponent(
                status=HealthStatus.UNHEALTHY,
                message="Circuit breaker OPEN",
                details={"circuit_breaker": cb_status},
            )
        elif is_running:
            return DiagnosticComponent(
                status=HealthStatus.HEALTHY,
                message="Running",
                details={
                    "daily_suggestions": health.get("daily_suggestions", 0),
                    "circuit_breaker": cb_status,
                },
            )
        else:
            return DiagnosticComponent(
                status=HealthStatus.DEGRADED,
                message="Not running",
            )
    except ImportError:
        return DiagnosticComponent(
            status=HealthStatus.UNKNOWN,
            message="Module not available",
        )
    except Exception as e:
        return DiagnosticComponent(
            status=HealthStatus.UNHEALTHY,
            message=str(e),
        )


async def _check_gateway_health() -> DiagnosticComponent:
    """Ping the messaging gateway."""
    import os
    gateway_url = os.getenv("GATEWAY_API_URL", "http://localhost:18790")

    try:
        import httpx
        async with httpx.AsyncClient(timeout=3.0) as client:
            resp = await client.get(f"{gateway_url}/api/health")
            if resp.status_code == 200:
                return DiagnosticComponent(
                    status=HealthStatus.HEALTHY,
                    message="Connected",
                    latency_ms=round(resp.elapsed.total_seconds() * 1000, 1),
                )
            return DiagnosticComponent(
                status=HealthStatus.DEGRADED,
                message=f"HTTP {resp.status_code}",
            )
    except ImportError:
        return DiagnosticComponent(
            status=HealthStatus.UNKNOWN,
            message="httpx not available",
        )
    except Exception:
        return DiagnosticComponent(
            status=HealthStatus.UNHEALTHY,
            message="Gateway unreachable",
        )


def _check_env_completeness() -> DiagnosticComponent:
    """Check which required env vars are missing."""
    import os
    required = [
        "ANTHROPIC_API_KEY",
        "ETRADE_CONSUMER_KEY", "ETRADE_CONSUMER_SECRET",
    ]
    optional = [
        "FMP_API_KEY", "TELEGRAM_CHAT_ID",
        "CLAUDE_MODEL", "CLAUDE_DAILY_SPEND_LIMIT",
    ]

    missing_required = [k for k in required if not os.getenv(k)]
    missing_optional = [k for k in optional if not os.getenv(k)]

    if missing_required:
        return DiagnosticComponent(
            status=HealthStatus.UNHEALTHY,
            message=f"{len(missing_required)} required var(s) missing",
            details={"missing_required": missing_required, "missing_optional": missing_optional},
        )
    elif missing_optional:
        return DiagnosticComponent(
            status=HealthStatus.DEGRADED,
            message=f"All required set, {len(missing_optional)} optional missing",
            details={"missing_optional": missing_optional},
        )
    else:
        return DiagnosticComponent(
            status=HealthStatus.HEALTHY,
            message="All variables configured",
        )


class FullHealthResponse(BaseModel):
    """Complete health response including all components."""
    status: HealthStatus
    version: str = "1.0.0"
    uptime_seconds: float
    timestamp: datetime
    database: str
    components: list[ComponentHealth] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


@router.get("/full", response_model=FullHealthResponse)
async def full_health_check() -> FullHealthResponse:
    """
    Complete health check including database connectivity.

    This endpoint combines all health checks and explicitly includes
    the database connectivity status in the response.
    """
    components: list[ComponentHealth] = []
    warnings: list[str] = []
    overall_status = HealthStatus.HEALTHY
    database_status = "disconnected"

    # Check database first
    try:
        from backend.db.connection import get_engine
        from sqlalchemy import text

        start_time = datetime.now(ET)
        engine = get_engine()
        async with engine.begin() as conn:
            await conn.execute(text("SELECT 1"))
        latency = (datetime.now(ET) - start_time).total_seconds() * 1000

        database_status = "connected"
        components.append(ComponentHealth(
            name="database",
            status=HealthStatus.HEALTHY,
            message="Connected",
            latency_ms=latency,
            last_check=datetime.now(ET),
        ))
    except ImportError:
        database_status = "disconnected"
        components.append(ComponentHealth(
            name="database",
            status=HealthStatus.UNKNOWN,
            message="Database module not available",
            last_check=datetime.now(ET),
        ))
    except Exception as e:
        database_status = "disconnected"
        overall_status = HealthStatus.UNHEALTHY
        warnings.append(f"database: {e}")
        components.append(ComponentHealth(
            name="database",
            status=HealthStatus.UNHEALTHY,
            message=str(e),
            last_check=datetime.now(ET),
        ))

    # Run all registered health checks
    if _health_checks:
        check_tasks = [
            check_component_health(name, check)
            for name, check in _health_checks.items()
        ]
        results = await asyncio.gather(*check_tasks, return_exceptions=True)

        for result in results:
            if isinstance(result, Exception):
                components.append(ComponentHealth(
                    name="unknown",
                    status=HealthStatus.UNHEALTHY,
                    message=str(result),
                    last_check=datetime.now(ET),
                ))
                overall_status = HealthStatus.UNHEALTHY
            elif isinstance(result, ComponentHealth):
                components.append(result)
                if result.status == HealthStatus.UNHEALTHY:
                    overall_status = HealthStatus.UNHEALTHY
                    warnings.append(f"{result.name}: {result.message}")
                elif result.status == HealthStatus.DEGRADED and overall_status != HealthStatus.UNHEALTHY:
                    overall_status = HealthStatus.DEGRADED
                    warnings.append(f"{result.name}: {result.message}")

    return FullHealthResponse(
        status=overall_status,
        uptime_seconds=get_uptime_seconds(),
        timestamp=datetime.now(ET),
        database=database_status,
        components=components,
        warnings=warnings,
    )


# =============================================================================
# Heartbeat Health Check
# =============================================================================

class HeartbeatHealthResponse(BaseModel):
    """Response for heartbeat engine health check."""
    status: HealthStatus
    is_running: bool
    last_heartbeat_run: Optional[str] = None
    next_scheduled_run: Optional[str] = None
    daily_suggestion_count: int = 0
    circuit_breaker_status: str = "unknown"
    daily_api_spend: float = 0.0
    message: str
    timestamp: datetime


@router.get("/heartbeat", response_model=HeartbeatHealthResponse)
async def heartbeat_health_check() -> HeartbeatHealthResponse:
    """
    Get heartbeat engine health data.

    Returns: last_heartbeat_run, next_scheduled_run, daily_suggestion_count,
    circuit_breaker_status, daily_api_spend.
    """
    try:
        from backend.heartbeat.scheduler import get_heartbeat_scheduler

        scheduler = get_heartbeat_scheduler()
        if scheduler is None:
            return HeartbeatHealthResponse(
                status=HealthStatus.UNKNOWN,
                is_running=False,
                message="Heartbeat scheduler not initialized",
                timestamp=datetime.now(ET),
            )

        health = scheduler.get_health()
        is_running = health.get("is_running", False)
        cb_status = health.get("circuit_breaker_status", "unknown")

        if cb_status == "open":
            hb_status = HealthStatus.UNHEALTHY
            message = "Circuit breaker is OPEN — heartbeat paused"
        elif is_running:
            hb_status = HealthStatus.HEALTHY
            message = "Heartbeat engine running"
        else:
            hb_status = HealthStatus.DEGRADED
            message = "Heartbeat engine not running"

        # Extract next scheduled run from jobs dict
        jobs = health.get("jobs", {})
        next_run_times = [
            j["next_run"] for j in jobs.values()
            if j.get("next_run") is not None
        ]
        next_scheduled = min(next_run_times) if next_run_times else None

        return HeartbeatHealthResponse(
            status=hb_status,
            is_running=is_running,
            last_heartbeat_run=health.get("last_heartbeat_run"),
            next_scheduled_run=next_scheduled,
            daily_suggestion_count=health.get("daily_suggestions", 0),
            circuit_breaker_status=cb_status,
            daily_api_spend=health.get("daily_api_spend", 0.0),
            message=message,
            timestamp=datetime.now(ET),
        )

    except ImportError:
        return HeartbeatHealthResponse(
            status=HealthStatus.UNKNOWN,
            is_running=False,
            message="Heartbeat module not available",
            timestamp=datetime.now(ET),
        )
    except Exception as e:
        return HeartbeatHealthResponse(
            status=HealthStatus.UNHEALTHY,
            is_running=False,
            message=f"Error checking heartbeat: {e}",
            timestamp=datetime.now(ET),
        )
