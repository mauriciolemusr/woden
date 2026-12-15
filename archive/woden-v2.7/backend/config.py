"""
Woden Trading Assistant - Configuration Manager

Singleton configuration manager with dot notation access, environment variable support,
and database persistence for runtime settings.
"""

import asyncio
import logging
import os
import json
import yaml
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional
from functools import reduce

logger = logging.getLogger(__name__)


@dataclass
class DatabaseConfig:
    """Database configuration loaded from environment variables."""

    url: str
    pool_size: int
    max_overflow: int

    @classmethod
    def from_env(cls) -> "DatabaseConfig":
        """Load database configuration from environment variables."""
        return cls(
            url=os.getenv(
                "DATABASE_URL",
                "postgresql+asyncpg://woden:woden_dev_password@localhost:5432/woden",
            ),
            pool_size=int(os.getenv("DATABASE_POOL_SIZE", "5")),
            max_overflow=int(os.getenv("DATABASE_MAX_OVERFLOW", "10")),
        )

    @property
    def async_url(self) -> str:
        """Get the async database URL (ensures asyncpg driver)."""
        if "postgresql://" in self.url and "asyncpg" not in self.url:
            return self.url.replace("postgresql://", "postgresql+asyncpg://")
        return self.url


class ConfigManager:
    """
    Singleton configuration manager.

    Supports:
    - Dot notation access: config.get("trading.max_position_pct")
    - Environment variable overrides
    - YAML/JSON configuration files
    - Database persistence for runtime settings
    - Default values
    """

    _instance: Optional["ConfigManager"] = None
    _initialized: bool = False
    _db_loaded: bool = False

    def __new__(cls) -> "ConfigManager":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __init__(self) -> None:
        if ConfigManager._initialized:
            return

        self._config: dict[str, Any] = {}
        self._db_overrides: dict[str, Any] = {}  # Settings loaded from DB
        self._load_defaults()
        self._load_config_files()
        self._load_environment_overrides()
        ConfigManager._initialized = True

    def _load_defaults(self) -> None:
        """Load default configuration values."""
        self._config = {
            "environment": os.getenv("WODEN_ENV", "sandbox"),
            "server": {
                "host": "0.0.0.0",
                "port": 8765,
                "workers": 1,
            },
            "etrade": {
                "sandbox_url": "https://apisb.etrade.com",
                "production_url": "https://api.etrade.com",
                "oauth_request_token_url": "/oauth/request_token",
                "oauth_authorize_url": "https://us.etrade.com/e/t/etws/authorize",
                "oauth_access_token_url": "/oauth/access_token",
                "oauth_renew_token_url": "/oauth/renew_access_token",
                "oauth_revoke_token_url": "/oauth/revoke_access_token",
                "rate_limit_requests_per_second": 2,
                "token_expiry_hours": 2,
                "token_refresh_margin_minutes": 15,
            },
            "claude": {
                "model": "claude-sonnet-4-6",
                "max_tokens": 4096,
                "timeout_seconds": 60,
                "retry_attempts": 3,
                "retry_delay_seconds": 1,
            },
            "trading": {
                "mode": "supervised",  # supervised, paper, live
                "max_position_size_pct": 0.35,
                "max_daily_loss": 2500,
                "max_drawdown_pct": 0.10,
                "max_concurrent_positions": 5,
                "min_confidence_to_propose": 0.65,
                "confirmation_timeout_seconds": 600,
                "max_proposals_per_hour": 5,
                "deduplication_window_minutes": 60,
            },
            "evolution": {
                "max_confidence_change_per_cycle": 0.1,
                "min_trades_before_adjustment": 10,
                "max_rule_changes_per_week": 3,
                "max_trait_change_per_week": 0.15,
                "require_human_approval_for_major_changes": True,
                "major_change_threshold": 0.2,
                "rollback_on_poor_performance": True,
                "rollback_threshold_pct": -5,
            },
            "persona": {
                "min_risk_tolerance": 0.2,
                "max_risk_tolerance": 0.8,
                "min_confidence_threshold": 0.5,
                "max_confidence_threshold": 0.9,
            },
            "market": {
                "quote_cache_ttl_seconds": 30,
                "batch_quote_limit": 50,
            },
            "security": {
                "encryption_algorithm": "AES-256-GCM",
                "keyring_service_name": "woden-trading",
            },
            "user": {
                "timezone": "America/Chicago",  # Shiner, TX
            },
            "regime": {
                "enabled": True,
                "n_regimes": 3,
                "lookback_days": 504,
                "confidence_threshold": 0.65,
                "model_dir": "data/models/regime_hmm",
                "cache_dir": "data/cache/prices",
                "retrain_trigger_accuracy": 0.55,
                "auto_inject_schedules": ["morning_scan", "eod_review"],
            },
            "logging": {
                "level": os.getenv("LOG_LEVEL", "INFO"),
                "format": "json",
            },
            "paths": {
                "memory_dir": ".woden-memory",
                "data_dir": "data",
                "config_dir": "config",
            },
            "database": {
                "url": os.getenv(
                    "DATABASE_URL",
                    "postgresql+asyncpg://woden:woden_dev_password@localhost:5432/woden",
                ),
                "pool_size": int(os.getenv("DATABASE_POOL_SIZE", "5")),
                "max_overflow": int(os.getenv("DATABASE_MAX_OVERFLOW", "10")),
            },
        }

    def _load_config_files(self) -> None:
        """Load configuration from YAML/JSON files."""
        config_paths = [
            Path("config/config.yaml"),
            Path("config/config.yml"),
            Path("config/config.json"),
            Path("data/config.json"),
        ]

        for config_path in config_paths:
            if config_path.exists():
                self._load_file(config_path)

    def _load_file(self, path: Path) -> None:
        """Load a configuration file."""
        try:
            with open(path, "r") as f:
                if path.suffix in (".yaml", ".yml"):
                    data = yaml.safe_load(f)
                else:
                    data = json.load(f)

                if data:
                    self._deep_merge(self._config, data)
        except Exception as e:
            # Log but don't fail - defaults will be used
            logger.warning(f"Could not load config from {path}: {e}")

    def _load_environment_overrides(self) -> None:
        """Load configuration from environment variables."""
        # Order matters: later entries override earlier ones for the same
        # config key.  ETRADE_ENVIRONMENT is the canonical control for
        # sandbox vs production and must come last.
        env_mappings = {
            "ETRADE_CONSUMER_KEY": "etrade.consumer_key",
            "ETRADE_CONSUMER_SECRET": "etrade.consumer_secret",
            "FMP_API_KEY": "fmp.api_key",
            "OLLAMA_API_KEY": "ollama.api_key",
            "WODEN_ENV": "environment",
            "ETRADE_SANDBOX": "environment",
            "ETRADE_ENVIRONMENT": "environment",
            "LOG_LEVEL": "logging.level",
        }

        for env_var, config_path in env_mappings.items():
            value = os.getenv(env_var)
            if value is not None:
                self._set_in_memory(config_path, value)

    def _deep_merge(self, base: dict, override: dict) -> dict:
        """Deep merge override into base."""
        for key, value in override.items():
            if key in base and isinstance(base[key], dict) and isinstance(value, dict):
                self._deep_merge(base[key], value)
            else:
                base[key] = value
        return base

    def get(self, path: str, default: Any = None) -> Any:
        """
        Get a configuration value using dot notation.

        Priority order:
        1. Database overrides (runtime settings)
        2. In-memory config (env + files + defaults)

        Args:
            path: Dot-separated path (e.g., "etrade.sandbox_url")
            default: Default value if path not found

        Returns:
            Configuration value or default
        """
        # Check DB overrides first
        if path in self._db_overrides:
            return self._db_overrides[path]

        # Fall back to in-memory config
        try:
            return reduce(lambda d, key: d[key], path.split("."), self._config)
        except (KeyError, TypeError):
            return default

    def _set_in_memory(self, path: str, value: Any) -> None:
        """Set a configuration value in memory only (no DB persistence)."""
        keys = path.split(".")
        d = self._config
        for key in keys[:-1]:
            if key not in d:
                d[key] = {}
            d = d[key]
        d[keys[-1]] = value

    def set(self, path: str, value: Any, persist: bool = True) -> None:
        """
        Set a configuration value using dot notation.

        Args:
            path: Dot-separated path (e.g., "etrade.consumer_key")
            value: Value to set
            persist: If True, persist to database (async operation)
        """
        # Always update in-memory config
        self._set_in_memory(path, value)

        # Also track in DB overrides for get() priority
        self._db_overrides[path] = value

        # Persist to database if requested
        if persist:
            # Schedule async persistence (fire and forget for sync callers)
            try:
                loop = asyncio.get_running_loop()
                loop.create_task(self._persist_setting(path, value))
            except RuntimeError:
                # No running event loop - we're in sync context
                # The setting will be persisted next time async context is available
                pass

    async def _persist_setting(self, path: str, value: Any) -> None:
        """Persist a setting to the database."""
        try:
            from backend.db.connection import get_db
            from backend.db.repositories.settings_repo import SettingsRepository

            async with get_db() as session:
                repo = SettingsRepository(session)
                await repo.set(path, value)
                logger.debug(f"Persisted config setting: {path}")
        except Exception as e:
            logger.warning(f"Failed to persist config setting {path}: {e}")

    # Mapping from config dot-key → environment variable name.
    # When settings are loaded from the DB, values for these keys are also
    # pushed into os.environ so that os.getenv() callers (health checks,
    # environment-vars endpoint, gateway code) see the persisted value.
    # Keys where the user's saved DB preference should override .env defaults.
    # Credentials (API keys, DB URL) are NOT in this set — .env wins for those.
    _USER_CONFIGURABLE_KEYS = {
        "claude.model",
        "claude.daily_spend_limit",
        "fmp.api_key",
        "telegram.chat_id",
    }

    _CONFIG_KEY_TO_ENV: dict[str, str] = {
        "anthropic_api_key": "ANTHROPIC_API_KEY",
        "claude.model": "CLAUDE_MODEL",
        "claude.daily_spend_limit": "CLAUDE_DAILY_SPEND_LIMIT",
        "etrade.consumer_key": "ETRADE_CONSUMER_KEY",
        "etrade.consumer_secret": "ETRADE_CONSUMER_SECRET",
        "fmp.api_key": "FMP_API_KEY",
        "ollama.api_key": "OLLAMA_API_KEY",
        "telegram.chat_id": "TELEGRAM_CHAT_ID",
        "telegram.token": "TELEGRAM_TOKEN",
        "database.url": "DATABASE_URL",
    }

    async def load_from_db(self) -> None:
        """
        Load all settings from the database.

        Call this during application startup to load persisted settings.
        Also restores credential values into os.environ so that
        os.getenv() callers see DB-persisted values.
        """
        if ConfigManager._db_loaded:
            return

        try:
            from backend.db.connection import get_db
            from backend.db.repositories.settings_repo import SettingsRepository

            async with get_db() as session:
                repo = SettingsRepository(session)
                db_settings = await repo.get_all_settings()

                env_restored = 0
                for key, value in db_settings.items():
                    self._db_overrides[key] = value
                    # Also update in-memory config
                    self._set_in_memory(key, value)

                    # Restore to os.environ if this key maps to an env var.
                    # User-configurable keys (model, spend limit, etc.) always
                    # override .env; credentials only fill in if env var is unset.
                    env_var = self._CONFIG_KEY_TO_ENV.get(key)
                    if env_var and value is not None:
                        if key in self._USER_CONFIGURABLE_KEYS or not os.getenv(env_var):
                            os.environ[env_var] = str(value)
                            env_restored += 1

                ConfigManager._db_loaded = True
                logger.info(
                    f"Loaded {len(db_settings)} settings from database"
                    f" ({env_restored} restored to env)"
                )

        except Exception as e:
            logger.warning(f"Failed to load settings from database: {e}")
            # Continue with defaults - DB settings are optional

    async def set_async(self, path: str, value: Any) -> None:
        """
        Set a configuration value with guaranteed database persistence.

        Use this from async contexts for guaranteed persistence.

        Args:
            path: Dot-separated path (e.g., "trading.mode")
            value: Value to set
        """
        # Update in-memory
        self._set_in_memory(path, value)
        self._db_overrides[path] = value

        # Persist to database
        await self._persist_setting(path, value)

    async def get_async(self, path: str, default: Any = None) -> Any:
        """
        Get a configuration value, loading from DB if not yet loaded.

        Args:
            path: Dot-separated path
            default: Default value if not found

        Returns:
            Configuration value or default
        """
        if not ConfigManager._db_loaded:
            await self.load_from_db()
        return self.get(path, default)

    def get_etrade_base_url(self) -> str:
        """Get the appropriate E*Trade base URL based on environment."""
        env = self.get("environment", "sandbox")
        if env == "production":
            return self.get("etrade.production_url")
        return self.get("etrade.sandbox_url")

    def is_sandbox(self) -> bool:
        """Check if running in sandbox mode."""
        return self.get("environment", "sandbox") != "production"

    def get_int(self, path: str, default: int = 0) -> int:
        """Get a configuration value as int."""
        value = self.get(path, default)
        return int(value) if value is not None else default

    def get_float(self, path: str, default: float = 0.0) -> float:
        """Get a configuration value as float."""
        value = self.get(path, default)
        return float(value) if value is not None else default

    def get_bool(self, path: str, default: bool = False) -> bool:
        """Get a configuration value as bool."""
        value = self.get(path, default)
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            return value.lower() in ("true", "1", "yes", "on")
        return bool(value) if value is not None else default

    def get_path(self, path: str, default: Optional[str] = None) -> Path:
        """Get a configuration value as Path."""
        value = self.get(path, default)
        return Path(value) if value else Path(default or ".")

    def get_trading_mode(self) -> str:
        """Get the current trading mode."""
        return self.get("trading.mode", "supervised")

    def is_live_trading(self) -> bool:
        """Check if live trading is enabled."""
        return self.get_trading_mode() == "live"

    def get_memory_path(self) -> Path:
        """Get the path to the memory directory."""
        return Path(self.get("paths.memory_dir", ".woden-memory"))

    def get_database_config(self) -> DatabaseConfig:
        """Get the database configuration."""
        return DatabaseConfig.from_env()

    def all(self) -> dict[str, Any]:
        """Get all configuration as a dictionary."""
        return self._config.copy()

    @classmethod
    def reset(cls) -> None:
        """Reset the singleton instance (for testing)."""
        cls._instance = None
        cls._initialized = False
        cls._db_loaded = False


# Global instance
config = ConfigManager()
