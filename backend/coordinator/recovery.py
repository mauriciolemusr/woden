"""
Woden Trading Assistant - Crash Recovery

This module implements crash recovery functionality:
- Load pending proposals on startup
- Sync order status with broker
- Restore position tracking state
- Handle interrupted operations
"""

import asyncio
import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Coroutine, Optional
from zoneinfo import ZoneInfo

from backend.models.enums import OrderStatus

logger = logging.getLogger(__name__)

ET = ZoneInfo("America/New_York")

# Default paths for state persistence
DEFAULT_STATE_DIR = Path("data/state")
PENDING_PROPOSALS_FILE = "pending_proposals.json"
ACTIVE_ORDERS_FILE = "active_orders.json"
POSITIONS_STATE_FILE = "positions_state.json"
RECOVERY_LOG_FILE = "recovery_log.json"


@dataclass
class RecoveryState:
    """State of the recovery process."""
    started_at: datetime = field(default_factory=lambda: datetime.now(ET))
    completed_at: Optional[datetime] = None
    proposals_recovered: int = 0
    orders_synced: int = 0
    positions_restored: int = 0
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass
class PendingProposal:
    """A proposal that was pending when the system crashed."""
    id: str
    symbol: str
    status: OrderStatus
    created_at: datetime
    expires_at: datetime
    data: dict[str, Any]


@dataclass
class ActiveOrder:
    """An order that was active when the system crashed."""
    id: str
    proposal_id: str
    symbol: str
    broker_order_id: Optional[str]
    status: OrderStatus
    submitted_at: datetime
    data: dict[str, Any]


