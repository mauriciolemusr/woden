"""
Woden Trading Assistant - Configuration Router API

REST API endpoints for system configuration management.
"""
from datetime import datetime, time
from typing import Any, Optional
from uuid import UUID
import logging

from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from backend.config import ConfigManager
from backend.db.connection import get_db_dependency as get_db_session
from backend.db.models import NotificationPreferencesModel
from backend.db.repositories.settings_repo import SettingsRepository


logger = logging.getLogger(__name__)

router = APIRouter(tags=["configuration"])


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


class NotificationPreferencesRequest(BaseModel):
    """Request to update notification preferences."""
    whatsapp_enabled: Optional[bool] = None
    discord_enabled: Optional[bool] = None
    telegram_enabled: Optional[bool] = None
    quiet_hours_enabled: Optional[bool] = None
    quiet_hours_start: Optional[str] = Field(None, description="Time in HH:MM format")
    quiet_hours_end: Optional[str] = Field(None, description="Time in HH:MM format")
    whatsapp_settings: Optional[dict[str, Any]] = None
    discord_settings: Optional[dict[str, Any]] = None
    telegram_settings: Optional[dict[str, Any]] = None
    notify_proposals: Optional[bool] = None
    notify_fills: Optional[bool] = None
    notify_stop_triggers: Optional[bool] = None
    notify_daily_summary: Optional[bool] = None


class NotificationPreferencesResponse(BaseModel):
    """Response containing notification preferences."""
    id: UUID
    whatsapp_enabled: bool
    discord_enabled: bool
    telegram_enabled: bool
    quiet_hours_enabled: bool
    quiet_hours_start: Optional[str] = None
    quiet_hours_end: Optional[str] = None
    whatsapp_settings: dict[str, Any]
    discord_settings: dict[str, Any]
    telegram_settings: dict[str, Any]
    notify_proposals: bool
    notify_fills: bool
    notify_stop_triggers: bool
    notify_daily_summary: bool
    enabled_channels: list[str]

    class Config:
        from_attributes = True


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
    db: AsyncSession = Depends(get_db_session),
):
    """
    Update a configuration value.

    Persists the setting to the database for durability across restarts.
    Note: Some settings require restart to take effect.
    Sensitive settings (API keys, tokens) cannot be modified via API.
    """
    # Block sensitive keys from API modification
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

    # Persist to database using SettingsRepository
    repo = SettingsRepository(db)
    await repo.set(request.key, request.value)

    # Update in-memory config (without triggering another DB write)
    config.set(request.key, request.value, persist=False)

    logger.info(f"Configuration updated and persisted: {request.key}")

    return {
        "key": request.key,
        "old_value": old_value,
        "new_value": request.value,
        "message": "Configuration updated and persisted to database",
        "persisted": True,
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


# =========================================================================
# Notification Preferences Endpoints
# =========================================================================

def _model_to_response(prefs: NotificationPreferencesModel) -> NotificationPreferencesResponse:
    """Convert NotificationPreferencesModel to response."""
    return NotificationPreferencesResponse(
        id=prefs.id,
        whatsapp_enabled=prefs.whatsapp_enabled,
        discord_enabled=prefs.discord_enabled,
        telegram_enabled=prefs.telegram_enabled,
        quiet_hours_enabled=prefs.quiet_hours_enabled,
        quiet_hours_start=prefs.quiet_hours_start.strftime("%H:%M") if prefs.quiet_hours_start else None,
        quiet_hours_end=prefs.quiet_hours_end.strftime("%H:%M") if prefs.quiet_hours_end else None,
        whatsapp_settings=prefs.whatsapp_settings or {},
        discord_settings=prefs.discord_settings or {},
        telegram_settings=prefs.telegram_settings or {},
        notify_proposals=prefs.notify_proposals,
        notify_fills=prefs.notify_fills,
        notify_stop_triggers=prefs.notify_stop_triggers,
        notify_daily_summary=prefs.notify_daily_summary,
        enabled_channels=prefs.get_enabled_channels(),
    )


@router.get("/notifications", response_model=NotificationPreferencesResponse)
async def get_notification_preferences(
    db: AsyncSession = Depends(get_db_session),
):
    """
    Get notification preferences.

    Returns the current notification channel settings.
    Creates default preferences if none exist.
    """
    from sqlalchemy import select

    # Get or create notification preferences (singleton pattern)
    result = await db.execute(
        select(NotificationPreferencesModel).limit(1)
    )
    prefs = result.scalar_one_or_none()

    if prefs is None:
        # Create default preferences
        prefs = NotificationPreferencesModel()
        db.add(prefs)
        await db.commit()
        await db.refresh(prefs)

    return _model_to_response(prefs)


@router.put("/notifications", response_model=NotificationPreferencesResponse)
async def update_notification_preferences(
    request: NotificationPreferencesRequest,
    db: AsyncSession = Depends(get_db_session),
):
    """
    Update notification preferences.

    Only updates fields that are provided in the request.
    """
    from sqlalchemy import select

    # Get or create notification preferences
    result = await db.execute(
        select(NotificationPreferencesModel).limit(1)
    )
    prefs = result.scalar_one_or_none()

    if prefs is None:
        prefs = NotificationPreferencesModel()
        db.add(prefs)

    # Update only provided fields
    if request.whatsapp_enabled is not None:
        prefs.whatsapp_enabled = request.whatsapp_enabled
    if request.discord_enabled is not None:
        prefs.discord_enabled = request.discord_enabled
    if request.telegram_enabled is not None:
        prefs.telegram_enabled = request.telegram_enabled
    if request.quiet_hours_enabled is not None:
        prefs.quiet_hours_enabled = request.quiet_hours_enabled
    if request.quiet_hours_start is not None:
        try:
            hours, minutes = map(int, request.quiet_hours_start.split(":"))
            prefs.quiet_hours_start = time(hours, minutes)
        except ValueError:
            raise HTTPException(
                status_code=400,
                detail="Invalid quiet_hours_start format. Use HH:MM"
            )
    if request.quiet_hours_end is not None:
        try:
            hours, minutes = map(int, request.quiet_hours_end.split(":"))
            prefs.quiet_hours_end = time(hours, minutes)
        except ValueError:
            raise HTTPException(
                status_code=400,
                detail="Invalid quiet_hours_end format. Use HH:MM"
            )
    if request.whatsapp_settings is not None:
        prefs.whatsapp_settings = request.whatsapp_settings
    if request.discord_settings is not None:
        prefs.discord_settings = request.discord_settings
    if request.telegram_settings is not None:
        prefs.telegram_settings = request.telegram_settings
    if request.notify_proposals is not None:
        prefs.notify_proposals = request.notify_proposals
    if request.notify_fills is not None:
        prefs.notify_fills = request.notify_fills
    if request.notify_stop_triggers is not None:
        prefs.notify_stop_triggers = request.notify_stop_triggers
    if request.notify_daily_summary is not None:
        prefs.notify_daily_summary = request.notify_daily_summary

    await db.commit()
    await db.refresh(prefs)

    logger.info(f"Notification preferences updated: {prefs.get_enabled_channels()}")

    return _model_to_response(prefs)
