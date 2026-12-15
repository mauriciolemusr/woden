"""
Woden Trading Assistant - Position Syncer

Position synchronization with 2-minute TTL cache and order event refresh.
Caches positions and refreshes on order fill events for accurate tracking.
"""

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any, Optional, Protocol, runtime_checkable

from cachetools import TTLCache
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

logger = logging.getLogger(__name__)

# Cache configuration
CACHE_TTL_SECONDS = 120  # 2 minutes
CACHE_MAX_SIZE = 50  # Max accounts to cache positions for


@dataclass
class CachedPosition:
    """Cached position with full details."""

    symbol: str
    quantity: Decimal
    position_type: str  # LONG, SHORT
    cost_basis: Decimal
    current_price: Decimal
    market_value: Decimal
    pnl: Decimal
    pnl_percent: Decimal
    day_pnl: Decimal
    day_pnl_percent: Decimal
    average_cost: Decimal
    symbol_description: str = ""
    quote_timestamp: Optional[datetime] = None
    cached_at: datetime = field(default_factory=datetime.utcnow)

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary representation."""
        return {
            "symbol": self.symbol,
            "quantity": float(self.quantity),
            "position_type": self.position_type,
            "cost_basis": float(self.cost_basis),
            "current_price": float(self.current_price),
            "market_value": float(self.market_value),
            "pnl": float(self.pnl),
            "pnl_percent": float(self.pnl_percent),
            "day_pnl": float(self.day_pnl),
            "day_pnl_percent": float(self.day_pnl_percent),
            "average_cost": float(self.average_cost),
            "symbol_description": self.symbol_description,
            "quote_timestamp": (
                self.quote_timestamp.isoformat() if self.quote_timestamp else None
            ),
            "cached_at": self.cached_at.isoformat(),
        }


@dataclass
class CachedPortfolio:
    """Cached portfolio with positions and summary."""

    account_id: str
    account_id_key: str
    positions: list[CachedPosition] = field(default_factory=list)
    total_market_value: Decimal = Decimal("0")
    total_pnl: Decimal = Decimal("0")
    total_day_pnl: Decimal = Decimal("0")
    cached_at: datetime = field(default_factory=datetime.utcnow)

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary representation."""
        return {
            "account_id": self.account_id,
            "account_id_key": self.account_id_key,
            "positions": [p.to_dict() for p in self.positions],
            "total_market_value": float(self.total_market_value),
            "total_pnl": float(self.total_pnl),
            "total_day_pnl": float(self.total_day_pnl),
            "cached_at": self.cached_at.isoformat(),
        }


@runtime_checkable
class BrokerClient(Protocol):
    """Protocol for broker client to fetch position data."""

    async def get_portfolio(self, account_id_key: str) -> dict: ...


@runtime_checkable
class WebSocketManager(Protocol):
    """Protocol for WebSocket manager to broadcast updates."""

    async def broadcast(
        self, message: dict[str, Any], channel: Optional[str] = None
    ) -> None: ...


