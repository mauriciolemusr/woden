"""
Woden Trading Assistant - Secure Token Store

Implements encrypted storage for OAuth tokens using:
- cryptography library for AES-256-GCM encryption
- keyring for secure secret storage (system keychain)
"""

import os
import json
import base64
import logging
import secrets
from pathlib import Path
from datetime import datetime
from typing import Optional

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
from cryptography.hazmat.backends import default_backend

from backend.config import config
from backend.broker.oauth import OAuthTokens

logger = logging.getLogger(__name__)

# Token file location
DEFAULT_TOKEN_DIR = Path("data/tokens")
TOKEN_FILE_NAME = "etrade_tokens.enc"

# Encryption parameters
SCRYPT_N = 2**14  # CPU/memory cost
SCRYPT_R = 8      # Block size
SCRYPT_P = 1      # Parallelization
SALT_SIZE = 16    # Salt size in bytes
NONCE_SIZE = 12   # Nonce size for AES-GCM
KEY_SIZE = 32     # AES-256 key size


class TokenStoreError(Exception):
    """Token storage errors."""
    pass


class SecureTokenStore:
    """
    Secure storage for OAuth tokens.

    Uses AES-256-GCM encryption with key derived from a master secret.
    The master secret is stored in the system keychain via keyring.
    Tokens are stored encrypted on disk.
    """

    def __init__(
        self,
        token_dir: Optional[Path] = None,
        use_keyring: bool = True,
    ):
        """
        Initialize the token store.

        Args:
            token_dir: Directory to store encrypted tokens
            use_keyring: Whether to use system keyring for master secret
        """
        self.token_dir = token_dir or DEFAULT_TOKEN_DIR
        self.token_file = self.token_dir / TOKEN_FILE_NAME
        self.use_keyring = use_keyring
        self.keyring_service = config.get("security.keyring_service_name", "woden-trading")
        self.keyring_key = "etrade_master_secret"

        # Ensure token directory exists
        self.token_dir.mkdir(parents=True, exist_ok=True)

    def _get_master_secret(self) -> bytes:
        """
        Get the master secret for encryption.

        If using keyring, retrieves from system keychain.
        Otherwise, uses environment variable or generates one.

        Returns:
            Master secret bytes
        """
        if self.use_keyring:
            try:
                import keyring
                secret = keyring.get_password(self.keyring_service, self.keyring_key)
                if secret:
                    return base64.b64decode(secret)

                # Generate new master secret
                secret_bytes = secrets.token_bytes(32)
                secret_b64 = base64.b64encode(secret_bytes).decode("utf-8")
                keyring.set_password(self.keyring_service, self.keyring_key, secret_b64)
                logger.info("Generated and stored new master secret in keyring")
                return secret_bytes
            except Exception as e:
                logger.warning(f"Keyring unavailable ({e}), falling back to environment variable")

        # Fall back to environment variable
        secret_env = os.getenv("WODEN_TOKEN_SECRET")
        if secret_env:
            return base64.b64decode(secret_env)

        # Last resort: generate and warn
        logger.warning(
            "No master secret configured. Generate one with: "
            "python -c \"import secrets, base64; print(base64.b64encode(secrets.token_bytes(32)).decode())\" "
            "and set WODEN_TOKEN_SECRET environment variable."
        )
        # For development only - not secure for production
        return self._derive_fallback_secret()

    def _derive_fallback_secret(self) -> bytes:
        """
        Derive a fallback secret for development.

        WARNING: This is not secure for production use.
        """
        # Use a deterministic derivation for development convenience
        # In production, this should never be used
        fallback_phrase = f"woden-dev-{os.getenv('USER', 'unknown')}"
        salt = b"woden-fallback-salt-v1"

        kdf = Scrypt(
            salt=salt,
            length=KEY_SIZE,
            n=SCRYPT_N,
            r=SCRYPT_R,
            p=SCRYPT_P,
            backend=default_backend(),
        )
        return kdf.derive(fallback_phrase.encode())

    def _derive_key(self, master_secret: bytes, salt: bytes) -> bytes:
        """
        Derive an encryption key from the master secret.

        Args:
            master_secret: Master secret bytes
            salt: Random salt

        Returns:
            Derived key bytes
        """
        kdf = Scrypt(
            salt=salt,
            length=KEY_SIZE,
            n=SCRYPT_N,
            r=SCRYPT_R,
            p=SCRYPT_P,
            backend=default_backend(),
        )
        return kdf.derive(master_secret)

    def _encrypt(self, data: bytes) -> bytes:
        """
        Encrypt data using AES-256-GCM.

        Format: salt (16 bytes) || nonce (12 bytes) || ciphertext

        Args:
            data: Plaintext data

        Returns:
            Encrypted data with salt and nonce prepended
        """
        master_secret = self._get_master_secret()
        salt = secrets.token_bytes(SALT_SIZE)
        nonce = secrets.token_bytes(NONCE_SIZE)

        key = self._derive_key(master_secret, salt)
        aesgcm = AESGCM(key)
        ciphertext = aesgcm.encrypt(nonce, data, None)

        return salt + nonce + ciphertext

    def _decrypt(self, encrypted_data: bytes) -> bytes:
        """
        Decrypt data using AES-256-GCM.

        Args:
            encrypted_data: Encrypted data with salt and nonce

        Returns:
            Decrypted plaintext
        """
        if len(encrypted_data) < SALT_SIZE + NONCE_SIZE:
            raise TokenStoreError("Invalid encrypted data: too short")

        salt = encrypted_data[:SALT_SIZE]
        nonce = encrypted_data[SALT_SIZE:SALT_SIZE + NONCE_SIZE]
        ciphertext = encrypted_data[SALT_SIZE + NONCE_SIZE:]

        master_secret = self._get_master_secret()
        key = self._derive_key(master_secret, salt)

        aesgcm = AESGCM(key)
        try:
            plaintext = aesgcm.decrypt(nonce, ciphertext, None)
            return plaintext
        except Exception as e:
            raise TokenStoreError(f"Failed to decrypt tokens: {e}")

    async def save_tokens(self, tokens: OAuthTokens) -> None:
        """
        Save OAuth tokens to encrypted storage.

        Args:
            tokens: OAuthTokens to save
        """
        token_data = {
            "oauth_token": tokens.oauth_token,
            "oauth_token_secret": tokens.oauth_token_secret,
            "expires_at": tokens.expires_at.isoformat() if tokens.expires_at else None,
            "saved_at": datetime.now().isoformat(),
        }

        plaintext = json.dumps(token_data).encode("utf-8")
        encrypted = self._encrypt(plaintext)

        try:
            with open(self.token_file, "wb") as f:
                f.write(encrypted)
            # Set restrictive permissions
            os.chmod(self.token_file, 0o600)
            logger.info(f"Saved encrypted tokens to {self.token_file}")
        except OSError as e:
            raise TokenStoreError(f"Failed to save tokens: {e}")

    async def load_tokens(self) -> Optional[OAuthTokens]:
        """
        Load OAuth tokens from encrypted storage.

        Returns:
            OAuthTokens if found and valid, None otherwise
        """
        if not self.token_file.exists():
            logger.info("No stored tokens found")
            return None

        try:
            with open(self.token_file, "rb") as f:
                encrypted = f.read()

            plaintext = self._decrypt(encrypted)
            token_data = json.loads(plaintext.decode("utf-8"))

            tokens = OAuthTokens(
                oauth_token=token_data["oauth_token"],
                oauth_token_secret=token_data["oauth_token_secret"],
                expires_at=(
                    datetime.fromisoformat(token_data["expires_at"])
                    if token_data.get("expires_at")
                    else None
                ),
            )

            logger.info(f"Loaded tokens from storage (expires: {tokens.expires_at})")
            return tokens

        except (OSError, json.JSONDecodeError) as e:
            logger.error(f"Failed to load tokens: {e}")
            return None
        except TokenStoreError as e:
            logger.error(f"Token decryption failed: {e}")
            return None

    async def delete_tokens(self) -> bool:
        """
        Delete stored tokens.

        Returns:
            True if tokens were deleted, False if none existed
        """
        if not self.token_file.exists():
            return False

        try:
            # Secure deletion: overwrite before removing
            file_size = self.token_file.stat().st_size
            with open(self.token_file, "wb") as f:
                f.write(secrets.token_bytes(file_size))
            self.token_file.unlink()
            logger.info("Deleted stored tokens")
            return True
        except OSError as e:
            logger.error(f"Failed to delete tokens: {e}")
            raise TokenStoreError(f"Failed to delete tokens: {e}")

    async def has_tokens(self) -> bool:
        """Check if tokens exist in storage."""
        return self.token_file.exists()

    async def get_token_info(self) -> Optional[dict]:
        """
        Get non-sensitive info about stored tokens.

        Returns:
            Dictionary with token metadata (not the actual tokens)
        """
        tokens = await self.load_tokens()
        if not tokens:
            return None

        return {
            "exists": True,
            "expires_at": tokens.expires_at.isoformat() if tokens.expires_at else None,
            "is_expired": tokens.is_expired() if tokens.expires_at else False,
            "token_prefix": tokens.oauth_token[:8] + "..." if tokens.oauth_token else None,
        }


class InMemoryTokenStore:
    """
    In-memory token store for testing.

    Does not persist tokens - they are lost when the process exits.
    """

    def __init__(self):
        self._tokens: Optional[OAuthTokens] = None

    async def save_tokens(self, tokens: OAuthTokens) -> None:
        """Save tokens to memory."""
        self._tokens = tokens

    async def load_tokens(self) -> Optional[OAuthTokens]:
        """Load tokens from memory."""
        return self._tokens

    async def delete_tokens(self) -> bool:
        """Delete tokens from memory."""
        if self._tokens:
            self._tokens = None
            return True
        return False

    async def has_tokens(self) -> bool:
        """Check if tokens exist."""
        return self._tokens is not None

    async def get_token_info(self) -> Optional[dict]:
        """Get token metadata."""
        if not self._tokens:
            return None
        return {
            "exists": True,
            "expires_at": (
                self._tokens.expires_at.isoformat() if self._tokens.expires_at else None
            ),
            "is_expired": (
                self._tokens.is_expired() if self._tokens.expires_at else False
            ),
            "token_prefix": (
                self._tokens.oauth_token[:8] + "..."
                if self._tokens.oauth_token
                else None
            ),
        }
