"""
Woden Trading Assistant - Position Repository

Repository for position and stop monitor database operations.
"""

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from backend.db.models.position import PositionModel, StopMonitorModel
from backend.db.repositories.base import BaseRepository


class PositionRepository(BaseRepository[PositionModel]):
    """
    Repository for position operations.

    Extends BaseRepository with position-specific query methods.
    """

    def __init__(self, session: AsyncSession) -> None:
        """Initialize the position repository."""
        super().__init__(session, PositionModel)

    async def get_open(self) -> list[PositionModel]:
        """
        Get all open positions.

        Returns:
            List of positions with status 'open'.
        """
        result = await self.session.execute(
            select(PositionModel)
            .options(selectinload(PositionModel.stop_monitor))
            .where(PositionModel.status == "open")
            .order_by(PositionModel.opened_at.desc())
        )
        return list(result.scalars().all())

    async def get_by_symbol(self, symbol: str) -> PositionModel | None:
        """
        Get an open position for a specific symbol.

        Args:
            symbol: The ticker symbol.

        Returns:
            The open position for the symbol if exists, None otherwise.
        """
        result = await self.session.execute(
            select(PositionModel)
            .options(selectinload(PositionModel.stop_monitor))
            .where(PositionModel.symbol == symbol.upper())
            .where(PositionModel.status == "open")
        )
        return result.scalar_one_or_none()

    async def update_pnl(
        self, id: UUID, current_price: float, pnl: float
    ) -> PositionModel | None:
        """
        Update the current price and P&L for a position.

        Args:
            id: The position UUID.
            current_price: The current market price.
            pnl: The calculated unrealized P&L.

        Returns:
            The updated position if found, None otherwise.
        """
        position = await self.get_by_id(id)
        if position is None:
            return None

        # Calculate P&L percentage
        cost_basis = position.entry_price * position.quantity
        pnl_percent = (Decimal(str(pnl)) / cost_basis) * 100 if cost_basis else Decimal("0")

        position.current_price = Decimal(str(current_price))
        position.unrealized_pnl = Decimal(str(pnl))
        position.unrealized_pnl_percent = pnl_percent

        await self.session.flush()
        await self.session.refresh(position)
        return position

    async def close_position(
        self, id: UUID, close_price: float
    ) -> PositionModel | None:
        """
        Close a position.

        Args:
            id: The position UUID.
            close_price: The closing price.

        Returns:
            The closed position if found, None otherwise.
        """
        position = await self.get_by_id(id)
        if position is None:
            return None

        # Calculate final P&L
        close_decimal = Decimal(str(close_price))
        if position.side == "buy":
            final_pnl = (close_decimal - position.entry_price) * position.quantity
        else:
            final_pnl = (position.entry_price - close_decimal) * position.quantity

        position.status = "closed"
        position.current_price = close_decimal
        position.realized_pnl = position.realized_pnl + final_pnl
        position.unrealized_pnl = Decimal("0")
        position.unrealized_pnl_percent = Decimal("0")
        position.closed_at = datetime.utcnow()

        await self.session.flush()
        await self.session.refresh(position)
        return position

    async def get_by_proposal(self, proposal_id: UUID) -> PositionModel | None:
        """
        Get a position by its originating proposal ID.

        Args:
            proposal_id: The trade proposal UUID.

        Returns:
            The position if found, None otherwise.
        """
        result = await self.session.execute(
            select(PositionModel)
            .options(selectinload(PositionModel.stop_monitor))
            .where(PositionModel.proposal_id == proposal_id)
        )
        return result.scalar_one_or_none()

    async def get_closing(self) -> list[PositionModel]:
        """
        Get all positions with exit orders placed.

        Returns:
            List of positions with status 'closing'.
        """
        result = await self.session.execute(
            select(PositionModel)
            .options(selectinload(PositionModel.stop_monitor))
            .where(PositionModel.status == "closing")
        )
        return list(result.scalars().all())

    async def get_by_strategy(self, strategy_name: str) -> list[PositionModel]:
        """
        Get all positions for a specific strategy.

        Args:
            strategy_name: The strategy name.

        Returns:
            List of positions for the strategy.
        """
        result = await self.session.execute(
            select(PositionModel)
            .options(selectinload(PositionModel.stop_monitor))
            .where(PositionModel.strategy_name == strategy_name)
            .where(PositionModel.status == "open")
        )
        return list(result.scalars().all())


class StopMonitorRepository(BaseRepository[StopMonitorModel]):
    """
    Repository for stop monitor operations.
    """

    def __init__(self, session: AsyncSession) -> None:
        """Initialize the stop monitor repository."""
        super().__init__(session, StopMonitorModel)

    async def get_by_position(self, position_id: UUID) -> StopMonitorModel | None:
        """
        Get the stop monitor for a position.

        Args:
            position_id: The position UUID.

        Returns:
            The stop monitor if exists, None otherwise.
        """
        result = await self.session.execute(
            select(StopMonitorModel).where(StopMonitorModel.position_id == position_id)
        )
        return result.scalar_one_or_none()

    async def get_active(self) -> list[StopMonitorModel]:
        """
        Get all active stop monitors.

        Returns:
            List of active stop monitors.
        """
        result = await self.session.execute(
            select(StopMonitorModel)
            .options(selectinload(StopMonitorModel.position))
            .where(StopMonitorModel.is_active == True)
        )
        return list(result.scalars().all())

    async def trigger(
        self, id: UUID, reason: str
    ) -> StopMonitorModel | None:
        """
        Mark a stop monitor as triggered.

        Args:
            id: The stop monitor UUID.
            reason: The reason for triggering.

        Returns:
            The updated stop monitor if found, None otherwise.
        """
        monitor = await self.get_by_id(id)
        if monitor is None:
            return None

        monitor.is_active = False
        monitor.triggered_at = datetime.utcnow()
        monitor.trigger_reason = reason

        await self.session.flush()
        await self.session.refresh(monitor)
        return monitor

    async def update_trailing(
        self, id: UUID, current_price: float, new_stop_price: float
    ) -> StopMonitorModel | None:
        """
        Update trailing stop values.

        Args:
            id: The stop monitor UUID.
            current_price: The new high water mark.
            new_stop_price: The new stop price.

        Returns:
            The updated stop monitor if found, None otherwise.
        """
        monitor = await self.get_by_id(id)
        if monitor is None:
            return None

        monitor.trailing_high = Decimal(str(current_price))
        monitor.stop_price = Decimal(str(new_stop_price))

        await self.session.flush()
        await self.session.refresh(monitor)
        return monitor
