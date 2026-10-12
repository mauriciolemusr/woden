"""Keyring access and secret scrubbing.

Secrets live in the Windows Credential Manager (via keyring) as the primary
store. A scheduled/cron subprocess for this same user does not always have
the interactive window station Credential Manager needs, so `keyring` raises
there every time (exit 9, "keyring is not available") even though the same
command works when run interactively. `dpapi_store` is a same-machine,
same-user, DPAPI-encrypted file fallback used ONLY when keyring itself is
unreachable (not when a value is simply missing) -- see dpapi_store.py.
Added 2026-10-12, per Mauricio: this was failing every hourly cron run.
"""

import keyring
from keyring.errors import KeyringError

from . import config, dpapi_store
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
        # Credential Manager unreachable (no window station, e.g. a cron
        # subprocess) -- try the DPAPI fallback instead of failing outright.
        return dpapi_store.get(name)
    except Exception:  # a broken backend must not leak its message
        raise ConfigError("keyring read failed") from None
    return value


def set_value(name: str, value: str) -> None:
    # Always mirror into the DPAPI fallback first: it is the one write path
    # guaranteed to work headless (no window station needed). Credential
    # Manager stays the primary store when reachable, but its failure alone
    # must not block saving the token/credential from a cron subprocess.
    dpapi_store.set_value(name, value)
    try:
        keyring.set_password(config.KEYRING_SERVICE, name, value)
    except Exception:
        if dpapi_store.get(name) != value:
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
