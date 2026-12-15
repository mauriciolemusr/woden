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
    # DPAPI is checked FIRST, not as a last resort: every set_value call
    # writes it unconditionally (see below), while the keyring write can
    # silently fail from a headless subprocess. If both paths run over time
    # (interactive runs + cron runs), keyring can fall behind; DPAPI cannot,
    # so it is the one guaranteed to hold the latest value once anything has
    # been written since this fallback existed. Fall back to keyring only
    # for a value that predates the fallback (not yet mirrored anywhere).
    cached = dpapi_store.get(name)
    if cached is not None:
        return cached
    try:
        return keyring.get_password(config.KEYRING_SERVICE, name)
    except KeyringError:
        return None
    except Exception:  # a broken backend must not leak its message
        raise ConfigError("keyring read failed") from None


def set_value(name: str, value: str) -> None:
    # Always mirror into the DPAPI fallback first: it is the one write path
    # guaranteed to work headless (no window station needed). Credential
    # Manager stays the primary store when reachable, but its failure alone
    # must not block saving the token/credential from a cron subprocess.
    # A failed DPAPI write is an error even when the keyring write works:
    # get_value reads DPAPI first, so it would return the old value.
    failed = None
    try:
        dpapi_store.set_value(name, value)
    except dpapi_store.SecretStoreError as error:
        failed = error  # still write the keyring, then raise
    try:
        keyring.set_password(config.KEYRING_SERVICE, name, value)
    except Exception:
        if failed is None and dpapi_store.get(name) != value:
            raise ConfigError("keyring write failed") from None
    if failed is not None:
        raise failed


def consumer() -> tuple[str, str]:
    key = get_value(config.KEY_CONSUMER_KEY)
    secret = get_value(config.KEY_CONSUMER_SECRET)
    if not key or not secret:
        raise ConfigError(
            f"consumer key or secret missing in keyring (service {config.KEYRING_SERVICE})"
        )
    register(key, secret)
    return key, secret
