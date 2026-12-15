"""
Woden Trading Assistant - E*Trade Sandbox Integration Tests

These tests require valid E*Trade sandbox credentials.
Set the following environment variables:
- ETRADE_CONSUMER_KEY: Your E*Trade sandbox API key
- ETRADE_CONSUMER_SECRET: Your E*Trade sandbox API secret
- WODEN_ENV: Set to "sandbox" (default)

Note: Some tests require manual interaction (OAuth flow).
"""

import os
import asyncio
import pytest
from decimal import Decimal
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

# Skip all tests if credentials not configured
ETRADE_CONFIGURED = bool(
    os.getenv("ETRADE_CONSUMER_KEY") and os.getenv("ETRADE_CONSUMER_SECRET")
)

pytestmark = pytest.mark.skipif(
    not ETRADE_CONFIGURED,
    reason="E*Trade credentials not configured"
)


class TestOAuthManager:
    """Test OAuth 1.0a flow."""

    @pytest.fixture
    def oauth_manager(self):
        """Create OAuth manager for testing."""
        from backend.broker.oauth import ETradeOAuthManager
        return ETradeOAuthManager()

    @pytest.mark.asyncio
    async def test_get_request_token(self, oauth_manager):
        """Test getting a request token."""
        oauth_token, authorize_url = await oauth_manager.get_request_token()

        assert oauth_token is not None
        assert len(oauth_token) > 0
        assert authorize_url is not None
        assert "etrade.com" in authorize_url
        assert oauth_token in authorize_url

    @pytest.mark.asyncio
    async def test_request_token_stores_secret(self, oauth_manager):
        """Test that request token stores the token secret."""
        await oauth_manager.get_request_token()

        assert oauth_manager._request_token is not None
        assert oauth_manager._request_token.oauth_token is not None
        assert oauth_manager._request_token.oauth_token_secret is not None


class TestTokenStore:
    """Test secure token storage."""

    @pytest.fixture
    def temp_token_dir(self, tmp_path):
        """Create temporary directory for token storage."""
        return tmp_path / "tokens"

    @pytest.fixture
    def token_store(self, temp_token_dir):
        """Create token store with temp directory."""
        from backend.broker.token_store import SecureTokenStore
        return SecureTokenStore(token_dir=temp_token_dir, use_keyring=False)

    @pytest.fixture
    def sample_tokens(self):
        """Create sample OAuth tokens."""
        from backend.broker.oauth import OAuthTokens
        return OAuthTokens(
            oauth_token="test_token_123",
            oauth_token_secret="test_secret_456",
            expires_at=datetime.now() + timedelta(hours=2),
        )

    @pytest.mark.asyncio
    async def test_save_and_load_tokens(self, token_store, sample_tokens):
        """Test saving and loading tokens."""
        await token_store.save_tokens(sample_tokens)

        loaded = await token_store.load_tokens()

        assert loaded is not None
        assert loaded.oauth_token == sample_tokens.oauth_token
        assert loaded.oauth_token_secret == sample_tokens.oauth_token_secret

    @pytest.mark.asyncio
    async def test_tokens_are_encrypted(self, token_store, sample_tokens, temp_token_dir):
        """Test that tokens are stored encrypted."""
        await token_store.save_tokens(sample_tokens)

        # Read raw file content
        token_file = temp_token_dir / "etrade_tokens.enc"
        with open(token_file, "rb") as f:
            raw_content = f.read()

        # Token values should not appear in plaintext
        assert b"test_token_123" not in raw_content
        assert b"test_secret_456" not in raw_content

    @pytest.mark.asyncio
    async def test_delete_tokens(self, token_store, sample_tokens, temp_token_dir):
        """Test deleting tokens."""
        await token_store.save_tokens(sample_tokens)
        assert await token_store.has_tokens()

        await token_store.delete_tokens()
        assert not await token_store.has_tokens()

    @pytest.mark.asyncio
    async def test_get_token_info(self, token_store, sample_tokens):
        """Test getting token metadata."""
        await token_store.save_tokens(sample_tokens)

        info = await token_store.get_token_info()

        assert info is not None
        assert info["exists"] is True
        assert info["is_expired"] is False
        assert info["token_prefix"] == "test_tok..."


