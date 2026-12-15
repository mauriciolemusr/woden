"""
Woden Trading Assistant - E*Trade Client Wrapper

HTTP client wrapper for E*Trade API with:
- OAuth 1.0a request signing
- Rate limiting (2 requests/second)
- Automatic token refresh
- Sandbox/production URL switching
"""

import time
import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Optional, TypeVar, Callable
from functools import wraps

import httpx

from backend.config import config
from backend.broker.oauth import ETradeOAuthManager, OAuthTokens, ETradeOAuthError
from backend.broker.token_store import SecureTokenStore

logger = logging.getLogger(__name__)

T = TypeVar("T")


@dataclass
class RateLimitConfig:
    """Rate limiting configuration."""
    requests_per_second: float = 2.0
    burst_size: int = 5
    retry_after_seconds: float = 1.0


class ETradeAPIError(Exception):
    """E*Trade API error."""
    def __init__(
        self,
        message: str,
        status_code: Optional[int] = None,
        error_code: Optional[str] = None,
        response_body: Optional[str] = None,
    ):
        super().__init__(message)
        self.status_code = status_code
        self.error_code = error_code
        self.response_body = response_body


class RateLimitExceededError(ETradeAPIError):
    """Rate limit exceeded."""
    pass


class AuthenticationError(ETradeAPIError):
    """Authentication failed."""
    pass


class TokenBucket:
    """
    Token bucket rate limiter.

    Allows bursting up to bucket_size tokens, refilling at rate tokens/second.
    """

    def __init__(self, rate: float, bucket_size: int):
        """
        Initialize token bucket.

        Args:
            rate: Tokens added per second
            bucket_size: Maximum tokens in bucket
        """
        self.rate = rate
        self.bucket_size = bucket_size
        self.tokens = float(bucket_size)
        self.last_update = time.monotonic()
        self._lock = asyncio.Lock()

    async def acquire(self, tokens: int = 1) -> float:
        """
        Acquire tokens, waiting if necessary.

        Args:
            tokens: Number of tokens to acquire

        Returns:
            Wait time in seconds (0 if no wait needed)
        """
        async with self._lock:
            now = time.monotonic()
            elapsed = now - self.last_update
            self.last_update = now

            # Add tokens for elapsed time
            self.tokens = min(
                self.bucket_size,
                self.tokens + (elapsed * self.rate)
            )

            if self.tokens >= tokens:
                self.tokens -= tokens
                return 0.0

            # Calculate wait time
            needed = tokens - self.tokens
            wait_time = needed / self.rate
            return wait_time


