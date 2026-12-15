"""
Woden Trading Assistant - Data Sync Service Orchestrator

Central orchestrator for all data synchronization.
Manages lifecycle of quote, account, position, and order syncers.
"""

import asyncio
import logging
from typing import Any, Optional, Protocol, runtime_checkable

logger = logging.getLogger(__name__)


@runtime_checkable
class Syncer(Protocol):
    """Protocol for syncer implementations."""

    async def start(self) -> None:
        """Start the syncer."""
        ...

    async def stop(self) -> None:
        """Stop the syncer."""
        ...

    @property
    def is_running(self) -> bool:
        """Whether the syncer is currently running."""
        ...


class DataSyncService:
    """
    Central orchestrator for all data synchronization services.

    Manages the lifecycle of:
    - QuoteSyncer: Real-time quotes with 30s TTL cache + DB write-through
    - AccountSyncer: Account balances with 5min cache
    - PositionSyncer: Positions with 2min cache + order event refresh
    - OrderSyncer: Order status polling with WebSocket broadcast

    Usage:
        service = DataSyncService(config, broker_client, db_session_factory, websocket_manager)
        await service.start()
        ...
        await service.stop()
    """

    def __init__(
        self,
        config: Any = None,
        broker_client: Any = None,
        db_session_factory: Any = None,
        websocket_manager: Any = None,
    ):
        """
        Initialize the Data Sync Service.

        Args:
            config: Application configuration manager
            broker_client: E*Trade client for broker API calls
            db_session_factory: SQLAlchemy async session factory for DB operations
            websocket_manager: WebSocket manager for broadcasting updates
        """
        self._config = config
        self._broker_client = broker_client
        self._db_session_factory = db_session_factory
        self._websocket_manager = websocket_manager

        # Syncer instances (lazy initialized)
        self._quote_syncer: Optional[Syncer] = None
        self._account_syncer: Optional[Syncer] = None
        self._position_syncer: Optional[Syncer] = None
        self._order_syncer: Optional[Syncer] = None

        # State
        self._is_running = False
        self._startup_lock = asyncio.Lock()

    @property
    def is_running(self) -> bool:
        """Whether the service is currently running."""
        return self._is_running

    @property
    def quote_syncer(self) -> Optional[Syncer]:
        """Get the quote syncer instance."""
        return self._quote_syncer

    @property
    def account_syncer(self) -> Optional[Syncer]:
        """Get the account syncer instance."""
        return self._account_syncer

    @property
    def position_syncer(self) -> Optional[Syncer]:
        """Get the position syncer instance."""
        return self._position_syncer

    @property
    def order_syncer(self) -> Optional[Syncer]:
        """Get the order syncer instance."""
        return self._order_syncer

    async def start(self) -> None:
        """
        Start all syncers in the correct order.

        Initializes and starts:
        1. QuoteSyncer (foundational - other syncers may need quotes)
        2. AccountSyncer (account info for trading decisions)
        3. PositionSyncer (current positions)
        4. OrderSyncer (active order monitoring)
        """
        async with self._startup_lock:
            if self._is_running:
                logger.warning("DataSyncService already running")
                return

            logger.info("Starting DataSyncService...")

            try:
                # Initialize syncers
                await self._init_syncers()

                # Start syncers in order
                await self._start_syncers()

                self._is_running = True
                logger.info("DataSyncService started successfully")

            except Exception as e:
                logger.error(f"Failed to start DataSyncService: {e}")
                # Attempt cleanup on partial failure
                await self._cleanup_syncers()
                raise

    async def stop(self) -> None:
        """
        Stop all syncers gracefully.

        Stops in reverse order of startup to ensure dependencies are respected.
        """
        if not self._is_running:
            logger.debug("DataSyncService not running, nothing to stop")
            return

        logger.info("Stopping DataSyncService...")

        self._is_running = False

        # Stop in reverse order
        await self._stop_syncers()

        logger.info("DataSyncService stopped")

    async def _init_syncers(self) -> None:
        """Initialize all syncer instances."""
        # Import syncers here to avoid circular imports
        try:
            from backend.data_sync.syncers.quotes import QuoteSyncer

            self._quote_syncer = QuoteSyncer(
                broker_client=self._broker_client,
                db_session_factory=self._db_session_factory,
            )
            logger.debug("QuoteSyncer initialized")
        except ImportError as e:
            logger.warning(f"QuoteSyncer not available: {e}")

        try:
            from backend.data_sync.syncers.accounts import AccountSyncer

            self._account_syncer = AccountSyncer(
                broker_client=self._broker_client,
                db_session_factory=self._db_session_factory,
            )
            logger.debug("AccountSyncer initialized")
        except ImportError as e:
            logger.warning(f"AccountSyncer not available: {e}")

        try:
            from backend.data_sync.syncers.positions import PositionSyncer

            self._position_syncer = PositionSyncer(
                broker_client=self._broker_client,
                db_session_factory=self._db_session_factory,
                websocket_manager=self._websocket_manager,
            )
            logger.debug("PositionSyncer initialized")
        except ImportError as e:
            logger.warning(f"PositionSyncer not available: {e}")

        try:
            from backend.data_sync.syncers.orders import OrderSyncer

            self._order_syncer = OrderSyncer(
                broker_client=self._broker_client,
                db_session_factory=self._db_session_factory,
                websocket_manager=self._websocket_manager,
            )
            logger.debug("OrderSyncer initialized")
        except ImportError as e:
            logger.warning(f"OrderSyncer not available: {e}")

    async def _start_syncers(self) -> None:
        """Start all initialized syncers."""
        syncers = [
            ("QuoteSyncer", self._quote_syncer),
            ("AccountSyncer", self._account_syncer),
            ("PositionSyncer", self._position_syncer),
            ("OrderSyncer", self._order_syncer),
        ]

        for name, syncer in syncers:
            if syncer is not None:
                try:
                    await syncer.start()
                    logger.info(f"{name} started")
                except Exception as e:
                    logger.error(f"Failed to start {name}: {e}")
                    raise

    async def _stop_syncers(self) -> None:
        """Stop all running syncers."""
        # Stop in reverse order
        syncers = [
            ("OrderSyncer", self._order_syncer),
            ("PositionSyncer", self._position_syncer),
            ("AccountSyncer", self._account_syncer),
            ("QuoteSyncer", self._quote_syncer),
        ]

        for name, syncer in syncers:
            if syncer is not None:
                try:
                    await asyncio.wait_for(syncer.stop(), timeout=5.0)
                    logger.info(f"{name} stopped")
                except asyncio.TimeoutError:
                    logger.warning(f"{name} stop timed out")
                except Exception as e:
                    logger.error(f"Error stopping {name}: {e}")

    async def _cleanup_syncers(self) -> None:
        """Clean up syncers on startup failure."""
        await self._stop_syncers()
        self._quote_syncer = None
        self._account_syncer = None
        self._position_syncer = None
        self._order_syncer = None

    def get_status(self) -> dict[str, Any]:
        """
        Get status of all syncers.

        Returns:
            Dictionary with status of each syncer.
        """
        return {
            "is_running": self._is_running,
            "syncers": {
                "quotes": {
                    "initialized": self._quote_syncer is not None,
                    "running": (
                        self._quote_syncer.is_running
                        if self._quote_syncer is not None
                        else False
                    ),
                },
                "accounts": {
                    "initialized": self._account_syncer is not None,
                    "running": (
                        self._account_syncer.is_running
                        if self._account_syncer is not None
                        else False
                    ),
                },
                "positions": {
                    "initialized": self._position_syncer is not None,
                    "running": (
                        self._position_syncer.is_running
                        if self._position_syncer is not None
                        else False
                    ),
                },
                "orders": {
                    "initialized": self._order_syncer is not None,
                    "running": (
                        self._order_syncer.is_running
                        if self._order_syncer is not None
                        else False
                    ),
                },
            },
        }

    async def refresh_quotes(self, symbols: list[str]) -> dict[str, Any]:
        """
        Force refresh quotes for given symbols.

        Args:
            symbols: List of ticker symbols to refresh

        Returns:
            Dictionary of refreshed quotes
        """
        if self._quote_syncer is None:
            logger.warning("QuoteSyncer not available")
            return {}

        # QuoteSyncer will have a get_quotes method
        if hasattr(self._quote_syncer, "get_quotes"):
            return await self._quote_syncer.get_quotes(symbols, force_refresh=True)
        return {}

    async def refresh_account(self, account_id_key: str) -> Optional[Any]:
        """
        Force refresh account balance.

        Args:
            account_id_key: Account identifier

        Returns:
            Account balance data or None
        """
        if self._account_syncer is None:
            logger.warning("AccountSyncer not available")
            return None

        if hasattr(self._account_syncer, "get_balance"):
            return await self._account_syncer.get_balance(
                account_id_key, force_refresh=True
            )
        return None

    async def refresh_positions(self, account_id_key: str) -> list[Any]:
        """
        Force refresh positions for an account.

        Args:
            account_id_key: Account identifier

        Returns:
            List of positions
        """
        if self._position_syncer is None:
            logger.warning("PositionSyncer not available")
            return []

        if hasattr(self._position_syncer, "get_positions"):
            return await self._position_syncer.get_positions(
                account_id_key, force_refresh=True
            )
        return []

    async def on_order_event(self, order_id: str, event_type: str) -> None:
        """
        Handle order events to trigger position refresh.

        Called when orders are filled/cancelled to update positions.

        Args:
            order_id: The order that triggered the event
            event_type: Type of event (filled, cancelled, etc.)
        """
        logger.debug(f"Order event received: {order_id} - {event_type}")

        # Trigger position refresh on order completion
        if event_type in ("filled", "partially_filled"):
            if self._position_syncer is not None and hasattr(
                self._position_syncer, "invalidate_cache"
            ):
                await self._position_syncer.invalidate_cache()


# Global singleton instance
_data_sync_service: Optional[DataSyncService] = None


def get_data_sync_service() -> Optional[DataSyncService]:
    """Get the global DataSyncService instance."""
    return _data_sync_service


def set_data_sync_service(service: DataSyncService) -> None:
    """Set the global DataSyncService instance."""
    global _data_sync_service
    _data_sync_service = service
