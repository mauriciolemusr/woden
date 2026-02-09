"""
Woden Trading Assistant - Configuration Router API

REST API endpoints for system configuration management.
"""
from datetime import datetime, time
from typing import Any, Optional
from uuid import UUID
import logging
import os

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


class CredentialUpdateRequest(BaseModel):
    """Request to update a credential value."""
    key: str = Field(..., description="Credential key (e.g., 'ANTHROPIC_API_KEY')")
    value: str = Field(..., description="New credential value")


class CredentialUpdateResponse(BaseModel):
    """Response from credential update."""
    success: bool
    key: str
    restart_required: bool
    message: str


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


# =========================================================================
# Environment Variables Endpoint
# =========================================================================

_SENSITIVE_KEYWORDS = {"KEY", "SECRET", "TOKEN", "PASSWORD", "PASS"}

_ENV_VAR_CATEGORIES: dict[str, list[str]] = {
    "core": [
        "WODEN_ENV", "TRADING_MODE", "LOG_LEVEL",
    ],
    "claude": [
        "ANTHROPIC_API_KEY", "CLAUDE_MODEL", "CLAUDE_MAX_TOKENS",
        "CLAUDE_DAILY_SPEND_LIMIT",
    ],
    "trading_safety": [
        "MAX_POSITION_SIZE_PCT", "MAX_DAILY_LOSS", "MAX_DRAWDOWN_PCT",
        "MAX_CONCURRENT_POSITIONS", "MIN_CONFIDENCE_TO_PROPOSE",
        "APPROVAL_TIMEOUT_SECONDS", "MAX_PROPOSALS_PER_HOUR",
    ],
    "heartbeat": [
        "HEARTBEAT_CHECK_INTERVAL", "HEARTBEAT_MORNING_SCAN",
        "HEARTBEAT_EOD_REVIEW", "HEARTBEAT_WEEKEND_INTERVAL",
    ],
    "whatsapp": [
        "WHATSAPP_OWNER_PHONE", "WHATSAPP_CHAT_ID",
        "WHATSAPP_ENABLED",
    ],
    "connections": [
        "DATABASE_URL", "ETRADE_CONSUMER_KEY", "ETRADE_CONSUMER_SECRET",
        "ETRADE_SANDBOX_URL", "ETRADE_PROD_URL",
        "FMP_API_KEY", "SERVER_HOST", "SERVER_PORT",
    ],
}


def _mask_value(key: str, value: str) -> str:
    """Mask sensitive values server-side."""
    upper = key.upper()

    # Phone numbers: show last 4 digits
    if "PHONE" in upper:
        return f"***{value[-4:]}" if len(value) >= 4 else "***"

    # Sensitive keys: first 3 + ... + last 3
    if any(kw in upper for kw in _SENSITIVE_KEYWORDS):
        if len(value) <= 6:
            return "******"
        return f"{value[:3]}...{value[-3:]}"

    return value


def _is_sensitive(key: str) -> bool:
    upper = key.upper()
    return any(kw in upper for kw in _SENSITIVE_KEYWORDS) or "PHONE" in upper


def _is_restart_required(key: str) -> bool:
    """Env vars that require a restart to take effect."""
    restart_keys = {
        "ANTHROPIC_API_KEY", "CLAUDE_MAX_TOKENS",
        "DATABASE_URL",
        "ETRADE_CONSUMER_KEY", "ETRADE_CONSUMER_SECRET",
        "ETRADE_SANDBOX_URL", "ETRADE_PROD_URL",
        "SERVER_HOST", "SERVER_PORT",
        "HEARTBEAT_CHECK_INTERVAL", "HEARTBEAT_MORNING_SCAN",
        "HEARTBEAT_EOD_REVIEW", "HEARTBEAT_WEEKEND_INTERVAL",
        "WHATSAPP_OWNER_PHONE",
    }
    return key in restart_keys