class ETradeClient:
    """
    E*Trade API client with OAuth signing and rate limiting.

    Handles:
    - OAuth 1.0a request signing
    - Rate limiting (2 req/sec by default)
    - Automatic token refresh
    - Error handling and retries
    - Sandbox/production URL switching
    """

    # E*Trade API paths
    ACCOUNTS_PATH = "/v1/accounts/list"
    ACCOUNT_BALANCE_PATH = "/v1/accounts/{account_id_key}/balance"
    ACCOUNT_PORTFOLIO_PATH = "/v1/accounts/{account_id_key}/portfolio"
    ACCOUNT_TRANSACTIONS_PATH = "/v1/accounts/{account_id_key}/transactions"
    ORDER_LIST_PATH = "/v1/accounts/{account_id_key}/orders"
    ORDER_PREVIEW_PATH = "/v1/accounts/{account_id_key}/orders/preview"
    ORDER_PLACE_PATH = "/v1/accounts/{account_id_key}/orders/place"
    ORDER_CANCEL_PATH = "/v1/accounts/{account_id_key}/orders/cancel"
    QUOTE_PATH = "/v1/market/quote/{symbols}"
    LOOKUP_PATH = "/v1/market/lookup/{search}"
    OPTION_CHAINS_PATH = "/v1/market/optionchains"
    OPTION_EXPIRY_PATH = "/v1/market/optionexpiredate"

    def __init__(
        self,
        oauth_manager: Optional[ETradeOAuthManager] = None,
        token_store: Optional[SecureTokenStore] = None,
        rate_limit_config: Optional[RateLimitConfig] = None,
    ):
        """
        Initialize E*Trade client.

        Args:
            oauth_manager: OAuth manager instance
            token_store: Token storage instance
            rate_limit_config: Rate limiting configuration
        """
        self.oauth_manager = oauth_manager
        self.token_store = token_store or SecureTokenStore()
        self.rate_limit_config = rate_limit_config or RateLimitConfig(
            requests_per_second=config.get("etrade.rate_limit_requests_per_second", 2.0)
        )

        self.base_url = config.get_etrade_base_url()
        self.is_sandbox = config.is_sandbox()

        # Rate limiter
        self._rate_limiter = TokenBucket(
            rate=self.rate_limit_config.requests_per_second,
            bucket_size=self.rate_limit_config.burst_size,
        )

        # HTTP client
        self._http_client: Optional[httpx.AsyncClient] = None

        # Request tracking
        self._request_count = 0
        self._last_request_time: Optional[datetime] = None

    async def initialize(self) -> None:
        """
        Initialize the client.

        Loads stored tokens and creates the OAuth manager if needed.
        """
        # Load stored tokens
        stored_tokens = await self.token_store.load_tokens()

        if not self.oauth_manager:
            try:
                self.oauth_manager = ETradeOAuthManager()
            except ETradeOAuthError:
                # OAuth manager requires consumer key/secret
                logger.warning("OAuth manager not configured - authentication required")
                return

        if stored_tokens and not stored_tokens.is_expired():
            self.oauth_manager.set_tokens(stored_tokens)
            logger.info("Loaded valid tokens from storage")
        elif stored_tokens and stored_tokens.is_expired():
            logger.info("Stored tokens expired, re-authentication required")

    async def close(self) -> None:
        """Close the HTTP client."""
        if self._http_client:
            await self._http_client.aclose()
            self._http_client = None

    async def _get_http_client(self) -> httpx.AsyncClient:
        """Get or create HTTP client."""
        if self._http_client is None:
            self._http_client = httpx.AsyncClient(
                timeout=30.0,
                follow_redirects=True,
            )
        return self._http_client

    async def _rate_limit(self) -> None:
        """Wait for rate limit token."""
        wait_time = await self._rate_limiter.acquire()
        if wait_time > 0:
            logger.debug(f"Rate limiting: waiting {wait_time:.2f}s")
            await asyncio.sleep(wait_time)

    def _sign_request(
        self,
        method: str,
        url: str,
        data: Optional[dict] = None,
    ) -> dict:
        """
        Sign request with OAuth 1.0a.

        Args:
            method: HTTP method
            url: Full URL
            data: Request data

        Returns:
            Headers with Authorization
        """
        if not self.oauth_manager:
            raise AuthenticationError("OAuth manager not configured")

        if not self.oauth_manager.has_valid_tokens():
            raise AuthenticationError("No valid access tokens")

        # sign_request returns headers dict including Authorization
        return self.oauth_manager.sign_request(method, url, data)

    async def _request(
        self,
        method: str,
        path: str,
        params: Optional[dict] = None,
        json_data: Optional[dict] = None,
        xml_data: Optional[str] = None,
    ) -> httpx.Response:
        """
        Make an authenticated request to E*Trade API.

        Args:
            method: HTTP method
            path: API path (will be appended to base URL)
            params: Query parameters
            json_data: JSON request body
            xml_data: XML request body

        Returns:
            HTTP response
        """
        # Ensure valid tokens
        if self.oauth_manager:
            await self.oauth_manager.ensure_valid_token()

            # Save refreshed tokens
            tokens = self.oauth_manager.get_tokens()
            if tokens:
                await self.token_store.save_tokens(tokens)

        # Rate limit
        await self._rate_limit()

        url = f"{self.base_url}{path}"

        # Sign request
        headers = self._sign_request(method, url, params)

        # Set content type
        if json_data:
            headers["Content-Type"] = "application/json"
            headers["Accept"] = "application/json"
        elif xml_data:
            headers["Content-Type"] = "application/xml"
            headers["Accept"] = "application/xml"
        else:
            headers["Accept"] = "application/json"

        client = await self._get_http_client()

        try:
            response = await client.request(
                method=method,
                url=url,
                params=params,
                json=json_data,
                content=xml_data.encode() if xml_data else None,
                headers=headers,
            )

            self._request_count += 1
            self._last_request_time = datetime.now()

            # Handle errors
            if response.status_code == 401:
                raise AuthenticationError(
                    "Authentication failed",
                    status_code=401,
                    response_body=response.text,
                )
            elif response.status_code == 429:
                raise RateLimitExceededError(
                    "Rate limit exceeded",
                    status_code=429,
                    response_body=response.text,
                )
            elif response.status_code >= 400:
                raise ETradeAPIError(
                    f"API error: {response.status_code}",
                    status_code=response.status_code,
                    response_body=response.text,
                )

            return response

        except httpx.TimeoutException as e:
            raise ETradeAPIError(f"Request timeout: {e}")
        except httpx.RequestError as e:
            raise ETradeAPIError(f"Network error: {e}")

    async def get(
        self,
        path: str,
        params: Optional[dict] = None,
    ) -> dict:
        """
        Make GET request and return JSON response.

        Args:
            path: API path
            params: Query parameters

        Returns:
            JSON response as dictionary
        """
        response = await self._request("GET", path, params=params)
        return response.json()

    async def post(
        self,
        path: str,
        json_data: Optional[dict] = None,
        xml_data: Optional[str] = None,
    ) -> dict:
        """
        Make POST request and return JSON response.

        Args:
            path: API path
            json_data: JSON request body
            xml_data: XML request body

        Returns:
            JSON response as dictionary
        """
        response = await self._request(
            "POST",
            path,
            json_data=json_data,
            xml_data=xml_data,
        )
        return response.json()

    async def put(
        self,
        path: str,
        json_data: Optional[dict] = None,
    ) -> dict:
        """
        Make PUT request and return JSON response.

        Args:
            path: API path
            json_data: JSON request body

        Returns:
            JSON response as dictionary
        """
        response = await self._request("PUT", path, json_data=json_data)
        return response.json()

    async def delete(
        self,
        path: str,
        params: Optional[dict] = None,
    ) -> dict:
        """
        Make DELETE request and return JSON response.

        Args:
            path: API path
            params: Query parameters

        Returns:
            JSON response as dictionary
        """
        response = await self._request("DELETE", path, params=params)
        return response.json()

    # Convenience methods for common operations

    async def get_accounts(self) -> dict:
        """Get list of accounts."""
        return await self.get(self.ACCOUNTS_PATH)

    async def get_account_balance(
        self,
        account_id_key: str,
        real_time_nav: bool = True,
    ) -> dict:
        """
        Get account balance.

        Args:
            account_id_key: Account identifier
            real_time_nav: Include real-time NAV

        Returns:
            Account balance data
        """
        path = self.ACCOUNT_BALANCE_PATH.format(account_id_key=account_id_key)
        params = {"instType": "BROKERAGE", "realTimeNAV": str(real_time_nav).lower()}
        return await self.get(path, params=params)

    async def get_portfolio(
        self,
        account_id_key: str,
        count: int = 50,
    ) -> dict:
        """
        Get account portfolio positions.

        Args:
            account_id_key: Account identifier
            count: Maximum positions to return

        Returns:
            Portfolio data
        """
        path = self.ACCOUNT_PORTFOLIO_PATH.format(account_id_key=account_id_key)
        params = {"count": count}
        return await self.get(path, params=params)

    async def get_quote(
        self,
        symbols: list[str],
        detail_flag: str = "ALL",
    ) -> dict:
        """
        Get market quotes for symbols.

        Args:
            symbols: List of symbols (max 25 per E*TRADE API)
            detail_flag: Level of detail (FUNDAMENTAL, INTRADAY, OPTIONS, WEEK_52, ALL)

        Returns:
            Quote data
        """
        if len(symbols) > 25:
            raise ValueError("Maximum 25 symbols per quote request")

        path = self.QUOTE_PATH.format(symbols=",".join(symbols))
        params = {"detailFlag": detail_flag}
        return await self.get(path, params=params)

    async def get_quotes(
        self,
        symbols: list[str],
        detail_flag: str = "ALL",
    ) -> list[dict]:
        """
        Get market quotes as a flat list of dicts.

        Adapter for QuoteProvider._fetch_batch() which expects list[dict].
        Calls get_quote() then flattens the nested E*Trade response
        (QuoteResponse.QuoteData[].All + Product) into one dict per symbol.

        Args:
            symbols: List of symbols (max 25 per E*TRADE API)
            detail_flag: Detail level

        Returns:
            List of flattened quote dicts, one per symbol.
        """
        response = await self.get_quote(symbols, detail_flag=detail_flag)

        quote_data = (
            response
            .get("QuoteResponse", {})
            .get("QuoteData", [])
        )

        results: list[dict] = []
        for item in quote_data:
            flat: dict[str, Any] = {}
            # Merge top-level fields (dateTime, etc.)
            for key, value in item.items():
                if not isinstance(value, dict):
                    flat[key] = value
            # Merge Product sub-dict (symbol, securityType, etc.)
            if "Product" in item:
                flat.update(item["Product"])
            # Merge All sub-dict (lastTrade, bid, ask, volume, etc.)
            if "All" in item:
                flat.update(item["All"])
            results.append(flat)

        return results

    async def preview_order(
        self,
        account_id_key: str,
        order_data: dict,
    ) -> dict:
        """
        Preview an order before placing.

        Args:
            account_id_key: Account identifier
            order_data: Order details

        Returns:
            Preview response with order details and cost
        """
        path = self.ORDER_PREVIEW_PATH.format(account_id_key=account_id_key)
        return await self.post(path, json_data=order_data)

    async def place_order(
        self,
        account_id_key: str,
        order_data: dict,
        preview_id: str,
    ) -> dict:
        """
        Place an order.

        Args:
            account_id_key: Account identifier
            order_data: Order details (with preview ID)
            preview_id: Preview ID from preview response

        Returns:
            Order response
        """
        path = self.ORDER_PLACE_PATH.format(account_id_key=account_id_key)
        # PreviewIds already nested inside PlaceOrderRequest by OrderOperations._build_order_request()
        return await self.post(path, json_data=order_data)

    async def cancel_order(
        self,
        account_id_key: str,
        order_id: str,
    ) -> dict:
        """
        Cancel an order.

        Args:
            account_id_key: Account identifier
            order_id: Order ID to cancel

        Returns:
            Cancellation response
        """
        path = self.ORDER_CANCEL_PATH.format(account_id_key=account_id_key)
        return await self.put(path, json_data={"orderId": order_id})

    async def get_orders(
        self,
        account_id_key: str,
        status: Optional[str] = None,
        from_date: Optional[str] = None,
        to_date: Optional[str] = None,
        symbol: Optional[str] = None,
        transaction_type: Optional[str] = None,
        count: int = 100,
    ) -> dict:
        """
        Get order list.

        Args:
            account_id_key: Account identifier
            status: Filter by status (OPEN, EXECUTED, CANCELLED, etc.)
            from_date: Start date (MMDDYYYY)
            to_date: End date (MMDDYYYY)
            symbol: Filter by symbol (up to 25 comma-separated)
            transaction_type: Filter by transaction type
            count: Maximum orders to return

        Returns:
            Order list
        """
        path = self.ORDER_LIST_PATH.format(account_id_key=account_id_key)
        params = {"count": count}
        if status:
            params["status"] = status
        if from_date:
            params["fromDate"] = from_date
        if to_date:
            params["toDate"] = to_date
        if symbol:
            params["symbol"] = symbol
        if transaction_type:
            params["transactionType"] = transaction_type
        return await self.get(path, params=params)

    async def get_transactions(
        self,
        account_id_key: str,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        sort_order: str = "DESC",
        count: int = 50,
        marker: Optional[str] = None,
    ) -> dict:
        """
        Get account transaction history.

        Args:
            account_id_key: Account identifier
            start_date: Start date (MMDDYYYY)
            end_date: End date (MMDDYYYY)
            sort_order: Sort order (ASC or DESC)
            count: Maximum transactions to return (max 50)
            marker: Pagination marker from previous response

        Returns:
            Transaction list
        """
        path = self.ACCOUNT_TRANSACTIONS_PATH.format(account_id_key=account_id_key)
        params: dict[str, Any] = {"count": min(count, 50), "sortOrder": sort_order}
        if start_date:
            params["startDate"] = start_date
        if end_date:
            params["endDate"] = end_date
        if marker:
            params["marker"] = marker
        return await self.get(path, params=params)

    async def get_option_chains(
        self,
        symbol: str,
        expiry_year: Optional[int] = None,
        expiry_month: Optional[int] = None,
        expiry_day: Optional[int] = None,
        strike_price_near: Optional[float] = None,
        no_of_strikes: Optional[int] = 10,
        include_weekly: bool = True,
        skip_adjusted: bool = True,
        chain_type: str = "CALLPUT",
    ) -> dict:
        """
        Get option chains for a symbol.

        Args:
            symbol: Underlying symbol
            expiry_year: Expiration year
            expiry_month: Expiration month
            expiry_day: Expiration day
            strike_price_near: Center strike price
            no_of_strikes: Number of strikes to return (None = all available)
            include_weekly: Include weekly options
            skip_adjusted: Skip adjusted options
            chain_type: CALL, PUT, or CALLPUT

        Returns:
            Option chain data
        """
        params: dict[str, Any] = {
            "symbol": symbol.upper(),
            "includeWeekly": str(include_weekly).lower(),
            "skipAdjusted": str(skip_adjusted).lower(),
            "chainType": chain_type,
        }
        if no_of_strikes is not None:
            params["noOfStrikes"] = no_of_strikes
        if expiry_year:
            params["expiryYear"] = expiry_year
        if expiry_month:
            params["expiryMonth"] = expiry_month
        if expiry_day:
            params["expiryDay"] = expiry_day
        if strike_price_near is not None:
            params["strikePriceNear"] = strike_price_near
        return await self.get(self.OPTION_CHAINS_PATH, params=params)

    async def get_option_expiry_dates(self, symbol: str) -> dict:
        """
        Get available option expiry dates for a symbol.

        Args:
            symbol: Underlying symbol

        Returns:
            Expiry dates data
        """
        params = {"symbol": symbol.upper()}
        return await self.get(self.OPTION_EXPIRY_PATH, params=params)

    async def lookup_symbol(self, search: str) -> dict:
        """
        Look up symbols by company name or partial ticker.

        Args:
            search: Search term

        Returns:
            Matching symbols
        """
        path = self.LOOKUP_PATH.format(search=search)
        return await self.get(path)

    # Status and info

    def is_authenticated(self) -> bool:
        """Check if client has valid authentication."""
        return self.oauth_manager is not None and self.oauth_manager.has_valid_tokens()

    def get_stats(self) -> dict:
        """Get client statistics."""
        return {
            "request_count": self._request_count,
            "last_request_time": (
                self._last_request_time.isoformat() if self._last_request_time else None
            ),
            "is_authenticated": self.is_authenticated(),
            "is_sandbox": self.is_sandbox,
            "base_url": self.base_url,
        }
