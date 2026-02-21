"""
Woden Trading Assistant - Authentication Router

FastAPI router for E*Trade OAuth authentication endpoints.
"""

import logging
from typing import Optional

from fastapi import APIRouter, HTTPException, Query, Depends
from pydantic import BaseModel

from backend.broker.oauth import ETradeOAuthManager, ETradeOAuthError, OAuthTokens
from backend.broker.token_store import SecureTokenStore, TokenStoreError

logger = logging.getLogger(__name__)

router = APIRouter(tags=["authentication"])


# Request/Response Models

class AuthStartResponse(BaseModel):
    """Response when starting OAuth flow."""
    authorize_url: str
    oauth_token: str
    message: str = "Please visit the authorize URL to authenticate"


class AuthCompleteRequest(BaseModel):
    """Request to complete OAuth flow."""
    verifier: str


class AuthCompleteResponse(BaseModel):
    """Response after completing OAuth flow."""
    success: bool
    message: str
    token_info: Optional[dict] = None
    broker_connected: Optional[bool] = None


class AuthStatusResponse(BaseModel):
    """Current authentication status."""
    authenticated: bool
    token_info: Optional[dict] = None
    message: str


class AuthRevokeResponse(BaseModel):
    """Response after revoking tokens."""
    success: bool
    message: str


# Dependency injection for shared state
class AuthState:
    """Shared authentication state."""

    def __init__(self):
        self.oauth_manager: Optional[ETradeOAuthManager] = None
        self.token_store: SecureTokenStore = SecureTokenStore()

    async def get_oauth_manager(self) -> ETradeOAuthManager:
        """Get or create OAuth manager."""
        if self.oauth_manager is None:
            try:
                self.oauth_manager = ETradeOAuthManager()
            except ETradeOAuthError as e:
                raise HTTPException(
                    status_code=500,
                    detail=f"OAuth configuration error: {e}"
                )
        return self.oauth_manager

    async def load_stored_tokens(self) -> Optional[OAuthTokens]:
        """Load stored tokens if available."""
        return await self.token_store.load_tokens()


# Global auth state (injected in main.py lifespan)
_auth_state = AuthState()


def get_auth_state() -> AuthState:
    """Dependency to get auth state."""
    return _auth_state


# Endpoints

@router.get("/status", response_model=AuthStatusResponse)
async def get_auth_status(
    state: AuthState = Depends(get_auth_state),
) -> AuthStatusResponse:
    """
    Get current authentication status.

    Returns whether the application is authenticated with E*Trade
    and provides non-sensitive token metadata.
    """
    try:
        token_info = await state.token_store.get_token_info()

        if token_info and not token_info.get("is_expired"):
            return AuthStatusResponse(
                authenticated=True,
                token_info={
                    "expires_at": token_info.get("expires_at"),
                    "is_expired": token_info.get("is_expired"),
                },
                message="Authenticated with E*Trade"
            )
        elif token_info and token_info.get("is_expired"):
            return AuthStatusResponse(
                authenticated=False,
                token_info={"is_expired": True},
                message="Authentication expired, please re-authenticate"
            )
        else:
            return AuthStatusResponse(
                authenticated=False,
                token_info=None,
                message="Not authenticated, please start OAuth flow"
            )

    except TokenStoreError as e:
        logger.error(f"Token store error: {e}")
        return AuthStatusResponse(
            authenticated=False,
            token_info=None,
            message=f"Token store error: {e}"
        )


@router.post("/start", response_model=AuthStartResponse)
async def start_oauth_flow(
    callback_url: str = Query(default="oob", description="OAuth callback URL or 'oob' for out-of-band"),
    state: AuthState = Depends(get_auth_state),
) -> AuthStartResponse:
    """
    Start the OAuth 1.0a authentication flow.

    This initiates the E*Trade OAuth flow by:
    1. Getting a request token from E*Trade
    2. Returning an authorization URL for the user to visit

    The user must visit the authorization URL, log in to E*Trade,
    and copy the verification code to complete the flow.
    """
    try:
        oauth_manager = await state.get_oauth_manager()
        oauth_token, authorize_url = await oauth_manager.get_request_token(callback_url)

        return AuthStartResponse(
            authorize_url=authorize_url,
            oauth_token=oauth_token,
            message=(
                "Please visit the authorize URL, log in to E*Trade, "
                "and copy the verification code to complete authentication."
            )
        )

    except ETradeOAuthError as e:
        logger.error(f"Failed to start OAuth flow: {e}")
        raise HTTPException(
            status_code=500,
            detail=f"Failed to start OAuth flow: {e}"
        )


@router.post("/complete", response_model=AuthCompleteResponse)
async def complete_oauth_flow(
    request: AuthCompleteRequest,
    state: AuthState = Depends(get_auth_state),
) -> AuthCompleteResponse:
    """
    Complete the OAuth 1.0a authentication flow.

    Exchanges the verification code for access tokens and stores them securely.
    The verification code is obtained after the user authorizes access on E*Trade.
    """
    try:
        oauth_manager = await state.get_oauth_manager()

        # Exchange verifier for access token
        tokens = await oauth_manager.get_access_token(request.verifier)

        # Store tokens securely
        await state.token_store.save_tokens(tokens)

        token_info = await state.token_store.get_token_info()

        # Reinitialize broker client + tools so agent sees broker as connected
        broker_ok, broker_msg = await _reconnect_broker(state.token_store)

        # Broadcast auth_status so frontend hides auth banner immediately
        try:
            from backend.main import app_state
            if app_state.websocket_manager:
                await app_state.websocket_manager.broadcast_event("auth_status", {
                    "status": "connected",
                    "expires_at": token_info.get("expires_at") if token_info else None,
                    "broker_connected": broker_ok,
                })
        except Exception:
            pass  # Non-critical — frontend will poll status anyway

        return AuthCompleteResponse(
            success=True,  # OAuth tokens ARE valid
            message=f"Authentication successful. {broker_msg}",
            token_info={
                "expires_at": token_info.get("expires_at") if token_info else None,
            },
            broker_connected=broker_ok,
        )

    except ETradeOAuthError as e:
        logger.error(f"Failed to complete OAuth flow: {e}")
        raise HTTPException(
            status_code=400,
            detail=f"Failed to complete OAuth flow: {e}"
        )


