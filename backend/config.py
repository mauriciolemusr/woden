"""
Woden Trading Assistant - Configuration Manager

Singleton configuration manager with dot notation access and environment variable support.
"""

import os
import json
import yaml
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional
from functools import reduce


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
    - Default values
    """

    _instance: Optional["ConfigManager"] = None
    _initialized: bool = False

    def __new__(cls) -> "ConfigManager":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __init__(self) -> None:
        if ConfigManager._initialized:
            return

        self._config: dict[str, Any] = {}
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
                "model": "claude-sonnet-4-20250514",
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
            print(f"Warning: Could not load config from {path}: {e}")

    def _load_environment_overrides(self) -> None:
        """Load configuration from environment variables."""
        env_mappings = {
            "ETRADE_CONSUMER_KEY": "etrade.consumer_key",
            "ETRADE_CONSUMER_SECRET": "etrade.consumer_secret",
            "ETRADE_SANDBOX": "environment",
            "WODEN_ENV": "environment",
            "LOG_LEVEL": "logging.level",
        }

        for env_var, config_path in env_mappings.items():
            value = os.getenv(env_var)
            if value is not None:
                self.set(config_path, value)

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

        Args:
            path: Dot-separated path (e.g., "etrade.sandbox_url")
            default: Default value if path not found

        Returns:
            Configuration value or default
        """
        try:
            return reduce(lambda d, key: d[key], path.split("."), self._config)
        except (KeyError, TypeError):
            return default

    def set(self, path: str, value: Any) -> None:
        """
        Set a configuration value using dot notation.

        Args:
            path: Dot-separated path (e.g., "etrade.consumer_key")
            value: Value to set
        """
        keys = path.split(".")
        d = self._config
        for key in keys[:-1]:
            if key not in d:
                d[key] = {}
            d = d[key]
        d[keys[-1]] = value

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


# Global instance
config = ConfigManager()
