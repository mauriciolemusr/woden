"""
Woden Trading Assistant - Quote Provider

Real-time quote fetching with TTL caching and batch support.
Uses E*Trade API for quotes with write-through caching to database.
"""

import asyncio
import logging
from datetime import datetime
from decimal import Decimal
from typing import Optional, Protocol, runtime_checkable, TYPE_CHECKING

from cachetools import TTLCache

from backend.models.market import Quote
from backend.models.enums import AssetClass

if TYPE_CHECKING:
    from backend.db.repositories import MarketRepository

logger = logging.getLogger(__name__)

# Cache configuration
CACHE_TTL_SECONDS = 30
CACHE_MAX_SIZE = 500
MAX_BATCH_SIZE = 25


@runtime_checkable
class BrokerClient(Protocol):
    """Protocol for broker client to fetch quotes."""

    async def get_quotes(self, symbols: list[str]) -> list[dict]: ...


class QuoteProvider:
    """
    Quote provider with TTL caching, batch support, and database persistence.

    Features:
    - 30-second TTL cache to reduce API calls
    - Batch fetching up to 50 symbols per request
    - Write-through caching: quotes persist to DB on cache miss
    - Automatic cache invalidation
    - Uses E*Trade API for real quotes
    """

    def __init__(
        self,
        broker_client: Optional[BrokerClient] = None,
        cache_ttl: int = CACHE_TTL_SECONDS,
        cache_max_size: int = CACHE_MAX_SIZE,
        market_repo: Optional["MarketRepository"] = None,
    ):
        """
        Initialize the quote provider.

        Args:
            broker_client: Client to fetch quotes from broker (required for live quotes)
            cache_ttl: Cache time-to-live in seconds
            cache_max_size: Maximum number of cached quotes
            market_repo: Repository for database persistence (write-through caching)
        """
        self._broker_client = broker_client
        self._cache: TTLCache[str, Quote] = TTLCache(
            maxsize=cache_max_size, ttl=cache_ttl
        )
        self._lock = asyncio.Lock()
        self._pending_requests: dict[str, asyncio.Future[Quote]] = {}
        self._market_repo = market_repo

    def set_market_repo(self, market_repo: "MarketRepository") -> None:
        """Set the market repository for database persistence."""
        self._market_repo = market_repo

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

        Uses write-through caching:
        1. Check in-memory cache
        2. If miss, check database
        3. If miss, fetch from broker API
        4. Write to both cache and database

        Args:
            symbol: Stock ticker symbol

        Returns:
            Quote object or None if not found
        """
        symbol = self._normalize_symbol(symbol)

        # Check in-memory cache first
        if symbol in self._cache:
            logger.debug(f"Memory cache hit for {symbol}")
            return self._cache[symbol]

        # Check database on cache miss (if repo available)
        if self._market_repo:
            try:
                db_quote = await self._market_repo.get_quote(symbol)
                if db_quote:
                    # Convert DB model to domain model
                    quote = Quote(
                        symbol=db_quote.symbol,
                        last_price=db_quote.last_price,
                        bid=db_quote.bid,
                        ask=db_quote.ask,
                        volume=db_quote.volume,
                        timestamp=db_quote.timestamp,
                    )
                    # Store in memory cache
                    self._cache[symbol] = quote
                    logger.debug(f"Database cache hit for {symbol}")
                    return quote
            except Exception as e:
                logger.error(f"Failed to get quote from database: {e}")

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

        Uses write-through caching with database persistence.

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

        # Check in-memory cache first
        for symbol in symbols:
            if symbol in self._cache:
                result[symbol] = self._cache[symbol]
            else:
                symbols_to_fetch.append(symbol)

        if not symbols_to_fetch:
            return result

        # Check database for remaining symbols
        if self._market_repo:
            try:
                db_quotes = await self._market_repo.get_quotes(symbols_to_fetch)
                remaining = []
                for symbol in symbols_to_fetch:
                    db_match = next(
                        (q for q in db_quotes if q.symbol == symbol), None
                    )
                    if db_match:
                        quote = Quote(
                            symbol=db_match.symbol,
                            last_price=db_match.last_price,
                            bid=db_match.bid,
                            ask=db_match.ask,
                            volume=db_match.volume,
                            timestamp=db_match.timestamp,
                        )
                        result[symbol] = quote
                        self._cache[symbol] = quote
                    else:
                        remaining.append(symbol)
                symbols_to_fetch = remaining
            except Exception as e:
                logger.error(f"Failed to get quotes from database: {e}")

        if not symbols_to_fetch:
            return result

        # Fetch missing quotes from broker in batches
        for i in range(0, len(symbols_to_fetch), MAX_BATCH_SIZE):
            batch = symbols_to_fetch[i : i + MAX_BATCH_SIZE]
            batch_quotes = await self._fetch_batch(batch)
            result.update(batch_quotes)

        return result

    async def _fetch_batch(self, symbols: list[str]) -> dict[str, Quote]:
        """
        Fetch a batch of quotes from the broker.

        Implements write-through caching: writes to both memory cache and database.

        Args:
            symbols: List of symbols to fetch (max 25 per E*TRADE API)

        Returns:
            Dict mapping symbol to Quote

        Raises:
            RuntimeError: If broker client is not configured
            Exception: If API request fails
        """
        if not self._broker_client:
            raise RuntimeError("No broker client configured - cannot fetch quotes")

        try:
            raw_quotes = await self._broker_client.get_quotes(symbols)
            quotes = {}

            for raw in raw_quotes:
                quote = self._parse_quote(raw)
                if quote:
                    quotes[quote.symbol] = quote
                    # Write to memory cache
                    self._cache[quote.symbol] = quote

                    # Write-through to database
                    if self._market_repo:
                        try:
                            await self._market_repo.save_quote(
                                symbol=quote.symbol,
                                last_price=quote.last_price,
                                bid=quote.bid,
                                ask=quote.ask,
                                volume=quote.volume,
                                timestamp=quote.timestamp,
                            )
                            logger.debug(f"Persisted quote for {quote.symbol} to database")
                        except Exception as e:
                            logger.error(f"Failed to persist quote to database: {e}")

            return quotes
        except Exception as e:
            logger.error(f"Error fetching quotes from broker API: {e}")
            raise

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
