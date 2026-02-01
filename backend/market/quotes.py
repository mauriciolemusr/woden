"""
Woden Trading Assistant - Quote Provider

Real-time quote fetching with TTL caching and batch support.
Uses E*Trade API for quotes with fallback to cached data.
"""

import asyncio
import logging
from datetime import datetime
from decimal import Decimal
from typing import Optional, Protocol, runtime_checkable

from cachetools import TTLCache

from backend.models.market import Quote
from backend.models.enums import AssetClass

logger = logging.getLogger(__name__)

# Cache configuration
CACHE_TTL_SECONDS = 30
CACHE_MAX_SIZE = 500
MAX_BATCH_SIZE = 50


@runtime_checkable
class BrokerClient(Protocol):
    """Protocol for broker client to fetch quotes."""

    async def get_quotes(self, symbols: list[str]) -> list[dict]: ...


class QuoteProvider:
    """
    Quote provider with TTL caching and batch support.

    Features:
    - 30-second TTL cache to reduce API calls
    - Batch fetching up to 50 symbols per request
    - Automatic cache invalidation
    - Fallback to cached data on API errors
    """

    def __init__(
        self,
        broker_client: Optional[BrokerClient] = None,
        cache_ttl: int = CACHE_TTL_SECONDS,
        cache_max_size: int = CACHE_MAX_SIZE,
    ):
        """
        Initialize the quote provider.

        Args:
            broker_client: Client to fetch quotes from broker (optional, can use mock)
            cache_ttl: Cache time-to-live in seconds
            cache_max_size: Maximum number of cached quotes
        """
        self._broker_client = broker_client
        self._cache: TTLCache[str, Quote] = TTLCache(
            maxsize=cache_max_size, ttl=cache_ttl
        )
        self._lock = asyncio.Lock()
        self._pending_requests: dict[str, asyncio.Future[Quote]] = {}

    @property
    def broker_client(self) -> Optional[BrokerClient]:
        """Get the broker client."""
        return self._broker_client

    @broker_client.setter
    def broker_client(self, client: BrokerClient) -> None:
        """Set the broker client."""
        self._broker_client = client

    def _normalize_symbol(self, symbol: str) -> str:
        """Normalize symbol to uppercase."""
        return symbol.upper().strip()

    async def get_quote(self, symbol: str) -> Optional[Quote]:
        """
        Get a quote for a single symbol.

        Args:
            symbol: Stock ticker symbol

        Returns:
            Quote object or None if not found
        """
        symbol = self._normalize_symbol(symbol)

        # Check cache first
        if symbol in self._cache:
            logger.debug(f"Cache hit for {symbol}")
            return self._cache[symbol]

        # Check if there's already a pending request for this symbol
        async with self._lock:
            if symbol in self._pending_requests:
                return await self._pending_requests[symbol]

            # Create a new future for this request
            future: asyncio.Future[Quote] = asyncio.get_event_loop().create_future()
            self._pending_requests[symbol] = future

        try:
            quotes = await self.get_quotes([symbol])
            quote = quotes.get(symbol)

            if quote:
                future.set_result(quote)
            else:
                future.set_result(None)  # type: ignore

            return quote
        except Exception as e:
            future.set_exception(e)
            raise
        finally:
            async with self._lock:
                self._pending_requests.pop(symbol, None)

    async def get_quotes(self, symbols: list[str]) -> dict[str, Quote]:
        """
        Get quotes for multiple symbols with batching.

        Args:
            symbols: List of stock ticker symbols

        Returns:
            Dict mapping symbol to Quote object
        """
        if not symbols:
            return {}

        symbols = [self._normalize_symbol(s) for s in symbols]
        symbols = list(set(symbols))  # Remove duplicates

        result: dict[str, Quote] = {}
        symbols_to_fetch: list[str] = []

        # Check cache first
        for symbol in symbols:
            if symbol in self._cache:
                result[symbol] = self._cache[symbol]
            else:
                symbols_to_fetch.append(symbol)

        if not symbols_to_fetch:
            return result

        # Fetch missing quotes in batches
        for i in range(0, len(symbols_to_fetch), MAX_BATCH_SIZE):
            batch = symbols_to_fetch[i : i + MAX_BATCH_SIZE]
            batch_quotes = await self._fetch_batch(batch)
            result.update(batch_quotes)

        return result

    async def _fetch_batch(self, symbols: list[str]) -> dict[str, Quote]:
        """
        Fetch a batch of quotes from the broker.

        Args:
            symbols: List of symbols to fetch (max 50)

        Returns:
            Dict mapping symbol to Quote
        """
        if not self._broker_client:
            logger.warning("No broker client configured, using mock data")
            return await self._fetch_mock_quotes(symbols)

        try:
            raw_quotes = await self._broker_client.get_quotes(symbols)
            quotes = {}

            for raw in raw_quotes:
                quote = self._parse_quote(raw)
                if quote:
                    quotes[quote.symbol] = quote
                    self._cache[quote.symbol] = quote

            return quotes
        except Exception as e:
            logger.error(f"Error fetching quotes: {e}")
            # Return cached quotes if available
            return {s: self._cache[s] for s in symbols if s in self._cache}

    def _parse_quote(self, raw: dict) -> Optional[Quote]:
        """
        Parse raw quote data from broker API.

        Args:
            raw: Raw quote data from E*Trade API

        Returns:
            Quote object or None if parsing fails
        """
        try:
            symbol = raw.get("symbol", raw.get("Symbol", ""))
            if not symbol:
                return None

            # E*Trade quote fields mapping
            return Quote(
                symbol=symbol.upper(),
                last_price=Decimal(str(raw.get("lastTrade", raw.get("lastPrice", 0)))),
                bid=Decimal(str(raw.get("bid", 0))) if raw.get("bid") else None,
                ask=Decimal(str(raw.get("ask", 0))) if raw.get("ask") else None,
                bid_size=raw.get("bidSize"),
                ask_size=raw.get("askSize"),
                volume=raw.get("totalVolume", raw.get("volume", 0)),
                avg_volume=raw.get("averageVolume"),
                high=Decimal(str(raw.get("high", 0))) if raw.get("high") else None,
                low=Decimal(str(raw.get("low", 0))) if raw.get("low") else None,
                open=Decimal(str(raw.get("open", 0))) if raw.get("open") else None,
                previous_close=(
                    Decimal(str(raw.get("previousClose", 0)))
                    if raw.get("previousClose")
                    else None
                ),
                change=(
                    Decimal(str(raw.get("changeClose", raw.get("change", 0))))
                    if raw.get("changeClose") or raw.get("change")
                    else None
                ),
                change_percent=(
                    Decimal(str(raw.get("changeClosePercentage", raw.get("changePercent", 0))))
                    if raw.get("changeClosePercentage") or raw.get("changePercent")
                    else None
                ),
                week_52_high=(
                    Decimal(str(raw.get("week52High", 0)))
                    if raw.get("week52High")
                    else None
                ),
                week_52_low=(
                    Decimal(str(raw.get("week52Low", 0)))
                    if raw.get("week52Low")
                    else None
                ),
                market_cap=(
                    Decimal(str(raw.get("marketCap", 0)))
                    if raw.get("marketCap")
                    else None
                ),
                pe_ratio=(
                    Decimal(str(raw.get("pe", 0)))
                    if raw.get("pe")
                    else None
                ),
                eps=(
                    Decimal(str(raw.get("eps", 0)))
                    if raw.get("eps")
                    else None
                ),
                dividend_yield=(
                    Decimal(str(raw.get("dividend", 0)))
                    if raw.get("dividend")
                    else None
                ),
                timestamp=datetime.utcnow(),
                asset_class=self._determine_asset_class(raw),
            )
        except Exception as e:
            logger.error(f"Error parsing quote: {e}")
            return None

    def _determine_asset_class(self, raw: dict) -> AssetClass:
        """Determine asset class from raw quote data."""
        security_type = raw.get("securityType", "").lower()
        if security_type == "etf":
            return AssetClass.ETF
        elif security_type == "mutual_fund":
            return AssetClass.MUTUAL_FUND
        elif security_type == "option":
            return AssetClass.OPTION
        return AssetClass.EQUITY

    async def _fetch_mock_quotes(self, symbols: list[str]) -> dict[str, Quote]:
        """
        Generate mock quotes for testing without a broker.

        Args:
            symbols: List of symbols

        Returns:
            Dict of mock quotes
        """
        import random

        quotes = {}
        for symbol in symbols:
            # Generate somewhat realistic mock data
            base_price = Decimal(str(random.uniform(50, 500)))
            change = Decimal(str(random.uniform(-5, 5)))
            change_pct = (change / base_price) * 100

            quote = Quote(
                symbol=symbol,
                last_price=base_price,
                bid=base_price - Decimal("0.01"),
                ask=base_price + Decimal("0.01"),
                bid_size=random.randint(100, 1000),
                ask_size=random.randint(100, 1000),
                volume=random.randint(100000, 10000000),
                avg_volume=random.randint(1000000, 5000000),
                high=base_price + Decimal(str(random.uniform(1, 10))),
                low=base_price - Decimal(str(random.uniform(1, 10))),
                open=base_price - change,
                previous_close=base_price - change,
                change=change.quantize(Decimal("0.01")),
                change_percent=change_pct.quantize(Decimal("0.01")),
                timestamp=datetime.utcnow(),
            )
            quotes[symbol] = quote
            self._cache[symbol] = quote

        return quotes

    def invalidate(self, symbol: str) -> None:
        """
        Invalidate cached quote for a symbol.

        Args:
            symbol: Symbol to invalidate
        """
        symbol = self._normalize_symbol(symbol)
        self._cache.pop(symbol, None)

    def invalidate_all(self) -> None:
        """Invalidate all cached quotes."""
        self._cache.clear()

    def get_cached(self, symbol: str) -> Optional[Quote]:
        """
        Get a quote from cache without fetching.

        Args:
            symbol: Symbol to look up

        Returns:
            Cached quote or None
        """
        symbol = self._normalize_symbol(symbol)
        return self._cache.get(symbol)

    @property
    def cache_info(self) -> dict:
        """Get cache statistics."""
        return {
            "size": len(self._cache),
            "max_size": self._cache.maxsize,
            "ttl": self._cache.ttl,
        }


# Global singleton instance
_quote_provider: Optional[QuoteProvider] = None


def get_quote_provider() -> QuoteProvider:
    """Get the global quote provider instance."""
    global _quote_provider
    if _quote_provider is None:
        _quote_provider = QuoteProvider()
    return _quote_provider


def set_quote_provider(provider: QuoteProvider) -> None:
    """Set the global quote provider instance."""
    global _quote_provider
    _quote_provider = provider
