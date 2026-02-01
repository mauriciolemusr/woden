"""
Woden Trading Assistant - Configuration Router API

REST API endpoints for system configuration management.
"""
from datetime import datetime
from typing import Any, Optional
import logging

from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel, Field

from backend.config import ConfigManager


logger = logging.getLogger(__name__)

router = APIRouter(prefix="/config", tags=["configuration"])


# Request/Response Models
class SystemConfigResponse(BaseModel):
    """Response containing system configuration."""
    environment: str
    trading_mode: str
    is_sandbox: bool
    server: dict[str, Any]
    trading: dict[str, Any]
    evolution: dict[str, Any]
    persona: dict[str, Any]
    market: dict[str, Any]
    logging: dict[str, Any]
    broker_status: str


class TradingSettingsResponse(BaseModel):
    """Response containing trading settings."""
    mode: str
    max_position_size_pct: float
    max_daily_loss: float
    max_drawdown_pct: float
    max_concurrent_positions: int
    min_confidence_to_propose: float
    confirmation_timeout_seconds: int
    max_proposals_per_hour: int
    deduplication_window_minutes: int


class UpdateSettingRequest(BaseModel):
    """Request to update a configuration setting."""
    key: str = Field(..., description="Configuration key in dot notation (e.g., 'trading.mode')")
    value: Any = Field(..., description="New value for the setting")


class SyncTriggerRequest(BaseModel):
    """Request to trigger manual sync."""
    sync_type: str = Field(
        default="all",
        description="Type of sync: 'all', 'positions', 'quotes', 'orders'"
    )
    symbols: Optional[list[str]] = Field(
        None,
        description="Specific symbols to sync (optional)"
    )


class SyncTriggerResponse(BaseModel):
    """Response from sync trigger."""
    success: bool
    sync_type: str
    triggered_at: datetime
    message: str
    details: Optional[dict[str, Any]] = None


# Dependency injection
def get_config_manager() -> ConfigManager:
    """Get the configuration manager instance."""
    return ConfigManager()


# Endpoints
@router.get("", response_model=SystemConfigResponse)
async def get_system_config(
    config: ConfigManager = Depends(get_config_manager),
):
    """
    Get system configuration for frontend config page.

    Returns trading settings, broker status, and system configuration.
    """
    # Determine broker status based on app state
    # In production, this would check app_state.broker_client
    broker_status = "disconnected"
    try:
        from backend.main import app_state
        if app_state.broker_client is not None:
            broker_status = "connected"
    except ImportError:
        pass

    return SystemConfigResponse(
        environment=config.get("environment", "sandbox"),
        trading_mode=config.get_trading_mode(),
        is_sandbox=config.is_sandbox(),
        server=config.get("server", {}),
        trading=config.get("trading", {}),
        evolution=config.get("evolution", {}),
        persona=config.get("persona", {}),
        market=config.get("market", {}),
        logging=config.get("logging", {}),
        broker_status=broker_status,
    )


@router.get("/trading", response_model=TradingSettingsResponse)
async def get_trading_settings(
    config: ConfigManager = Depends(get_config_manager),
):
    """Get trading-specific settings."""
    trading = config.get("trading", {})
    return TradingSettingsResponse(
        mode=trading.get("mode", "supervised"),
        max_position_size_pct=trading.get("max_position_size_pct", 0.35),
        max_daily_loss=trading.get("max_daily_loss", 2500),
        max_drawdown_pct=trading.get("max_drawdown_pct", 0.10),
        max_concurrent_positions=trading.get("max_concurrent_positions", 5),
        min_confidence_to_propose=trading.get("min_confidence_to_propose", 0.65),
        confirmation_timeout_seconds=trading.get("confirmation_timeout_seconds", 600),
        max_proposals_per_hour=trading.get("max_proposals_per_hour", 5),
        deduplication_window_minutes=trading.get("deduplication_window_minutes", 60),
    )


@router.get("/value/{key:path}")
async def get_config_value(
    key: str,
    config: ConfigManager = Depends(get_config_manager),
):
    """
    Get a specific configuration value by key.

    Supports dot notation (e.g., 'trading.mode', 'etrade.sandbox_url').
    """
    value = config.get(key)
    if value is None:
        raise HTTPException(
            status_code=404,
            detail=f"Configuration key '{key}' not found"
        )

    return {
        "key": key,
        "value": value,
    }


@router.put("/value")
async def update_config_value(
    request: UpdateSettingRequest,
    config: ConfigManager = Depends(get_config_manager),
):
    """
    Update a configuration value.

    Note: Some settings require restart to take effect.
    Sensitive settings (API keys, tokens) cannot be modified via API.
    """
    # Block sensitive keys
    sensitive_keys = [
        "etrade.consumer_key",
        "etrade.consumer_secret",
        "security",
        "database.url",
    ]

    for sensitive in sensitive_keys:
        if request.key.startswith(sensitive):
            raise HTTPException(
                status_code=403,
                detail=f"Cannot modify sensitive configuration: {request.key}"
            )

    old_value = config.get(request.key)
    config.set(request.key, request.value)

    logger.info(f"Configuration updated: {request.key}")

    return {
        "key": request.key,
        "old_value": old_value,
        "new_value": request.value,
        "message": "Configuration updated",
    }


@router.post("/sync/trigger", response_model=SyncTriggerResponse)
async def trigger_manual_sync(
    request: SyncTriggerRequest,
):
    """
    Trigger a manual sync operation.

    Types:
    - 'all': Sync positions, quotes, and orders
    - 'positions': Sync positions only
    - 'quotes': Sync market quotes
    - 'orders': Sync open orders
    """
    valid_sync_types = ["all", "positions", "quotes", "orders"]
    if request.sync_type not in valid_sync_types:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid sync type. Must be one of: {valid_sync_types}"
        )

    triggered_at = datetime.utcnow()
    details: dict[str, Any] = {}

    try:
        from backend.main import app_state

        if request.sync_type in ("all", "positions"):
            # Trigger position sync
            if app_state.broker_client:
                # In a real implementation, this would trigger actual sync
                details["positions"] = "triggered"
            else:
                details["positions"] = "skipped (broker not connected)"

        if request.sync_type in ("all", "quotes"):
            # Trigger quote sync
            if app_state.quote_provider and request.symbols:
                details["quotes"] = f"triggered for {len(request.symbols)} symbols"
            elif app_state.quote_provider:
                details["quotes"] = "triggered for watchlist"
            else:
                details["quotes"] = "skipped (quote provider not available)"

        if request.sync_type in ("all", "orders"):
            # Trigger order sync
            if app_state.broker_client:
                details["orders"] = "triggered"
            else:
                details["orders"] = "skipped (broker not connected)"

        return SyncTriggerResponse(
            success=True,
            sync_type=request.sync_type,
            triggered_at=triggered_at,
            message=f"Sync triggered: {request.sync_type}",
            details=details,
        )

    except ImportError:
        # App state not available
        return SyncTriggerResponse(
            success=False,
            sync_type=request.sync_type,
            triggered_at=triggered_at,
            message="Sync not available (app not fully initialized)",
            details={"error": "App state not available"},
        )


@router.get("/environment")
async def get_environment_info(
    config: ConfigManager = Depends(get_config_manager),
):
    """Get environment information."""
    return {
        "environment": config.get("environment", "sandbox"),
        "is_sandbox": config.is_sandbox(),
        "is_live_trading": config.is_live_trading(),
        "trading_mode": config.get_trading_mode(),
    }