class TestInMemoryTokenStore:
    """Test in-memory token store."""

    @pytest.fixture
    def memory_store(self):
        """Create in-memory token store."""
        from backend.broker.token_store import InMemoryTokenStore
        return InMemoryTokenStore()

    @pytest.fixture
    def sample_tokens(self):
        """Create sample OAuth tokens."""
        from backend.broker.oauth import OAuthTokens
        return OAuthTokens(
            oauth_token="memory_test_token",
            oauth_token_secret="memory_test_secret",
            expires_at=datetime.now() + timedelta(hours=2),
        )

    @pytest.mark.asyncio
    async def test_save_and_load(self, memory_store, sample_tokens):
        """Test in-memory save and load."""
        await memory_store.save_tokens(sample_tokens)
        loaded = await memory_store.load_tokens()

        assert loaded is not None
        assert loaded.oauth_token == sample_tokens.oauth_token


class TestRateLimiter:
    """Test rate limiting."""

    @pytest.fixture
    def rate_limiter(self):
        """Create rate limiter."""
        from backend.broker.client import TokenBucket
        return TokenBucket(rate=2.0, bucket_size=5)

    @pytest.mark.asyncio
    async def test_initial_burst(self, rate_limiter):
        """Test that initial burst is allowed."""
        # Should be able to make bucket_size requests immediately
        for _ in range(5):
            wait_time = await rate_limiter.acquire()
            assert wait_time == 0.0

    @pytest.mark.asyncio
    async def test_rate_limit_after_burst(self, rate_limiter):
        """Test that rate limiting kicks in after burst."""
        # Exhaust burst capacity
        for _ in range(5):
            await rate_limiter.acquire()

        # Next request should require waiting
        wait_time = await rate_limiter.acquire()
        assert wait_time > 0


class TestETradeClient:
    """Test E*Trade client (mocked)."""

    @pytest.fixture
    def mock_oauth_manager(self):
        """Create mocked OAuth manager."""
        from backend.broker.oauth import OAuthTokens
        manager = MagicMock()
        manager.has_valid_tokens.return_value = True
        manager.get_tokens.return_value = OAuthTokens(
            oauth_token="test_token",
            oauth_token_secret="test_secret",
            expires_at=datetime.now() + timedelta(hours=2),
        )
        manager.ensure_valid_token = AsyncMock(return_value=manager.get_tokens())
        manager.sign_request.return_value = {"Authorization": "OAuth ..."}
        return manager

    @pytest.fixture
    def mock_token_store(self):
        """Create mocked token store."""
        store = MagicMock()
        store.save_tokens = AsyncMock()
        store.load_tokens = AsyncMock(return_value=None)
        return store

    @pytest.fixture
    async def client(self, mock_oauth_manager, mock_token_store):
        """Create client with mocked dependencies."""
        from backend.broker.client import ETradeClient
        client = ETradeClient(
            oauth_manager=mock_oauth_manager,
            token_store=mock_token_store,
        )
        yield client
        await client.close()

    @pytest.mark.asyncio
    async def test_client_is_authenticated(self, client, mock_oauth_manager):
        """Test client authentication check."""
        assert client.is_authenticated() is True
        mock_oauth_manager.has_valid_tokens.assert_called()

    @pytest.mark.asyncio
    async def test_client_stats(self, client):
        """Test client statistics."""
        stats = client.get_stats()

        assert stats["request_count"] == 0
        assert stats["is_authenticated"] is True
        assert "sandbox" in stats["base_url"] or "apisb" in stats["base_url"]


