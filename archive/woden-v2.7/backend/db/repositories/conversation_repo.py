"""
Woden Trading Assistant - Conversation Repository

Repository for conversation message database operations.
Provides session-based queries and message history retrieval.
"""

from typing import Optional
from uuid import UUID

from sqlalchemy import select, desc, and_
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.models.conversation import ConversationMessageModel
from backend.db.models.conversation_summary import ConversationSummaryModel
from backend.db.repositories.base import BaseRepository


class ConversationRepository(BaseRepository[ConversationMessageModel]):
    """
    Repository for conversation message operations.

    Provides methods for storing and retrieving messages
    in the conversation feed, grouped by session.
    """

    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, ConversationMessageModel)

    async def add_message(
        self,
        session_id: UUID,
        role: str,
        message_type: str,
        content: Optional[str] = None,
        tool_calls: Optional[dict] = None,
        metadata: Optional[dict] = None,
    ) -> ConversationMessageModel:
        """
        Add a message to the conversation.

        Args:
            session_id: The conversation session UUID
            role: Who sent it (user, assistant, system, tool)
            message_type: Kind of message (chat, tool_call, tool_result, system_event, trade_proposal, heartbeat)
            content: Text content of the message
            tool_calls: Tool call data (JSONB)
            metadata: Additional context (tokens, latency, etc.)

        Returns:
            The created ConversationMessageModel instance.
        """
        return await self.create({
            "session_id": session_id,
            "role": role,
            "message_type": message_type,
            "content": content,
            "tool_calls": tool_calls,
            "metadata_": metadata,
        })

    async def get_session_messages(
        self,
        session_id: UUID,
        limit: int = 100,
        offset: int = 0,
    ) -> list[ConversationMessageModel]:
        """
        Get messages for a session in chronological order.

        Args:
            session_id: The session to retrieve messages for
            limit: Maximum messages to return
            offset: Number of messages to skip

        Returns:
            List of messages ordered by created_at ascending.
        """
        result = await self.session.execute(
            select(ConversationMessageModel)
            .where(ConversationMessageModel.session_id == session_id)
            .order_by(ConversationMessageModel.created_at)
            .limit(limit)
            .offset(offset)
        )
        return list(result.scalars().all())

    async def get_recent_messages(
        self,
        session_id: UUID,
        limit: int = 50,
    ) -> list[ConversationMessageModel]:
        """
        Get the most recent messages for a session.

        Returns messages in chronological order (oldest first)
        by fetching the last N messages and reversing.

        Args:
            session_id: The session to retrieve messages for
            limit: Number of recent messages to return

        Returns:
            List of recent messages, oldest first.
        """
        result = await self.session.execute(
            select(ConversationMessageModel)
            .where(ConversationMessageModel.session_id == session_id)
            .order_by(desc(ConversationMessageModel.created_at))
            .limit(limit)
        )
        messages = list(result.scalars().all())
        messages.reverse()
        return messages

    async def get_by_type(
        self,
        session_id: UUID,
        message_type: str,
        limit: int = 50,
    ) -> list[ConversationMessageModel]:
        """
        Get messages of a specific type within a session.

        Args:
            session_id: The session to query
            message_type: Filter by message type
            limit: Maximum messages to return

        Returns:
            List of matching messages.
        """
        result = await self.session.execute(
            select(ConversationMessageModel)
            .where(
                and_(
                    ConversationMessageModel.session_id == session_id,
                    ConversationMessageModel.message_type == message_type,
                )
            )
            .order_by(desc(ConversationMessageModel.created_at))
            .limit(limit)
        )
        return list(result.scalars().all())

    async def count_session_messages(self, session_id: UUID) -> int:
        """
        Count messages in a session.

        Args:
            session_id: The session to count messages for

        Returns:
            Number of messages in the session.
        """
        from sqlalchemy import func

        result = await self.session.execute(
            select(func.count())
            .select_from(ConversationMessageModel)
            .where(ConversationMessageModel.session_id == session_id)
        )
        return result.scalar_one()

    # ---- Conversation summaries ----

    async def get_session_summary(self, session_id: UUID) -> str | None:
        """
        Get the most recent summary for a session.

        Returns:
            The summary text, or None if no summary exists.
        """
        result = await self.session.execute(
            select(ConversationSummaryModel.summary)
            .where(ConversationSummaryModel.session_id == session_id)
            .order_by(desc(ConversationSummaryModel.created_at))
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def save_session_summary(
        self,
        session_id: UUID,
        summary: str,
        messages_summarized: int,
        token_estimate: int | None = None,
    ) -> ConversationSummaryModel:
        """
        Save or append a session summary.

        Creates a new summary row (multiple rows per session are fine —
        get_session_summary returns the most recent).
        """
        instance = ConversationSummaryModel(
            session_id=session_id,
            summary=summary,
            messages_summarized=messages_summarized,
            token_estimate=token_estimate,
        )
        self.session.add(instance)
        await self.session.flush()
        await self.session.refresh(instance)
        return instance