@router.post("/refresh", response_model=AuthStatusResponse)
async def refresh_token(
    state: AuthState = Depends(get_auth_state),
) -> AuthStatusResponse:
    """
    Refresh the access token.

    E*Trade access tokens expire after 2 hours of inactivity.
    This endpoint refreshes the token to extend its lifetime.
    """
    try:
        oauth_manager = await state.get_oauth_manager()

        # Load stored tokens
        stored_tokens = await state.token_store.load_tokens()
        if not stored_tokens:
            raise HTTPException(
                status_code=401,
                detail="No stored tokens, please authenticate first"
            )

        # Set tokens in manager and refresh
        oauth_manager.set_tokens(stored_tokens)
        refreshed_tokens = await oauth_manager.renew_access_token()

        # Save refreshed tokens
        await state.token_store.save_tokens(refreshed_tokens)

        token_info = await state.token_store.get_token_info()

        return AuthStatusResponse(
            authenticated=True,
            token_info={
                "expires_at": token_info.get("expires_at") if token_info else None,
            },
            message="Token refreshed successfully"
        )

    except ETradeOAuthError as e:
        logger.error(f"Failed to refresh token: {e}")
        raise HTTPException(
            status_code=401,
            detail=f"Failed to refresh token: {e}"
        )


@router.post("/revoke", response_model=AuthRevokeResponse)
async def revoke_token(
    state: AuthState = Depends(get_auth_state),
) -> AuthRevokeResponse:
    """
    Revoke the access token and clear stored credentials.

    This logs out from E*Trade and removes all stored tokens.
    """
    try:
        oauth_manager = await state.get_oauth_manager()

        # Load and set tokens for revocation
        stored_tokens = await state.token_store.load_tokens()
        if stored_tokens:
            oauth_manager.set_tokens(stored_tokens)
            try:
                await oauth_manager.revoke_access_token()
            except ETradeOAuthError as e:
                logger.warning(f"Failed to revoke token with E*Trade: {e}")
                # Continue to delete local tokens anyway

        # Delete stored tokens
        await state.token_store.delete_tokens()

        # Broadcast so frontend shows auth banner
        try:
            from backend.main import app_state
            if app_state.websocket_manager:
                await app_state.websocket_manager.broadcast_event("auth_status", {
                    "status": "expired",
                    "needs_reauth": True,
                })
        except Exception:
            pass

        return AuthRevokeResponse(
            success=True,
            message="Token revoked and credentials cleared"
        )

    except TokenStoreError as e:
        logger.error(f"Failed to delete stored tokens: {e}")
        raise HTTPException(
            status_code=500,
            detail=f"Failed to delete stored tokens: {e}"
        )


@router.get("/callback")
async def oauth_callback(
    oauth_token: str = Query(...),
    oauth_verifier: str = Query(...),
    state: AuthState = Depends(get_auth_state),
) -> AuthCompleteResponse:
    """
    OAuth callback endpoint for web-based flow.

    If using a web callback instead of out-of-band (oob),
    E*Trade will redirect here with the oauth_token and oauth_verifier.
    """
    return await complete_oauth_flow(
        AuthCompleteRequest(verifier=oauth_verifier),
        state=state,
    )


async def _reconnect_broker(token_store: SecureTokenStore) -> tuple[bool, str]:
    """
    Re-initialize the broker client and wire up agent tools after re-auth.

    Mirrors the startup sequence in main.py: create ETradeClient, find the
    primary account, and call configure_broker_tools().

    Returns:
        (success, message) tuple so callers can distinguish broker failures
        from auth success.
    """
    try:
        from backend.broker.client import ETradeClient
        from backend.broker.accounts import AccountOperations
        from backend.ai.tools.broker import configure as configure_broker_tools
        from backend.market.quotes import QuoteProvider, set_quote_provider
        from backend.main import app_state

        # Create a fresh broker client with the new tokens
        broker_client = ETradeClient(token_store=token_store)
        await broker_client.initialize()
        app_state.broker_client = broker_client

        # Find primary account and wire tools
        ops = AccountOperations(broker_client)
        primary = await ops.get_primary_account()
        if not primary:
            logger.warning("Broker reconnected but no accounts found")
            return False, "Broker connected, but no accounts found."

        configure_broker_tools(broker_client, primary.account_id_key)

        # Refresh quote provider with new broker client
        quote_provider = QuoteProvider(broker_client=broker_client)
        app_state.quote_provider = quote_provider
        set_quote_provider(quote_provider)

        logger.info(f"Broker reconnected (account: {primary.account_id_key[:8]}...)")
        return True, "Broker tools connected."

    except Exception as e:
        logger.error(f"Broker reconnect failed: {e}")
        return False, f"Broker reconnect failed: {e}"