class RecoveryManager:
    """
    Manages crash recovery for the Woden trading system.

    Responsibilities:
    - Persist state to disk periodically
    - Recover pending proposals on startup
    - Sync order status with broker
    - Restore position tracking
    """

    def __init__(self, state_dir: Optional[Path] = None):
        self.state_dir = state_dir or DEFAULT_STATE_DIR
        self._recovery_state: Optional[RecoveryState] = None
        self._pending_proposals: list[PendingProposal] = []
        self._active_orders: list[ActiveOrder] = []

        # Callbacks for recovery operations
        self._get_broker_order_status: Optional[
            Callable[[str], Coroutine[Any, Any, dict[str, Any]]]
        ] = None
        self._restore_proposal: Optional[
            Callable[[dict[str, Any]], Coroutine[Any, Any, bool]]
        ] = None
        self._restore_order: Optional[
            Callable[[dict[str, Any]], Coroutine[Any, Any, bool]]
        ] = None
        self._restore_position: Optional[
            Callable[[dict[str, Any]], Coroutine[Any, Any, bool]]
        ] = None

    def set_broker_status_callback(
        self, callback: Callable[[str], Coroutine[Any, Any, dict[str, Any]]]
    ) -> None:
        """Set callback for fetching broker order status."""
        self._get_broker_order_status = callback

    def set_restore_proposal_callback(
        self, callback: Callable[[dict[str, Any]], Coroutine[Any, Any, bool]]
    ) -> None:
        """Set callback for restoring a proposal."""
        self._restore_proposal = callback

    def set_restore_order_callback(
        self, callback: Callable[[dict[str, Any]], Coroutine[Any, Any, bool]]
    ) -> None:
        """Set callback for restoring an order."""
        self._restore_order = callback

    def set_restore_position_callback(
        self, callback: Callable[[dict[str, Any]], Coroutine[Any, Any, bool]]
    ) -> None:
        """Set callback for restoring a position."""
        self._restore_position = callback

    def _ensure_state_dir(self) -> None:
        """Ensure the state directory exists."""
        self.state_dir.mkdir(parents=True, exist_ok=True)

    async def persist_pending_proposals(self, proposals: list[dict[str, Any]]) -> None:
        """Persist pending proposals to disk."""
        self._ensure_state_dir()
        file_path = self.state_dir / PENDING_PROPOSALS_FILE

        try:
            data = {
                "timestamp": datetime.now(ET).isoformat(),
                "proposals": proposals,
            }
            file_path.write_text(json.dumps(data, indent=2, default=str))
            logger.debug(f"Persisted {len(proposals)} pending proposals")
        except Exception as e:
            logger.error(f"Failed to persist pending proposals: {e}")

    async def persist_active_orders(self, orders: list[dict[str, Any]]) -> None:
        """Persist active orders to disk."""
        self._ensure_state_dir()
        file_path = self.state_dir / ACTIVE_ORDERS_FILE

        try:
            data = {
                "timestamp": datetime.now(ET).isoformat(),
                "orders": orders,
            }
            file_path.write_text(json.dumps(data, indent=2, default=str))
            logger.debug(f"Persisted {len(orders)} active orders")
        except Exception as e:
            logger.error(f"Failed to persist active orders: {e}")

    async def persist_positions_state(self, positions: list[dict[str, Any]]) -> None:
        """Persist positions state to disk."""
        self._ensure_state_dir()
        file_path = self.state_dir / POSITIONS_STATE_FILE

        try:
            data = {
                "timestamp": datetime.now(ET).isoformat(),
                "positions": positions,
            }
            file_path.write_text(json.dumps(data, indent=2, default=str))
            logger.debug(f"Persisted {len(positions)} positions")
        except Exception as e:
            logger.error(f"Failed to persist positions state: {e}")

    def _load_json_file(self, filename: str) -> Optional[dict[str, Any]]:
        """Load a JSON file from the state directory."""
        file_path = self.state_dir / filename

        if not file_path.exists():
            return None

        try:
            return json.loads(file_path.read_text())
        except Exception as e:
            logger.error(f"Failed to load {filename}: {e}")
            return None

    async def _recover_pending_proposals(self) -> int:
        """Recover pending proposals from disk."""
        data = self._load_json_file(PENDING_PROPOSALS_FILE)
        if not data:
            return 0

        proposals = data.get("proposals", [])
        recovered = 0

        for proposal_data in proposals:
            try:
                # Check if proposal is still valid (not expired)
                expires_at = proposal_data.get("expires_at")
                if expires_at:
                    expiry = datetime.fromisoformat(expires_at)
                    if datetime.now(ET) > expiry:
                        logger.info(f"Skipping expired proposal: {proposal_data.get('id')}")
                        self._recovery_state.warnings.append(
                            f"Proposal {proposal_data.get('id')} expired during downtime"
                        )
                        continue

                # Restore the proposal
                if self._restore_proposal:
                    success = await self._restore_proposal(proposal_data)
                    if success:
                        recovered += 1
                        logger.info(f"Recovered proposal: {proposal_data.get('id')}")
                    else:
                        self._recovery_state.warnings.append(
                            f"Failed to restore proposal {proposal_data.get('id')}"
                        )
                else:
                    # Just track it locally
                    self._pending_proposals.append(
                        PendingProposal(
                            id=proposal_data.get("id", ""),
                            symbol=proposal_data.get("symbol", ""),
                            status=OrderStatus(proposal_data.get("status", "proposed")),
                            created_at=datetime.fromisoformat(proposal_data.get("created_at", datetime.now(ET).isoformat())),
                            expires_at=datetime.fromisoformat(proposal_data.get("expires_at", datetime.now(ET).isoformat())),
                            data=proposal_data,
                        )
                    )
                    recovered += 1

            except Exception as e:
                error_msg = f"Error recovering proposal {proposal_data.get('id')}: {e}"
                logger.error(error_msg)
                self._recovery_state.errors.append(error_msg)

        return recovered

    async def _sync_active_orders(self) -> int:
        """Sync active orders with broker status."""
        data = self._load_json_file(ACTIVE_ORDERS_FILE)
        if not data:
            return 0

        orders = data.get("orders", [])
        synced = 0

        for order_data in orders:
            try:
                broker_order_id = order_data.get("broker_order_id")

                if broker_order_id and self._get_broker_order_status:
                    # Fetch current status from broker
                    try:
                        broker_status = await self._get_broker_order_status(broker_order_id)
                        order_data["broker_status"] = broker_status
                        order_data["synced_at"] = datetime.now(ET).isoformat()

                        # Update local status based on broker status
                        if broker_status.get("status"):
                            order_data["status"] = broker_status["status"]

                        logger.info(
                            f"Synced order {broker_order_id}: {broker_status.get('status')}"
                        )
                    except Exception as e:
                        logger.warning(f"Failed to fetch broker status for {broker_order_id}: {e}")
                        self._recovery_state.warnings.append(
                            f"Could not sync order {broker_order_id} with broker"
                        )

                # Restore the order
                if self._restore_order:
                    success = await self._restore_order(order_data)
                    if success:
                        synced += 1
                else:
                    # Just track it locally
                    self._active_orders.append(
                        ActiveOrder(
                            id=order_data.get("id", ""),
                            proposal_id=order_data.get("proposal_id", ""),
                            symbol=order_data.get("symbol", ""),
                            broker_order_id=broker_order_id,
                            status=OrderStatus(order_data.get("status", "submitted")),
                            submitted_at=datetime.fromisoformat(order_data.get("submitted_at", datetime.now(ET).isoformat())),
                            data=order_data,
                        )
                    )
                    synced += 1

            except Exception as e:
                error_msg = f"Error syncing order {order_data.get('id')}: {e}"
                logger.error(error_msg)
                self._recovery_state.errors.append(error_msg)

        return synced

    async def _restore_positions(self) -> int:
        """Restore position tracking state."""
        data = self._load_json_file(POSITIONS_STATE_FILE)
        if not data:
            return 0

        positions = data.get("positions", [])
        restored = 0

        for position_data in positions:
            try:
                if self._restore_position:
                    success = await self._restore_position(position_data)
                    if success:
                        restored += 1
                        logger.info(f"Restored position: {position_data.get('symbol')}")
                    else:
                        self._recovery_state.warnings.append(
                            f"Failed to restore position {position_data.get('symbol')}"
                        )
                else:
                    # Just count it
                    restored += 1

            except Exception as e:
                error_msg = f"Error restoring position {position_data.get('symbol')}: {e}"
                logger.error(error_msg)
                self._recovery_state.errors.append(error_msg)

        return restored

    def _log_recovery_result(self) -> None:
        """Log the recovery result to a file."""
        self._ensure_state_dir()
        file_path = self.state_dir / RECOVERY_LOG_FILE

        try:
            # Load existing log or create new
            if file_path.exists():
                log_data = json.loads(file_path.read_text())
                recoveries = log_data.get("recoveries", [])
            else:
                recoveries = []

            # Add this recovery
            recoveries.append({
                "started_at": self._recovery_state.started_at.isoformat(),
                "completed_at": self._recovery_state.completed_at.isoformat() if self._recovery_state.completed_at else None,
                "proposals_recovered": self._recovery_state.proposals_recovered,
                "orders_synced": self._recovery_state.orders_synced,
                "positions_restored": self._recovery_state.positions_restored,
                "errors": self._recovery_state.errors,
                "warnings": self._recovery_state.warnings,
            })

            # Keep only last 100 recoveries
            recoveries = recoveries[-100:]

            file_path.write_text(json.dumps({"recoveries": recoveries}, indent=2))
        except Exception as e:
            logger.error(f"Failed to log recovery result: {e}")

    async def perform_recovery(self) -> RecoveryState:
        """
        Perform full crash recovery.

        This should be called during application startup.
        """
        logger.info("Starting crash recovery...")
        self._recovery_state = RecoveryState()

        try:
            # Step 1: Recover pending proposals
            logger.info("Recovering pending proposals...")
            self._recovery_state.proposals_recovered = await self._recover_pending_proposals()
            logger.info(f"Recovered {self._recovery_state.proposals_recovered} proposals")

            # Step 2: Sync active orders with broker
            logger.info("Syncing active orders with broker...")
            self._recovery_state.orders_synced = await self._sync_active_orders()
            logger.info(f"Synced {self._recovery_state.orders_synced} orders")

            # Step 3: Restore positions
            logger.info("Restoring positions...")
            self._recovery_state.positions_restored = await self._restore_positions()
            logger.info(f"Restored {self._recovery_state.positions_restored} positions")

            self._recovery_state.completed_at = datetime.now(ET)

        except Exception as e:
            error_msg = f"Critical error during recovery: {e}"
            logger.error(error_msg)
            self._recovery_state.errors.append(error_msg)

        # Log the recovery result
        self._log_recovery_result()

        # Summary
        if self._recovery_state.errors:
            logger.warning(f"Recovery completed with {len(self._recovery_state.errors)} errors")
        else:
            logger.info("Recovery completed successfully")

        return self._recovery_state

    def get_pending_proposals(self) -> list[PendingProposal]:
        """Get proposals recovered during startup."""
        return self._pending_proposals

    def get_active_orders(self) -> list[ActiveOrder]:
        """Get orders recovered during startup."""
        return self._active_orders

    def get_last_recovery_state(self) -> Optional[RecoveryState]:
        """Get the state of the last recovery operation."""
        return self._recovery_state

    async def cleanup_state_files(self) -> None:
        """Clean up state files after successful processing."""
        try:
            for filename in [PENDING_PROPOSALS_FILE, ACTIVE_ORDERS_FILE]:
                file_path = self.state_dir / filename
                if file_path.exists():
                    file_path.unlink()
                    logger.debug(f"Cleaned up state file: {filename}")
        except Exception as e:
            logger.warning(f"Failed to cleanup state files: {e}")

    def clear_recovered_proposal(self, proposal_id: str) -> bool:
        """Remove a proposal from the recovered list after processing."""
        for i, proposal in enumerate(self._pending_proposals):
            if proposal.id == proposal_id:
                del self._pending_proposals[i]
                return True
        return False

    def clear_recovered_order(self, order_id: str) -> bool:
        """Remove an order from the recovered list after processing."""
        for i, order in enumerate(self._active_orders):
            if order.id == order_id:
                del self._active_orders[i]
                return True
        return False


# Global recovery manager instance
_recovery_manager: Optional[RecoveryManager] = None


def get_recovery_manager(state_dir: Optional[Path] = None) -> RecoveryManager:
    """Get or create the global recovery manager instance."""
    global _recovery_manager
    if _recovery_manager is None:
        _recovery_manager = RecoveryManager(state_dir)
    return _recovery_manager


async def perform_startup_recovery(state_dir: Optional[Path] = None) -> RecoveryState:
    """Convenience function to perform recovery during startup."""
    manager = get_recovery_manager(state_dir)
    return await manager.perform_recovery()
