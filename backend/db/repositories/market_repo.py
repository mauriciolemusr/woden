"""
Woden Trading Assistant - Market Repository

Repository for market data, quotes, and watchlist database operations.
"""

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select, delete
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from sqlalchemy.dialects.postgresql import insert

from backend.db.models.market import WatchlistModel, WatchlistItemModel, QuoteModel
from backend.db.repositories.base import BaseRepository


class MarketRepository(BaseRepository[QuoteModel]):
    """
    Repository for market quote operations.

    Handles quote caching and retrieval.
    """

    def __init__(self, session: AsyncSession) -> None:
        """Initialize the market repository."""
        super().__init__(session, QuoteModel)

    async def upsert_quote(self, symbol: str, quote_data: dict) -> QuoteModel:
        """
        Insert or update a quote for a symbol.

        Args:
            symbol: The ticker symbol.
            quote_data: Dictionary of quote field values.

        Returns:
            The created or updated quote.
        """
        symbol_upper = symbol.upper()

        # Check if quote exists
        existing = await self.session.execute(
            select(QuoteModel).where(QuoteModel.symbol == symbol_upper)
        )
        quote = existing.scalar_one_or_none()

        if quote is None:
            # Create new quote
            quote = QuoteModel(symbol=symbol_upper, **quote_data)
            self.session.add(quote)
        else:
            # Update existing quote
            for key, value in quote_data.items():
                if hasattr(quote, key):
                    setattr(quote, key, value)
            quote.timestamp = datetime.utcnow()

        await self.session.flush()
        await self.session.refresh(quote)
        return quote

    async def get_quotes(self, symbols: list[str]) -> list[QuoteModel]:
        """
        Get quotes for multiple symbols.

        Args:
            symbols: List of ticker symbols.

        Returns:
            List of quotes for the requested symbols.
        """
        symbols_upper = [s.upper() for s in symbols]
        result = await self.session.execute(
            select(QuoteModel).where(QuoteModel.symbol.in_(symbols_upper))
        )
        return list(result.scalars().all())

    async def get_quote(self, symbol: str) -> QuoteModel | None:
        """
        Get a single quote by symbol.

        Args:
            symbol: The ticker symbol.

        Returns:
            The quote if found, None otherwise.
        """
        result = await self.session.execute(
            select(QuoteModel).where(QuoteModel.symbol == symbol.upper())
        )
        return result.scalar_one_or_none()

    async def delete_stale_quotes(self, before: datetime) -> int:
        """
        Delete quotes older than a given timestamp.

        Args:
            before: Delete quotes with timestamp before this time.

        Returns:
            Number of quotes deleted.
        """
        result = await self.session.execute(
            delete(QuoteModel).where(QuoteModel.timestamp < before)
        )
        return result.rowcount


