"""
Woden Trading Assistant - Encryption Utilities

Provides Fernet-based encryption for sensitive configuration values.
Uses SECRET_KEY from environment for key derivation.
"""

import base64
import hashlib
import os
from typing import Optional

from cryptography.fernet import Fernet, InvalidToken


class EncryptionError(Exception):
    """Raised when encryption or decryption fails."""

    pass


def _get_fernet_key() -> bytes:
    """
    Derive a Fernet-compatible key from SECRET_KEY environment variable.

    Fernet requires a 32-byte base64-encoded key. We derive this from
    the SECRET_KEY using SHA-256 hashing.

    Returns:
        bytes: A 32-byte base64-encoded Fernet key.

    Raises:
        EncryptionError: If SECRET_KEY is not set.
    """
    secret_key = os.getenv("SECRET_KEY")
    if not secret_key:
        raise EncryptionError(
            "SECRET_KEY environment variable not set. "
            "Generate one with: openssl rand -hex 32"
        )

    # Hash the secret key to get exactly 32 bytes
    key_bytes = hashlib.sha256(secret_key.encode()).digest()
    # Fernet expects url-safe base64 encoded 32-byte key
    return base64.urlsafe_b64encode(key_bytes)


def get_fernet() -> Fernet:
    """
    Get a Fernet instance configured with the derived key.

    Returns:
        Fernet: Configured Fernet instance for encryption/decryption.
    """
    return Fernet(_get_fernet_key())


def encrypt(plaintext: str) -> str:
    """
    Encrypt a plaintext string.

    Args:
        plaintext: The string to encrypt.

    Returns:
        str: Base64-encoded encrypted ciphertext.

    Raises:
        EncryptionError: If encryption fails.
    """
    try:
        fernet = get_fernet()
        encrypted = fernet.encrypt(plaintext.encode())
        return encrypted.decode()
    except Exception as e:
        raise EncryptionError(f"Encryption failed: {e}") from e


def decrypt(ciphertext: str) -> str:
    """
    Decrypt an encrypted string.

    Args:
        ciphertext: The base64-encoded encrypted string.

    Returns:
        str: The decrypted plaintext.

    Raises:
        EncryptionError: If decryption fails (invalid key or corrupted data).
    """
    try:
        fernet = get_fernet()
        decrypted = fernet.decrypt(ciphertext.encode())
        return decrypted.decode()
    except InvalidToken:
        raise EncryptionError(
            "Decryption failed: invalid token. "
            "The SECRET_KEY may have changed or the data is corrupted."
        )
    except Exception as e:
        raise EncryptionError(f"Decryption failed: {e}") from e


def encrypt_if_sensitive(value: str, is_sensitive: bool) -> str:
    """
    Conditionally encrypt a value based on sensitivity flag.

    Args:
        value: The value to potentially encrypt.
        is_sensitive: If True, encrypt the value.

    Returns:
        str: Encrypted value if sensitive, otherwise original value.
    """
    if is_sensitive:
        return encrypt(value)
    return value


def decrypt_if_sensitive(value: str, is_sensitive: bool) -> str:
    """
    Conditionally decrypt a value based on sensitivity flag.

    Args:
        value: The value to potentially decrypt.
        is_sensitive: If True, decrypt the value.

    Returns:
        str: Decrypted value if sensitive, otherwise original value.
    """
    if is_sensitive:
        return decrypt(value)
    return value


def is_encryption_configured() -> bool:
    """
    Check if encryption is properly configured.

    Returns:
        bool: True if SECRET_KEY is set and encryption works.
    """
    try:
        _get_fernet_key()
        return True
    except EncryptionError:
        return False


def rotate_key(old_secret_key: str, new_secret_key: str, ciphertext: str) -> str:
    """
    Re-encrypt data with a new secret key.

    Useful when rotating the SECRET_KEY environment variable.

    Args:
        old_secret_key: The previous SECRET_KEY value.
        new_secret_key: The new SECRET_KEY value.
        ciphertext: The encrypted data to re-encrypt.

    Returns:
        str: Data encrypted with the new key.
    """
    # Decrypt with old key
    old_key_bytes = hashlib.sha256(old_secret_key.encode()).digest()
    old_fernet_key = base64.urlsafe_b64encode(old_key_bytes)
    old_fernet = Fernet(old_fernet_key)
    plaintext = old_fernet.decrypt(ciphertext.encode()).decode()

    # Encrypt with new key
    new_key_bytes = hashlib.sha256(new_secret_key.encode()).digest()
    new_fernet_key = base64.urlsafe_b64encode(new_key_bytes)
    new_fernet = Fernet(new_fernet_key)
    return new_fernet.encrypt(plaintext.encode()).decode()