@router.get("/environment-vars")
async def get_environment_vars():
    """
    Get categorized environment variables with sensitive masking.

    Returns a curated, categorized view of os.getenv() values.
    Sensitive values (keys containing KEY, SECRET, TOKEN, PASSWORD)
    are masked server-side.
    """
    result: dict[str, list[dict[str, Any]]] = {}

    for category, var_names in _ENV_VAR_CATEGORIES.items():
        items = []
        for var in var_names:
            raw = os.getenv(var)
            if raw is None:
                continue
            items.append({
                "key": var,
                "value": _mask_value(var, raw) if _is_sensitive(var) else raw,
                "sensitive": _is_sensitive(var),
                "restart_required": _is_restart_required(var),
            })
        result[category] = items

    return result


# =========================================================================
# Credential Update Endpoint
# =========================================================================

# Whitelisted credential keys (env var name -> config dot key for in-memory update)
_CREDENTIAL_WHITELIST: dict[str, str] = {
    "ANTHROPIC_API_KEY": "anthropic_api_key",
    "CLAUDE_MODEL": "claude.model",
    "CLAUDE_DAILY_SPEND_LIMIT": "claude.daily_spend_limit",
    "ETRADE_CONSUMER_KEY": "etrade.consumer_key",
    "ETRADE_CONSUMER_SECRET": "etrade.consumer_secret",
    "FMP_API_KEY": "fmp.api_key",
    "WHATSAPP_OWNER_PHONE": "whatsapp.owner_phone",
    "WHATSAPP_CHAT_ID": "whatsapp.chat_id",
    "DATABASE_URL": "database.url",
}

# Keys that take effect immediately without restart
_HOT_RELOAD_KEYS = {"CLAUDE_MODEL", "CLAUDE_DAILY_SPEND_LIMIT", "WHATSAPP_CHAT_ID", "FMP_API_KEY"}


@router.put("/credential", response_model=CredentialUpdateResponse)
async def update_credential(
    request: CredentialUpdateRequest,
    config: ConfigManager = Depends(get_config_manager),
    db: AsyncSession = Depends(get_db_session),
):
    """
    Update a credential value.

    Saves to the database (encrypted for sensitive keys) and updates
    os.environ so the value takes effect immediately where possible.
    """
    if request.key not in _CREDENTIAL_WHITELIST:
        raise HTTPException(
            status_code=400,
            detail=f"Key '{request.key}' is not an allowed credential key. "
                   f"Allowed: {sorted(_CREDENTIAL_WHITELIST.keys())}",
        )

    config_key = _CREDENTIAL_WHITELIST[request.key]
    restart_required = request.key not in _HOT_RELOAD_KEYS

    # Persist to database (SettingsRepository auto-encrypts sensitive keys)
    repo = SettingsRepository(db)
    await repo.set(config_key, request.value)
    await db.commit()

    # Update os.environ so it's visible immediately
    os.environ[request.key] = request.value

    # Update in-memory config
    config.set(config_key, request.value, persist=False)

    # Hot-reload: apply CLAUDE_MODEL to the live AI client
    if request.key == "CLAUDE_MODEL":
        try:
            from backend.main import app_state
            if app_state.ai_client:
                app_state.ai_client.model = request.value
                logger.info(f"Hot-reloaded Claude model to: {request.value}")
        except ImportError:
            pass

    # Hot-reload: reset FMP HTTP client so next call picks up new key
    if request.key == "FMP_API_KEY":
        try:
            from backend.ai.tools.fmp import reset_http_client
            reset_http_client()
            logger.info("Hot-reloaded FMP API key")
        except ImportError:
            pass

    logger.info(f"Credential updated: {request.key} (restart_required={restart_required})")

    return CredentialUpdateResponse(
        success=True,
        key=request.key,
        restart_required=restart_required,
        message=f"Credential saved. {'Restart required for full effect.' if restart_required else 'Applied immediately.'}",
    )