class TestAccountOperations:
    """Test account operations (mocked)."""

    @pytest.fixture
    def mock_client(self):
        """Create mocked E*Trade client."""
        client = MagicMock()
        return client

    @pytest.fixture
    def account_ops(self, mock_client):
        """Create account operations with mocked client."""
        from backend.broker.accounts import AccountOperations
        return AccountOperations(mock_client)

    @pytest.mark.asyncio
    async def test_list_accounts(self, account_ops, mock_client):
        """Test listing accounts."""
        mock_client.get_accounts = AsyncMock(return_value={
            "AccountListResponse": {
                "Accounts": {
                    "Account": [
                        {
                            "accountId": "12345678",
                            "accountIdKey": "abc123",
                            "accountName": "Test Account",
                            "accountDesc": "Individual",
                            "accountType": "INDIVIDUAL",
                            "institutionType": "BROKERAGE",
                            "accountStatus": "ACTIVE",
                        }
                    ]
                }
            }
        })

        accounts = await account_ops.list_accounts()

        assert len(accounts) == 1
        assert accounts[0].account_id == "12345678"
        assert accounts[0].account_id_key == "abc123"

    @pytest.mark.asyncio
    async def test_get_balance(self, account_ops, mock_client):
        """Test getting account balance."""
        mock_client.get_account_balance = AsyncMock(return_value={
            "BalanceResponse": {
                "accountId": "12345678",
                "accountType": "CASH",
                "Computed": {
                    "RealTimeValues": {
                        "totalAccountValue": 50000.00,
                    },
                    "netCash": 10000.00,
                    "cashAvailableForInvestment": 10000.00,
                    "cashAvailableForWithdrawal": 10000.00,
                    "unsettledCash": 0.00,
                }
            }
        })

        balance = await account_ops.get_balance("abc123")

        assert balance.account_id == "12345678"
        assert balance.total_account_value == Decimal("50000.00")
        assert balance.net_cash == Decimal("10000.00")


class TestOrderOperations:
    """Test order operations (mocked)."""

    @pytest.fixture
    def mock_client(self):
        """Create mocked E*Trade client."""
        client = MagicMock()
        return client

    @pytest.fixture
    def order_ops(self, mock_client):
        """Create order operations with mocked client."""
        from backend.broker.orders import OrderOperations
        return OrderOperations(mock_client)

    @pytest.mark.asyncio
    async def test_preview_order(self, order_ops, mock_client):
        """Test order preview."""
        from backend.broker.orders import OrderRequest
        from backend.models.enums import OrderSide, OrderType

        mock_client.preview_order = AsyncMock(return_value={
            "PreviewOrderResponse": {
                "PreviewIds": [{"previewId": "preview123"}],
                "Order": [{
                    "estimatedCommission": 0.00,
                    "estimatedTotalAmount": 15000.00,
                }],
            }
        })

        order = OrderRequest(
            symbol="AAPL",
            quantity=100,
            side=OrderSide.BUY,
            order_type=OrderType.MARKET,
        )

        preview = await order_ops.preview_order("abc123", order)

        assert preview.preview_id == "preview123"
        assert preview.symbol == "AAPL"
        assert preview.quantity == 100

    @pytest.mark.asyncio
    async def test_order_validation(self, order_ops):
        """Test order validation."""
        from backend.broker.orders import OrderRequest
        from backend.models.enums import OrderSide, OrderType

        # Invalid: limit order without limit price
        order = OrderRequest(
            symbol="AAPL",
            quantity=100,
            side=OrderSide.BUY,
            order_type=OrderType.LIMIT,
            limit_price=None,
        )

        errors = order.validate()
        assert len(errors) > 0
        assert "Limit price required" in errors[0]

    @pytest.mark.asyncio
    async def test_order_validation_valid(self, order_ops):
        """Test order validation passes for valid order."""
        from backend.broker.orders import OrderRequest
        from backend.models.enums import OrderSide, OrderType

        order = OrderRequest(
            symbol="AAPL",
            quantity=100,
            side=OrderSide.BUY,
            order_type=OrderType.LIMIT,
            limit_price=Decimal("150.00"),
        )

        errors = order.validate()
        assert len(errors) == 0


