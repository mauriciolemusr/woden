"""
Woden Trading Assistant - Trade Repository

Repository for trade proposal and trade entry database operations.
"""

from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from backend.db.models.trade import TradeProposalModel, TradeEntryModel
from backend.db.repositories.base import BaseRepository


class TradeRepository(BaseRepository[TradeProposalModel]):
    """
    Repository for trade proposal operations.

    Extends BaseRepository with trade-specific query methods.
    """

    def __init__(self, session: AsyncSession) -> None:
        """Initialize the trade repository."""
        super().__init__(session, TradeProposalModel)

    async def get_recent(self, limit: int = 50) -> list[TradeProposalModel]:
        """
        Get recent trade proposals ordered by creation time.

        Args:
            limit: Maximum number of proposals to return.

        Returns:
            List of trade proposals ordered by created_at descending.
        """
        result = await self.session.execute(
            select(TradeProposalModel)
            .options(selectinload(TradeProposalModel.trade_entries))
            .order_by(TradeProposalModel.created_at.desc())
            .limit(limit)
        )
        return list(result.scalars().all())

    async def get_by_status(self, status: str) -> list[TradeProposalModel]:
        """
        Get trade proposals by status.

        Args:
            status: The status to filter by (e.g., 'proposed', 'confirmed', 'filled').

        Returns:
            List of trade proposals with the given status.
        """
        result = await self.session.execute(
            select(TradeProposalModel)
            .options(selectinload(TradeProposalModel.trade_entries))
            .where(TradeProposalModel.status == status)
            .order_by(TradeProposalModel.created_at.desc())
        )
        return list(result.scalars().all())

    async def get_by_symbol(self, symbol: str) -> list[TradeProposalModel]:
        """
        Get trade proposals for a specific symbol.

        Args:
            symbol: The ticker symbol to filter by.

        Returns:
            List of trade proposals for the given symbol.
        """
        result = await self.session.execute(
            select(TradeProposalModel)
            .options(selectinload(TradeProposalModel.trade_entries))
            .where(TradeProposalModel.symbol == symbol.upper())
            .order_by(TradeProposalModel.created_at.desc())
        )
        return list(result.scalars().all())

    async def create_with_entry(
        self, proposal_data: dict, entry_data: dict
    ) -> tuple[TradeProposalModel, TradeEntryModel]:
        """
        Create a trade proposal with its corresponding trade entry atomically.

        Args:
            proposal_data: Dictionary of proposal field values.
            entry_data: Dictionary of trade entry field values.

        Returns:
            Tuple of (proposal, entry) created.
        """
        # Create the proposal
        proposal = TradeProposalModel(**proposal_data)
        self.session.add(proposal)
        await self.session.flush()

        # Create the entry with reference to the proposal
        entry_data["proposal_id"] = proposal.id
        entry = TradeEntryModel(**entry_data)
        self.session.add(entry)
        await self.session.flush()

        await self.session.refresh(proposal)
        await self.session.refresh(entry)

        return proposal, entry

    async def get_by_fingerprint(self, fingerprint: str) -> TradeProposalModel | None:
        """
        Get a trade proposal by its fingerprint for deduplication.

        Args:
            fingerprint: The unique fingerprint hash.

        Returns:
            The trade proposal if found, None otherwise.
        """
        result = await self.session.execute(
            select(TradeProposalModel).where(
                TradeProposalModel.fingerprint == fingerprint
            )
        )
        return result.scalar_one_or_none()

    async def get_pending_proposals(self) -> list[TradeProposalModel]:
        """
        Get all proposals awaiting confirmation.

        Returns:
            List of proposed but not yet confirmed trades.
        """
        return await self.get_by_status("proposed")


class TradeEntryRepository(BaseRepository[TradeEntryModel]):
    """
    Repository for trade entry operations.

    Trade entries represent executed trades.
    """

    def __init__(self, session: AsyncSession) -> None:
        """Initialize the trade entry repository."""
        super().__init__(session, TradeEntryModel)

    async def get_by_proposal(self, proposal_id: UUID) -> list[TradeEntryModel]:
        """
        Get all trade entries for a proposal.

        Args:
            proposal_id: The proposal UUID.

        Returns:
            List of trade entries for the proposal.
        """
        result = await self.session.execute(
            select(TradeEntryModel)
            .where(TradeEntryModel.proposal_id == proposal_id)
            .order_by(TradeEntryModel.filled_at.desc())
        )
        return list(result.scalars().all())

    async def get_entries_in_range(
        self, start: datetime, end: datetime
    ) -> list[TradeEntryModel]:
        """
        Get trade entries within a date range.

        Args:
            start: Start datetime (inclusive).
            end: End datetime (inclusive).

        Returns:
            List of trade entries in the date range.
        """
        result = await self.session.execute(
            select(TradeEntryModel)
            .where(TradeEntryModel.filled_at >= start)
            .where(TradeEntryModel.filled_at <= end)
            .order_by(TradeEntryModel.filled_at.desc())
        )
        return list(result.scalars().all())
