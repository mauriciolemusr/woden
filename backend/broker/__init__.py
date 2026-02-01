"""
Woden Trading Assistant - E*Trade Broker Integration

This module provides:
- OAuth 1.0a authentication with E*Trade
- Secure token storage with encryption
- Rate-limited API client
- Account and order operations
"""

from backend.broker.oauth import (
    ETradeOAuthManager,
    ETradeOAuthError,
    OAuthTokens,
)
from backend.broker.token_store import (
    SecureTokenStore,
    InMemoryTokenStore,
    TokenStoreError,
)
from backend.broker.client import (
    ETradeClient,
    ETradeAPIError,
    AuthenticationError,
    RateLimitExceededError,
    RateLimitConfig,
)
from backend.broker.accounts import (
    AccountOperations,
    AccountInfo,
    AccountBalance,
    Position,
    Portfolio,
)
from backend.broker.orders import (
    OrderOperations,
    OrderRequest,
    OrderPreview,
    OrderResponse,
    OrderDetail,
)

__all__ = [
    # OAuth
    "ETradeOAuthManager",
    "ETradeOAuthError",
    "OAuthTokens",
    # Token Store
    "SecureTokenStore",
    "InMemoryTokenStore",
    "TokenStoreError",
    # Client
    "ETradeClient",
    "ETradeAPIError",
    "AuthenticationError",
    "RateLimitExceededError",
    "RateLimitConfig",
    # Accounts
    "AccountOperations",
    "AccountInfo",
    "AccountBalance",
    "Position",
    "Portfolio",
    # Orders
    "OrderOperations",
    "OrderRequest",
    "OrderPreview",
    "OrderResponse",
    "OrderDetail",
]