class TestAuthRouter:
    """Test authentication API endpoints."""

    @pytest.fixture
    def test_client(self):
        """Create test client for FastAPI."""
        from fastapi.testclient import TestClient
        from fastapi import FastAPI
        from backend.api.auth_router import router

        app = FastAPI()
        app.include_router(router)
        return TestClient(app)

    def test_auth_status_unauthenticated(self, test_client):
        """Test status when not authenticated."""
        response = test_client.get("/auth/status")
        assert response.status_code == 200

        data = response.json()
        # May be authenticated or not depending on stored tokens
        assert "authenticated" in data
        assert "message" in data


# Manual Integration Tests
# These require actual E*Trade sandbox credentials and manual verification


@pytest.mark.manual
class TestManualOAuthFlow:
    """
    Manual tests for OAuth flow.

    These tests require human interaction to complete the OAuth flow.
    Run with: pytest -m manual -s
    """

    @pytest.mark.asyncio
    async def test_full_oauth_flow(self):
        """
        Test the complete OAuth flow.

        This test will:
        1. Get a request token
        2. Print the authorization URL
        3. Wait for you to enter the verification code
        4. Exchange for access token
        5. Make a test API call
        """
        from backend.broker.oauth import ETradeOAuthManager
        from backend.broker.client import ETradeClient
        from backend.broker.accounts import AccountOperations

        manager = ETradeOAuthManager()

        # Step 1: Get request token
        oauth_token, authorize_url = await manager.get_request_token()
        print(f"\n\nPlease visit this URL to authorize:\n{authorize_url}\n")

        # Step 2: Get verification code from user
        verifier = input("Enter the verification code: ").strip()

        # Step 3: Exchange for access token
        tokens = await manager.get_access_token(verifier)
        print(f"Access token obtained, expires: {tokens.expires_at}")

        # Step 4: Make a test API call
        client = ETradeClient(oauth_manager=manager)
        accounts = AccountOperations(client)

        account_list = await accounts.list_accounts()
        print(f"\nFound {len(account_list)} account(s):")
        for acc in account_list:
            print(f"  - {acc.account_name} ({acc.account_id})")

        await client.close()

        assert len(account_list) > 0


@pytest.mark.manual
class TestSandboxOrders:
    """
    Manual tests for order operations in sandbox.

    These require authenticated access to E*Trade sandbox.
    """

    @pytest.mark.asyncio
    async def test_preview_order_sandbox(self):
        """Test previewing an order in sandbox."""
        from backend.broker.token_store import SecureTokenStore
        from backend.broker.oauth import ETradeOAuthManager
        from backend.broker.client import ETradeClient
        from backend.broker.accounts import AccountOperations
        from backend.broker.orders import OrderOperations, OrderRequest
        from backend.models.enums import OrderSide, OrderType

        # Load stored tokens
        store = SecureTokenStore()
        tokens = await store.load_tokens()
        if not tokens:
            pytest.skip("No stored tokens, run OAuth flow first")

        manager = ETradeOAuthManager()
        manager.set_tokens(tokens)

        client = ETradeClient(oauth_manager=manager)
        accounts = AccountOperations(client)
        orders = OrderOperations(client)

        try:
            # Get first account
            account_list = await accounts.list_accounts()
            if not account_list:
                pytest.skip("No accounts found")

            account_id_key = account_list[0].account_id_key

            # Preview a buy order
            order = OrderRequest(
                symbol="AAPL",
                quantity=1,
                side=OrderSide.BUY,
                order_type=OrderType.LIMIT,
                limit_price=Decimal("100.00"),  # Low limit to avoid execution
            )

            preview = await orders.preview_order(account_id_key, order)

            print(f"\nOrder Preview:")
            print(f"  Preview ID: {preview.preview_id}")
            print(f"  Symbol: {preview.symbol}")
            print(f"  Quantity: {preview.quantity}")
            print(f"  Commission: ${preview.estimated_commission}")
            print(f"  Total: ${preview.estimated_total_amount}")

            assert preview.preview_id is not None
            assert preview.symbol == "AAPL"

        finally:
            await client.close()
