"""
Woden Trading Assistant - E*Trade OAuth 1.0a Manager

Implements the OAuth 1.0a authentication flow for E*Trade API.
E*Trade uses OAuth 1.0a (not 2.0), so we use authlib for proper implementation.
"""

import time
import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional
from urllib.parse import urlencode, parse_qs

import httpx
from authlib.oauth1.rfc5849 import ClientAuth

from backend.config import config

logger = logging.getLogger(__name__)


@dataclass
class OAuthTokens:
    """OAuth 1.0a tokens."""
    oauth_token: str
    oauth_token_secret: str
    expires_at: Optional[datetime] = None

    def is_expired(self, margin_minutes: int = 15) -> bool:
        """Check if token is expired or about to expire."""
        if self.expires_at is None:
            return False
        margin = timedelta(minutes=margin_minutes)
        return datetime.now() >= (self.expires_at - margin)

    def to_dict(self) -> dict:
        """Convert to dictionary for storage."""
        return {
            "oauth_token": self.oauth_token,
            "oauth_token_secret": self.oauth_token_secret,
            "expires_at": self.expires_at.isoformat() if self.expires_at else None,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "OAuthTokens":
        """Create from dictionary."""
        expires_at = None
        if data.get("expires_at"):
            expires_at = datetime.fromisoformat(data["expires_at"])
        return cls(
            oauth_token=data["oauth_token"],
            oauth_token_secret=data["oauth_token_secret"],
            expires_at=expires_at,
        )


class ETradeOAuthError(Exception):
    """OAuth-related errors."""
    pass


class ETradeOAuthManager:
    """
    Manages OAuth 1.0a authentication flow with E*Trade.

    OAuth 1.0a Flow:
    1. Get request token (unauthorized)
    2. Redirect user to authorize URL
    3. User authorizes and gets verifier code
    4. Exchange verifier for access token
    5. Use access token for API calls
    6. Refresh token before expiry (2 hour lifetime)
    """

    def __init__(
        self,
        consumer_key: Optional[str] = None,
        consumer_secret: Optional[str] = None,
    ):
        """
        Initialize OAuth manager.

        Args:
            consumer_key: E*Trade API consumer key (or from config/env)
            consumer_secret: E*Trade API consumer secret (or from config/env)
        """
        self.consumer_key = consumer_key or config.get("etrade.consumer_key")
        self.consumer_secret = consumer_secret or config.get("etrade.consumer_secret")

        if not self.consumer_key or not self.consumer_secret:
            raise ETradeOAuthError(
                "E*Trade consumer key and secret must be configured. "
                "Set ETRADE_CONSUMER_KEY and ETRADE_CONSUMER_SECRET environment variables."
            )

        self.base_url = config.get_etrade_base_url()
        self.request_token_url = f"{self.base_url}{config.get('etrade.oauth_request_token_url')}"
        self.authorize_url = config.get("etrade.oauth_authorize_url")
        self.access_token_url = f"{self.base_url}{config.get('etrade.oauth_access_token_url')}"
        self.renew_token_url = f"{self.base_url}{config.get('etrade.oauth_renew_token_url')}"
        self.revoke_token_url = f"{self.base_url}{config.get('etrade.oauth_revoke_token_url')}"

        self._request_token: Optional[OAuthTokens] = None
        self._access_token: Optional[OAuthTokens] = None

        # Token expiry (E*Trade access tokens expire in 2 hours)
        self._token_expiry_hours = config.get("etrade.token_expiry_hours", 2)
        self._token_refresh_margin = config.get("etrade.token_refresh_margin_minutes", 15)

    def _create_oauth_client(
        self,
        token: Optional[str] = None,
        token_secret: Optional[str] = None,
    ) -> ClientAuth:
        """Create a ClientAuth for signing requests."""
        return ClientAuth(
            client_id=self.consumer_key,
            client_secret=self.consumer_secret,
            token=token,
            token_secret=token_secret,
            signature_method="HMAC-SHA1",
        )

    def _calc_expiry(self) -> datetime:
        """Calculate token expiry, capped at midnight ET (E*Trade hard cutoff)."""
        from zoneinfo import ZoneInfo

        now = datetime.now()
        natural_expiry = now + timedelta(hours=self._token_expiry_hours)

        # E*Trade kills all tokens at midnight ET
        et = ZoneInfo("America/New_York")
        now_et = datetime.now(et)
        midnight_et = now_et.replace(
            hour=0, minute=0, second=0, microsecond=0
        ) + timedelta(days=1)
        midnight_local = midnight_et.astimezone().replace(tzinfo=None)

        return min(natural_expiry, midnight_local)

    async def get_request_token(self, callback_url: str = "oob") -> tuple[str, str]:
        """
        Step 1: Get a request token (unauthorized token).

        Args:
            callback_url: Callback URL for OAuth flow, or "oob" for out-of-band

        Returns:
            Tuple of (oauth_token, authorize_url)
        """
        client = self._create_oauth_client()
        # oauth_callback is an OAuth protocol param — it goes in the
        # Authorization header, not the query string.
        client.redirect_uri = callback_url

        async with httpx.AsyncClient() as http_client:
            url = self.request_token_url
            # Only non-OAuth params go in the query string
            params = {"format": "json"}

            full_url = f"{url}?{urlencode(params)}"

            # sign() puts oauth_callback into the Authorization header
            _, signed_headers, _ = client.sign("GET", full_url, {}, None)

            try:
                response = await http_client.get(
                    url,
                    params=params,
                    headers=signed_headers,
                    timeout=30.0,
                )
                response.raise_for_status()
            except httpx.HTTPStatusError as e:
                logger.error(f"Failed to get request token: {e.response.text}")
                raise ETradeOAuthError(f"Failed to get request token: {e}")
            except httpx.RequestError as e:
                logger.error(f"Request error getting request token: {e}")
                raise ETradeOAuthError(f"Network error: {e}")

        # Parse response
        token_data = parse_qs(response.text)
        oauth_token = token_data.get("oauth_token", [None])[0]
        oauth_token_secret = token_data.get("oauth_token_secret", [None])[0]

        if not oauth_token or not oauth_token_secret:
            raise ETradeOAuthError(f"Invalid request token response: {response.text}")

        self._request_token = OAuthTokens(
            oauth_token=oauth_token,
            oauth_token_secret=oauth_token_secret,
        )

        # Build authorization URL
        auth_params = urlencode({
            "key": self.consumer_key,
            "token": oauth_token,
        })
        authorize_url = f"{self.authorize_url}?{auth_params}"

        logger.info("Request token obtained, authorization URL generated")
        return oauth_token, authorize_url

    async def get_access_token(self, verifier: str) -> OAuthTokens:
        """
        Step 3: Exchange the verifier code for an access token.

        Args:
            verifier: The verification code provided by user after authorization

        Returns:
            OAuthTokens with access token and secret
        """
        if not self._request_token:
            raise ETradeOAuthError("No request token. Call get_request_token first.")

        client = self._create_oauth_client(
            token=self._request_token.oauth_token,
            token_secret=self._request_token.oauth_token_secret,
        )
        # oauth_verifier is an OAuth protocol param — goes in the header
        client.verifier = verifier

        async with httpx.AsyncClient() as http_client:
            # sign() includes oauth_verifier in the Authorization header
            _, signed_headers, _ = client.sign("GET", self.access_token_url, {}, None)

            try:
                response = await http_client.get(
                    self.access_token_url,
                    headers=signed_headers,
                    timeout=30.0,
                )
                response.raise_for_status()
            except httpx.HTTPStatusError as e:
                logger.error(f"Failed to get access token: {e.response.text}")
                raise ETradeOAuthError(f"Failed to get access token: {e}")
            except httpx.RequestError as e:
                logger.error(f"Request error getting access token: {e}")
                raise ETradeOAuthError(f"Network error: {e}")

        # Parse response
        token_data = parse_qs(response.text)
        oauth_token = token_data.get("oauth_token", [None])[0]
        oauth_token_secret = token_data.get("oauth_token_secret", [None])[0]

        if not oauth_token or not oauth_token_secret:
            raise ETradeOAuthError(f"Invalid access token response: {response.text}")

        # Calculate expiration, capped at midnight ET
        expires_at = self._calc_expiry()

        self._access_token = OAuthTokens(
            oauth_token=oauth_token,
            oauth_token_secret=oauth_token_secret,
            expires_at=expires_at,
        )

        # Clear request token
        self._request_token = None

        logger.info(f"Access token obtained, expires at {expires_at}")
        return self._access_token

    async def renew_access_token(self) -> OAuthTokens:
        """
        Renew the access token before it expires.

        E*Trade access tokens expire after 2 hours of inactivity.
        This method renews the token, extending its lifetime.

        Returns:
            Renewed OAuthTokens
        """
        if not self._access_token:
            raise ETradeOAuthError("No access token to renew.")

        client = self._create_oauth_client(
            token=self._access_token.oauth_token,
            token_secret=self._access_token.oauth_token_secret,
        )

        async with httpx.AsyncClient() as http_client:
            # Generate authorization header - sign returns (uri, headers, body)
            _, signed_headers, _ = client.sign("GET", self.renew_token_url, {}, None)

            try:
                response = await http_client.get(
                    self.renew_token_url,
                    headers=signed_headers,
                    timeout=30.0,
                )
                response.raise_for_status()
            except httpx.HTTPStatusError as e:
                logger.error(f"Failed to renew access token: {e.response.text}")
                raise ETradeOAuthError(f"Failed to renew access token: {e}")
            except httpx.RequestError as e:
                logger.error(f"Request error renewing access token: {e}")
                raise ETradeOAuthError(f"Network error: {e}")

        # Update expiration time, capped at midnight ET
        self._access_token.expires_at = self._calc_expiry()

        logger.info(f"Access token renewed, expires at {self._access_token.expires_at}")
        return self._access_token

    async def revoke_access_token(self) -> bool:
        """
        Revoke the current access token.

        Returns:
            True if successfully revoked
        """
        if not self._access_token:
            logger.warning("No access token to revoke")
            return True

        client = self._create_oauth_client(
            token=self._access_token.oauth_token,
            token_secret=self._access_token.oauth_token_secret,
        )

        async with httpx.AsyncClient() as http_client:
            # Generate authorization header - sign returns (uri, headers, body)
            _, signed_headers, _ = client.sign("GET", self.revoke_token_url, {}, None)

            try:
                response = await http_client.get(
                    self.revoke_token_url,
                    headers=signed_headers,
                    timeout=30.0,
                )
                response.raise_for_status()
            except httpx.HTTPStatusError as e:
                logger.error(f"Failed to revoke access token: {e.response.text}")
                raise ETradeOAuthError(f"Failed to revoke access token: {e}")
            except httpx.RequestError as e:
                logger.error(f"Request error revoking access token: {e}")
                raise ETradeOAuthError(f"Network error: {e}")

        self._access_token = None
        logger.info("Access token revoked")
        return True

    async def ensure_valid_token(self) -> OAuthTokens:
        """
        Ensure we have a valid (non-expired) access token.

        Automatically renews the token if it's about to expire.

        Returns:
            Valid OAuthTokens

        Raises:
            ETradeOAuthError: If no token exists or renewal fails
        """
        if not self._access_token:
            raise ETradeOAuthError("No access token. Complete OAuth flow first.")

        if self._access_token.is_expired(margin_minutes=self._token_refresh_margin):
            logger.info("Access token expiring soon, renewing...")
            await self.renew_access_token()

        return self._access_token

    def set_tokens(self, tokens: OAuthTokens) -> None:
        """
        Set access tokens (e.g., from storage).

        Args:
            tokens: OAuthTokens to use
        """
        self._access_token = tokens

    def get_tokens(self) -> Optional[OAuthTokens]:
        """Get current access tokens."""
        return self._access_token

    def has_valid_tokens(self) -> bool:
        """Check if we have valid (non-expired) tokens."""
        if not self._access_token:
            return False
        return not self._access_token.is_expired(margin_minutes=self._token_refresh_margin)

    def sign_request(
        self,
        method: str,
        url: str,
        data: Optional[dict] = None,
    ) -> dict:
        """
        Sign an HTTP request with OAuth 1.0a credentials.

        Args:
            method: HTTP method
            url: Request URL
            data: Optional request data

        Returns:
            Dictionary with signed headers including Authorization header
        """
        if not self._access_token:
            raise ETradeOAuthError("No access token. Complete OAuth flow first.")

        client = self._create_oauth_client(
            token=self._access_token.oauth_token,
            token_secret=self._access_token.oauth_token_secret,
        )

        # Build URL with params if data provided
        if data:
            full_url = f"{url}?{urlencode(data)}"
        else:
            full_url = url

        # sign returns (uri, headers, body)
        _, signed_headers, _ = client.sign(method, full_url, {}, None)

        return signed_headers
