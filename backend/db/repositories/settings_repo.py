"""
Woden Trading Assistant - Settings Repository

Repository for system settings database operations with encryption support.
"""

import json
from typing import Any, Optional

from sqlalchemy import select, delete
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.models.settings import SystemSettingModel
from backend.db.repositories.base import BaseRepository
from backend.utils.encryption import encrypt_if_sensitive, decrypt_if_sensitive


# Keys that should always be encrypted
SENSITIVE_KEYS = {
    "etrade.consumer_key",
    "etrade.consumer_secret",
    "claude.api_key",
    "anthropic_api_key",
    "discord.bot_token",
    "telegram.bot_token",
    "secret_key",
}

# Keys that match these prefixes are sensitive
SENSITIVE_PREFIXES = (
    "api_key",
    "secret",
    "token",
    "password",
    "credential",
)


def is_key_sensitive(key: str) -> bool:
    """
    Determine if a configuration key should be encrypted.

    Args:
        key: The configuration key in dot notation.

    Returns:
        bool: True if the key should be encrypted.
    """
    key_lower = key.lower()

    # Check exact matches
    if key_lower in SENSITIVE_KEYS:
        return True

    # Check if key ends with sensitive suffix
    key_parts = key_lower.split(".")
    last_part = key_parts[-1] if key_parts else key_lower

    for prefix in SENSITIVE_PREFIXES:
        if prefix in last_part:
            return True

    return False


def get_category_from_key(key: str) -> str:
    """
    Extract the category from a dot-notation key.

    Args:
        key: The configuration key (e.g., "trading.mode").

    Returns:
        str: The category (first segment, e.g., "trading").
    """
    parts = key.split(".")
    return parts[0] if parts else "general"


class SettingsRepository(BaseRepository[SystemSettingModel]):
    """
    Repository for system settings with encryption support.

    Provides CRUD operations for configuration settings,
    automatically encrypting/decrypting sensitive values.
    """

    def __init__(self, session: AsyncSession) -> None:
        """Initialize the settings repository."""
        super().__init__(session, SystemSettingModel)

    async def get(self, key: str) -> Optional[Any]:
        """
        Get a setting value by key.

        Args:
            key: The setting key in dot notation.

        Returns:
            The setting value (decrypted if sensitive), or None if not found.
        """
        result = await self.session.execute(
            select(SystemSettingModel).where(SystemSettingModel.key == key)
        )
        setting = result.scalar_one_or_none()

        if setting is None:
            return None

        # Decrypt if sensitive
        value = decrypt_if_sensitive(setting.value, setting.is_sensitive)

        # Try to parse as JSON for complex types
        try:
            return json.loads(value)
        except (json.JSONDecodeError, TypeError):
            return value

    async def set(
        self,
        key: str,
        value: Any,
        description: Optional[str] = None,
        is_sensitive: Optional[bool] = None,
    ) -> SystemSettingModel:
        """
        Set a setting value, creating or updating as needed.

        Args:
            key: The setting key in dot notation.
            value: The value to store (will be JSON-encoded if not string).
            description: Optional description for the setting.
            is_sensitive: Override sensitivity detection. If None, auto-detect.

        Returns:
            The created or updated setting model.
        """
        # Determine sensitivity
        if is_sensitive is None:
            is_sensitive = is_key_sensitive(key)

        # Serialize value
        if isinstance(value, str):
            value_str = value
        else:
            value_str = json.dumps(value)

        # Encrypt if sensitive
        stored_value = encrypt_if_sensitive(value_str, is_sensitive)

        # Check if setting exists
        result = await self.session.execute(
            select(SystemSettingModel).where(SystemSettingModel.key == key)
        )
        existing = result.scalar_one_or_none()

        if existing:
            # Update existing setting
            existing.value = stored_value
            existing.is_sensitive = is_sensitive
            if description is not None:
                existing.description = description
            await self.session.flush()
            await self.session.refresh(existing)
            return existing
        else:
            # Create new setting
            setting = SystemSettingModel(
                key=key,
                value=stored_value,
                category=get_category_from_key(key),
                is_sensitive=is_sensitive,
                description=description,
            )
            self.session.add(setting)
            await self.session.flush()
            await self.session.refresh(setting)
            return setting

    async def get_by_category(self, category: str) -> dict[str, Any]:
        """
        Get all settings in a category.

        Args:
            category: The category name (e.g., "trading", "etrade").

        Returns:
            dict: Dictionary of key -> value for all settings in the category.
        """
        result = await self.session.execute(
            select(SystemSettingModel).where(SystemSettingModel.category == category)
        )
        settings = result.scalars().all()

        output = {}
        for setting in settings:
            value = decrypt_if_sensitive(setting.value, setting.is_sensitive)
            try:
                output[setting.key] = json.loads(value)
            except (json.JSONDecodeError, TypeError):
                output[setting.key] = value

        return output

    async def get_all_settings(self) -> dict[str, Any]:
        """
        Get all settings as a flat dictionary.

        Returns:
            dict: Dictionary of key -> value for all settings.
        """
        result = await self.session.execute(select(SystemSettingModel))
        settings = result.scalars().all()

        output = {}
        for setting in settings:
            value = decrypt_if_sensitive(setting.value, setting.is_sensitive)
            try:
                output[setting.key] = json.loads(value)
            except (json.JSONDecodeError, TypeError):
                output[setting.key] = value

        return output

    async def delete(self, key: str) -> bool:
        """
        Delete a setting by key.

        Args:
            key: The setting key to delete.

        Returns:
            bool: True if the setting was deleted, False if not found.
        """
        result = await self.session.execute(
            delete(SystemSettingModel).where(SystemSettingModel.key == key)
        )
        return result.rowcount > 0

    async def delete_by_category(self, category: str) -> int:
        """
        Delete all settings in a category.

        Args:
            category: The category to delete.

        Returns:
            int: Number of settings deleted.
        """
        result = await self.session.execute(
            delete(SystemSettingModel).where(SystemSettingModel.category == category)
        )
        return result.rowcount

    async def exists(self, key: str) -> bool:
        """
        Check if a setting exists.

        Args:
            key: The setting key to check.

        Returns:
            bool: True if the setting exists.
        """
        result = await self.session.execute(
            select(SystemSettingModel.key).where(SystemSettingModel.key == key)
        )
        return result.scalar_one_or_none() is not None

    async def get_categories(self) -> list[str]:
        """
        Get all unique categories.

        Returns:
            list[str]: List of category names.
        """
        from sqlalchemy import distinct

        result = await self.session.execute(
            select(distinct(SystemSettingModel.category))
        )
        return [row[0] for row in result.all()]

    async def bulk_set(
        self, settings: dict[str, Any], category: Optional[str] = None
    ) -> int:
        """
        Set multiple settings at once.

        Args:
            settings: Dictionary of key -> value pairs.
            category: Optional category override for all settings.

        Returns:
            int: Number of settings created or updated.
        """
        count = 0
        for key, value in settings.items():
            await self.set(key, value)
            count += 1
        return count