class WatchlistRepository(BaseRepository[WatchlistModel]):
    """
    Repository for watchlist operations.
    """

    def __init__(self, session: AsyncSession) -> None:
        """Initialize the watchlist repository."""
        super().__init__(session, WatchlistModel)

    async def get_all_with_items(self) -> list[WatchlistModel]:
        """
        Get all watchlists with their items loaded.

        Returns:
            List of watchlists with items.
        """
        result = await self.session.execute(
            select(WatchlistModel)
            .options(selectinload(WatchlistModel.items))
            .order_by(WatchlistModel.name)
        )
        return list(result.scalars().all())

    async def get_default(self) -> WatchlistModel | None:
        """
        Get the default watchlist.

        Returns:
            The default watchlist if exists, None otherwise.
        """
        result = await self.session.execute(
            select(WatchlistModel)
            .options(selectinload(WatchlistModel.items))
            .where(WatchlistModel.is_default == True)
        )
        return result.scalar_one_or_none()

    async def get_by_name(self, name: str) -> WatchlistModel | None:
        """
        Get a watchlist by name.

        Args:
            name: The watchlist name.

        Returns:
            The watchlist if found, None otherwise.
        """
        result = await self.session.execute(
            select(WatchlistModel)
            .options(selectinload(WatchlistModel.items))
            .where(WatchlistModel.name == name)
        )
        return result.scalar_one_or_none()

    async def set_default(self, id: UUID) -> WatchlistModel | None:
        """
        Set a watchlist as the default.

        Args:
            id: The watchlist UUID to make default.

        Returns:
            The updated watchlist if found, None otherwise.
        """
        # First, unset any current default
        current_default = await self.get_default()
        if current_default:
            current_default.is_default = False

        # Set the new default
        watchlist = await self.get_by_id(id)
        if watchlist is None:
            return None

        watchlist.is_default = True
        await self.session.flush()
        await self.session.refresh(watchlist)
        return watchlist

    async def add_symbol(
        self, watchlist_id: UUID, symbol: str, alert_prices: dict | None = None
    ) -> WatchlistItemModel | None:
        """
        Add a symbol to a watchlist.

        Args:
            watchlist_id: The watchlist UUID.
            symbol: The ticker symbol to add.
            alert_prices: Optional price alert configuration.

        Returns:
            The created watchlist item if successful, None if watchlist not found.
        """
        watchlist = await self.get_by_id(watchlist_id)
        if watchlist is None:
            return None

        symbol_upper = symbol.upper()

        # Check if already exists
        existing = await self.session.execute(
            select(WatchlistItemModel).where(
                WatchlistItemModel.watchlist_id == watchlist_id,
                WatchlistItemModel.symbol == symbol_upper,
            )
        )
        if existing.scalar_one_or_none():
            return None  # Already exists

        item = WatchlistItemModel(
            watchlist_id=watchlist_id,
            symbol=symbol_upper,
            alert_prices=alert_prices,
        )
        self.session.add(item)
        await self.session.flush()
        await self.session.refresh(item)
        return item

    async def remove_symbol(self, watchlist_id: UUID, symbol: str) -> bool:
        """
        Remove a symbol from a watchlist.

        Args:
            watchlist_id: The watchlist UUID.
            symbol: The ticker symbol to remove.

        Returns:
            True if removed, False if not found.
        """
        result = await self.session.execute(
            delete(WatchlistItemModel).where(
                WatchlistItemModel.watchlist_id == watchlist_id,
                WatchlistItemModel.symbol == symbol.upper(),
            )
        )
        return result.rowcount > 0

    async def get_watchlist_symbols(self, watchlist_id: UUID) -> list[str]:
        """
        Get all symbols in a watchlist.

        Args:
            watchlist_id: The watchlist UUID.

        Returns:
            List of symbols in the watchlist.
        """
        result = await self.session.execute(
            select(WatchlistItemModel.symbol).where(
                WatchlistItemModel.watchlist_id == watchlist_id
            )
        )
        return list(result.scalars().all())

    async def manage_watchlist(
        self, name: str, symbols: list[str], create_if_missing: bool = True
    ) -> WatchlistModel | None:
        """
        Create or update a watchlist with the given symbols.

        Args:
            name: The watchlist name.
            symbols: List of symbols to set in the watchlist.
            create_if_missing: Create the watchlist if it doesn't exist.

        Returns:
            The watchlist if successful, None if not found and not creating.
        """
        watchlist = await self.get_by_name(name)

        if watchlist is None:
            if not create_if_missing:
                return None
            # Create new watchlist
            watchlist = WatchlistModel(name=name)
            self.session.add(watchlist)
            await self.session.flush()
            await self.session.refresh(watchlist)

        # Clear existing items
        await self.session.execute(
            delete(WatchlistItemModel).where(
                WatchlistItemModel.watchlist_id == watchlist.id
            )
        )

        # Add new symbols
        for symbol in symbols:
            item = WatchlistItemModel(
                watchlist_id=watchlist.id,
                symbol=symbol.upper(),
            )
            self.session.add(item)

        await self.session.flush()
        await self.session.refresh(watchlist)
        return watchlist
