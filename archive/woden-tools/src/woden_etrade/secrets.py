"""Keyring access and secret scrubbing.

Secrets live only in the Windows Credential Manager (via keyring). There is no
file or environment fallback. A keyring failure is a config error (exit 9).
"""

import keyring
from keyring.errors import KeyringError

from . import config
from .errors import ConfigError

_known: set[str] = set()


def register(*values: str | None) -> None:
    """Remember secret values so `scrub` can remove them from any text."""
    for value in values:
        if value and len(value) >= 4:
            _known.add(value)


def scrub(text: str) -> str:
    for value in sorted(_known, key=len, reverse=True):
        text = text.replace(value, "***")
    return text


def reset() -> None:
    _known.clear()


def get_value(name: str) -> str | None:
    try:
        value = keyring.get_password(config.KEYRING_SERVICE, name)
    except KeyringError:
        raise ConfigError("keyring is not available") from None
    except Exception:  # a broken backend must not leak its message
        raise ConfigError("keyring read failed") from None
    return value


def set_value(name: str, value: str) -> None:
    try:
        keyring.set_password(config.KEYRING_SERVICE, name, value)
    except Exception:
        raise ConfigError("keyring write failed") from None


def consumer() -> tuple[str, str]:
    key = get_value(config.KEY_CONSUMER_KEY)
    secret = get_value(config.KEY_CONSUMER_SECRET)
    if not key or not secret:
        raise ConfigError(
            f"consumer key or secret missing in keyring (service {config.KEYRING_SERVICE})"
        )
    register(key, secret)
    return key, secret
