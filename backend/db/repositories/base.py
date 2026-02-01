"""
Woden Trading Assistant - Base Repository

Provides a generic base repository with common CRUD operations for all entities.
"""

from typing import Generic, TypeVar, Type
from uuid import UUID

from sqlalchemy import select, delete
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.base import Base

T = TypeVar("T", bound=Base)


class BaseRepository(Generic[T]):
    """
    Generic base repository providing common CRUD operations.

    Subclass this repository and specify the model type to get
    type-safe database operations.

    Usage:
        class UserRepository(BaseRepository[UserModel]):
            def __init__(self, session: AsyncSession):
                super().__init__(session, UserModel)
    """

    def __init__(self, session: AsyncSession, model_class: Type[T]) -> None:
        """
        Initialize the repository.

        Args:
            session: The async database session.
            model_class: The SQLAlchemy model class for this repository.
        """
        self.session = session
        self.model_class = model_class

    async def create(self, model_data: dict) -> T:
        """
        Create a new entity.

        Args:
            model_data: Dictionary of field values for the new entity.

        Returns:
            The created entity instance.
        """
        instance = self.model_class(**model_data)
        self.session.add(instance)
        await self.session.flush()
        await self.session.refresh(instance)
        return instance

    async def get_by_id(self, id: UUID) -> T | None:
        """
        Get an entity by its ID.

        Args:
            id: The UUID of the entity to retrieve.

        Returns:
            The entity if found, None otherwise.
        """
        result = await self.session.execute(
            select(self.model_class).where(self.model_class.id == id)
        )
        return result.scalar_one_or_none()

    async def get_all(self, limit: int = 100, offset: int = 0) -> list[T]:
        """
        Get all entities with pagination.

        Args:
            limit: Maximum number of entities to return.
            offset: Number of entities to skip.

        Returns:
            List of entities.
        """
        result = await self.session.execute(
            select(self.model_class).limit(limit).offset(offset)
        )
        return list(result.scalars().all())

    async def update(self, id: UUID, model_data: dict) -> T | None:
        """
        Update an existing entity.

        Args:
            id: The UUID of the entity to update.
            model_data: Dictionary of field values to update.

        Returns:
            The updated entity if found, None otherwise.
        """
        instance = await self.get_by_id(id)
        if instance is None:
            return None

        for key, value in model_data.items():
            if hasattr(instance, key):
                setattr(instance, key, value)

        await self.session.flush()
        await self.session.refresh(instance)
        return instance

    async def delete(self, id: UUID) -> bool:
        """
        Delete an entity by its ID.

        Args:
            id: The UUID of the entity to delete.

        Returns:
            True if the entity was deleted, False if not found.
        """
        result = await self.session.execute(
            delete(self.model_class).where(self.model_class.id == id)
        )
        return result.rowcount > 0

    async def exists(self, id: UUID) -> bool:
        """
        Check if an entity exists.

        Args:
            id: The UUID of the entity to check.

        Returns:
            True if the entity exists, False otherwise.
        """
        result = await self.session.execute(
            select(self.model_class.id).where(self.model_class.id == id)
        )
        return result.scalar_one_or_none() is not None

    async def count(self) -> int:
        """
        Count all entities.

        Returns:
            Total number of entities.
        """
        from sqlalchemy import func

        result = await self.session.execute(
            select(func.count()).select_from(self.model_class)
        )
        return result.scalar_one()