class PositionSyncer:
    """
    Position syncer with 2-minute TTL cache and order event refresh.

    Features:
    - 2-minute TTL cache for positions
    - Automatic refresh on order fill events
    - Database persistence for position history
    - WebSocket broadcast for real-time updates
    """

    def __init__(
        self,
        broker_client: Optional[BrokerClient] = None,
        db_session_factory: Optional[async_sessionmaker[AsyncSession]] = None,
        websocket_manager: Optional[WebSocketManager] = None,
        cache_ttl: int = CACHE_TTL_SECONDS,
        cache_max_size: int = CACHE_MAX_SIZE,
    ):
        """
        Initialize the position syncer.

        Args:
            broker_client: Client to fetch positions from broker
            db_session_factory: SQLAlchemy async session factory
            websocket_manager: Manager for WebSocket broadcasts
            cache_ttl: Cache time-to-live in seconds (default: 120 = 2 minutes)
            cache_max_size: Maximum number of accounts to cache
        """
        self._broker_client = broker_client
        self._db_session_factory = db_session_factory
        self._websocket_manager = websocket_manager

        # Portfolio cache: account_id_key -> CachedPortfolio
        self._portfolio_cache: TTLCache[str, CachedPortfolio] = TTLCache(
            maxsize=cache_max_size, ttl=cache_ttl
        )

        self._cache_ttl = cache_ttl
        self._lock = asyncio.Lock()
        self._is_running = False

    @property
    def is_running(self) -> bool:
        """Whether the syncer is currently running."""
        return self._is_running

    @property
    def broker_client(self) -> Optional[BrokerClient]:
        """Get the broker client."""
        return self._broker_client

    @broker_client.setter
    def broker_client(self, client: BrokerClient) -> None:
        """Set the broker client."""
        self._broker_client = client

    async def start(self) -> None:
        """Start the position syncer."""
        if self._is_running:
            return
        self._is_running = True
        logger.info("PositionSyncer started")

    async def stop(self) -> None:
        """Stop the position syncer."""
        self._is_running = False
        self._portfolio_cache.clear()
        logger.info("PositionSyncer stopped")

    async def get_positions(
        self, account_id_key: str, force_refresh: bool = False
    ) -> list[CachedPosition]:
        """
        Get positions for an account.

        Args:
            account_id_key: Account identifier key
            force_refresh: If True, bypass cache and fetch fresh data

        Returns:
            List of CachedPosition objects
        """
        portfolio = await self.get_portfolio(account_id_key, force_refresh)
        return portfolio.positions if portfolio else []

    async def get_portfolio(
        self, account_id_key: str, force_refresh: bool = False
    ) -> Optional[CachedPortfolio]:
        """
        Get portfolio with positions for an account.

        Args:
            account_id_key: Account identifier key
            force_refresh: If True, bypass cache and fetch fresh data

        Returns:
            CachedPortfolio object or None
        """
        # Check cache first
        if not force_refresh and account_id_key in self._portfolio_cache:
            logger.debug(f"Portfolio cache hit for {account_id_key}")
            return self._portfolio_cache[account_id_key]

        # Fetch from broker
        if not self._broker_client:
            logger.warning("No broker client configured for PositionSyncer")
            return None

        try:
            response = await self._broker_client.get_portfolio(account_id_key)
            portfolio = self._parse_portfolio(account_id_key, response)

            if portfolio:
                # Update cache
                self._portfolio_cache[account_id_key] = portfolio

                # Persist to database
                await self._persist_positions(portfolio)

                logger.info(
                    f"Retrieved portfolio for {account_id_key}: "
                    f"{len(portfolio.positions)} positions"
                )

            return portfolio

        except Exception as e:
            logger.error(f"Failed to get portfolio for {account_id_key}: {e}")
            # Return cached data if available
            return self._portfolio_cache.get(account_id_key)

    def _parse_portfolio(
        self, account_id_key: str, response: dict
    ) -> Optional[CachedPortfolio]:
        """Parse broker response into CachedPortfolio."""
        try:
            portfolio_data = response.get("PortfolioResponse", {})
            account_portfolio = portfolio_data.get("AccountPortfolio", [])

            if isinstance(account_portfolio, dict):
                account_portfolio = [account_portfolio]

            positions: list[CachedPosition] = []
            total_market_value = Decimal("0")
            total_pnl = Decimal("0")
            total_day_pnl = Decimal("0")
            account_id = ""

            for portfolio_item in account_portfolio:
                account_id = portfolio_item.get("accountId", "")
                for position_data in portfolio_item.get("Position", []):
                    position = self._parse_position(position_data)
                    if position:
                        positions.append(position)
                        total_market_value += position.market_value
                        total_pnl += position.pnl
                        total_day_pnl += position.day_pnl

            return CachedPortfolio(
                account_id=account_id,
                account_id_key=account_id_key,
                positions=positions,
                total_market_value=total_market_value,
                total_pnl=total_pnl,
                total_day_pnl=total_day_pnl,
            )

        except Exception as e:
            logger.error(f"Error parsing portfolio: {e}")
            return None

    def _parse_position(self, position_data: dict) -> Optional[CachedPosition]:
        """Parse broker position data into CachedPosition."""
        try:
            product = position_data.get("Product", {})
            quick = position_data.get("Quick", {})

            quantity = Decimal(str(position_data.get("quantity", 0)))
            current_price = Decimal(str(quick.get("lastTrade", 0)))
            cost_basis = Decimal(str(position_data.get("totalCost", 0)))
            market_value = Decimal(str(position_data.get("marketValue", 0)))
            pnl = Decimal(str(position_data.get("totalGain", 0)))
            pnl_percent = Decimal(str(position_data.get("totalGainPct", 0)))
            day_pnl = Decimal(str(quick.get("change", 0))) * quantity
            day_pnl_percent = Decimal(str(quick.get("changePct", 0)))

            return CachedPosition(
                symbol=product.get("symbol", ""),
                quantity=quantity,
                position_type=position_data.get("positionType", "LONG"),
                cost_basis=cost_basis,
                current_price=current_price,
                market_value=market_value,
                pnl=pnl,
                pnl_percent=pnl_percent,
                day_pnl=day_pnl,
                day_pnl_percent=day_pnl_percent,
                average_cost=(cost_basis / quantity if quantity != 0 else Decimal("0")),
                symbol_description=position_data.get("symbolDescription", ""),
                quote_timestamp=datetime.utcnow(),
            )

        except Exception as e:
            logger.error(f"Error parsing position: {e}")
            return None

    async def _persist_positions(self, portfolio: CachedPortfolio) -> None:
        """
        Persist positions to database.

        Args:
            portfolio: Portfolio with positions to persist
        """
        if not self._db_session_factory:
            return

        # Note: This would persist to a positions table if one exists
        # For now, we log the persistence attempt
        logger.debug(
            f"Would persist {len(portfolio.positions)} positions for "
            f"account {portfolio.account_id_key}"
        )

    async def invalidate_cache(self, account_id_key: Optional[str] = None) -> None:
        """
        Invalidate position cache.

        Called on order events to ensure fresh position data.

        Args:
            account_id_key: Specific account to invalidate, or None for all
        """
        async with self._lock:
            if account_id_key:
                self._portfolio_cache.pop(account_id_key, None)
                logger.debug(f"Invalidated position cache for {account_id_key}")
            else:
                self._portfolio_cache.clear()
                logger.debug("Invalidated all position caches")

    async def on_order_filled(
        self, account_id_key: str, order_id: str, symbol: str
    ) -> None:
        """
        Handle order fill event.

        Invalidates cache and optionally broadcasts update.

        Args:
            account_id_key: Account where order was filled
            order_id: ID of the filled order
            symbol: Symbol that was traded
        """
        logger.info(f"Order filled event: {order_id} for {symbol}")

        # Invalidate cache
        await self.invalidate_cache(account_id_key)

        # Fetch fresh positions
        portfolio = await self.get_portfolio(account_id_key, force_refresh=True)

        # Broadcast update
        if portfolio and self._websocket_manager:
            await self._websocket_manager.broadcast(
                {
                    "type": "positions.updated",
                    "data": {
                        "account_id_key": account_id_key,
                        "trigger": "order_filled",
                        "order_id": order_id,
                        "symbol": symbol,
                        "positions": [p.to_dict() for p in portfolio.positions],
                        "summary": {
                            "total_market_value": float(portfolio.total_market_value),
                            "total_pnl": float(portfolio.total_pnl),
                            "total_day_pnl": float(portfolio.total_day_pnl),
                        },
                    },
                },
                channel="positions",
            )

    def get_cached(self, account_id_key: str) -> Optional[CachedPortfolio]:
        """
        Get portfolio from cache without fetching.

        Args:
            account_id_key: Account to look up

        Returns:
            Cached portfolio or None
        """
        return self._portfolio_cache.get(account_id_key)

    def get_position_by_symbol(
        self, account_id_key: str, symbol: str
    ) -> Optional[CachedPosition]:
        """
        Get a specific position by symbol from cache.

        Args:
            account_id_key: Account to look in
            symbol: Symbol to find

        Returns:
            CachedPosition or None
        """
        portfolio = self._portfolio_cache.get(account_id_key)
        if portfolio:
            symbol = symbol.upper()
            for position in portfolio.positions:
                if position.symbol.upper() == symbol:
                    return position
        return None

    @property
    def cache_info(self) -> dict[str, Any]:
        """Get cache statistics."""
        return {
            "portfolio_cache_size": len(self._portfolio_cache),
            "portfolio_cache_max_size": self._portfolio_cache.maxsize,
            "cache_ttl": self._cache_ttl,
        }
