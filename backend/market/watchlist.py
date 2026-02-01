"""
Woden Trading Assistant - Watchlist Management

Manages watchlists with persistence and real-time quote updates.
"""

import json
import logging
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Optional
from uuid import uuid4

from backend.models.market import Quote, Watchlist, WatchlistItem

logger = logging.getLogger(__name__)

# Default watchlist storage location
DEFAULT_WATCHLIST_PATH = Path(".woden-memory/watchlists")


class WatchlistManager:
    """
    Manages watchlists with CRUD operations and persistence.

    Features:
    - Multiple named watchlists
    - Symbol alerts (price above/below thresholds)
    - Persistence to disk
    - Default watchlist support
    """

    def __init__(self, storage_path: Optional[Path] = None):
        """
        Initialize the watchlist manager.

        Args:
            storage_path: Directory to store watchlist data
        """
        self._storage_path = storage_path or DEFAULT_WATCHLIST_PATH
        self._watchlists: dict[str, Watchlist] = {}
        self._default_watchlist_id: Optional[str] = None
        self._load_watchlists()

    def _load_watchlists(self) -> None:
        """Load watchlists from storage."""
        if not self._storage_path.exists():
            self._storage_path.mkdir(parents=True, exist_ok=True)
            # Create a default watchlist
            default = self._create_default_watchlist()
            self._watchlists[default.id] = default
            self._default_watchlist_id = default.id
            self._save_watchlist(default)
            return

        for file_path in self._storage_path.glob("*.json"):
            try:
                with open(file_path) as f:
                    data = json.load(f)
                watchlist = self._deserialize_watchlist(data)
                self._watchlists[watchlist.id] = watchlist
                if watchlist.is_default:
                    self._default_watchlist_id = watchlist.id
            except Exception as e:
                logger.error(f"Error loading watchlist from {file_path}: {e}")

        # Ensure we have a default watchlist
        if not self._default_watchlist_id and not self._watchlists:
            default = self._create_default_watchlist()
            self._watchlists[default.id] = default
            self._default_watchlist_id = default.id
            self._save_watchlist(default)

    def _create_default_watchlist(self) -> Watchlist:
        """Create the default watchlist."""
        watchlist_id = str(uuid4())
        return Watchlist(
            id=watchlist_id,
            name="Default",
            description="Default watchlist",
            is_default=True,
            items=[],
        )

    def _save_watchlist(self, watchlist: Watchlist) -> None:
        """Save a watchlist to storage."""
        file_path = self._storage_path / f"{watchlist.id}.json"
        try:
            self._storage_path.mkdir(parents=True, exist_ok=True)
            with open(file_path, "w") as f:
                json.dump(self._serialize_watchlist(watchlist), f, indent=2)
        except Exception as e:
            logger.error(f"Error saving watchlist {watchlist.id}: {e}")

    def _serialize_watchlist(self, watchlist: Watchlist) -> dict:
        """Serialize a watchlist to a dictionary."""
        return {
            "id": watchlist.id,
            "name": watchlist.name,
            "description": watchlist.description,
            "is_default": watchlist.is_default,
            "created_at": watchlist.created_at.isoformat(),
            "updated_at": watchlist.updated_at.isoformat(),
            "items": [
                {
                    "symbol": item.symbol,
                    "added_at": item.added_at.isoformat(),
                    "notes": item.notes,
                    "alert_price_above": str(item.alert_price_above)
                    if item.alert_price_above
                    else None,
                    "alert_price_below": str(item.alert_price_below)
                    if item.alert_price_below
                    else None,
                    "priority": item.priority,
                }
                for item in watchlist.items
            ],
        }

    def _deserialize_watchlist(self, data: dict) -> Watchlist:
        """Deserialize a watchlist from a dictionary."""
        items = [
            WatchlistItem(
                symbol=item["symbol"],
                added_at=datetime.fromisoformat(item["added_at"]),
                notes=item.get("notes"),
                alert_price_above=Decimal(item["alert_price_above"])
                if item.get("alert_price_above")
                else None,
                alert_price_below=Decimal(item["alert_price_below"])
                if item.get("alert_price_below")
                else None,
                priority=item.get("priority", 0),
            )
            for item in data.get("items", [])
        ]

        return Watchlist(
            id=data["id"],
            name=data["name"],
            description=data.get("description"),
            is_default=data.get("is_default", False),
            created_at=datetime.fromisoformat(data["created_at"]),
            updated_at=datetime.fromisoformat(data["updated_at"]),
            items=items,
        )

    def create_watchlist(
        self, name: str, description: Optional[str] = None
    ) -> Watchlist:
        """
        Create a new watchlist.

        Args:
            name: Watchlist name
            description: Optional description

        Returns:
            The created watchlist
        """
        watchlist_id = str(uuid4())
        watchlist = Watchlist(
            id=watchlist_id,
            name=name,
            description=description,
            items=[],
        )
        self._watchlists[watchlist_id] = watchlist
        self._save_watchlist(watchlist)
        logger.info(f"Created watchlist: {name} ({watchlist_id})")
        return watchlist

    def get_watchlist(self, watchlist_id: str) -> Optional[Watchlist]:
        """
        Get a watchlist by ID.

        Args:
            watchlist_id: Watchlist ID

        Returns:
            Watchlist or None if not found
        """
        return self._watchlists.get(watchlist_id)

    def get_default_watchlist(self) -> Optional[Watchlist]:
        """Get the default watchlist."""
        if self._default_watchlist_id:
            return self._watchlists.get(self._default_watchlist_id)
        return None

    def get_all_watchlists(self) -> list[Watchlist]:
        """Get all watchlists."""
        return list(self._watchlists.values())

    def update_watchlist(
        self,
        watchlist_id: str,
        name: Optional[str] = None,
        description: Optional[str] = None,
    ) -> Optional[Watchlist]:
        """
        Update a watchlist's metadata.

        Args:
            watchlist_id: Watchlist ID
            name: New name (optional)
            description: New description (optional)

        Returns:
            Updated watchlist or None if not found
        """
        watchlist = self._watchlists.get(watchlist_id)
        if not watchlist:
            return None

        updates = {"updated_at": datetime.utcnow()}
        if name is not None:
            updates["name"] = name
        if description is not None:
            updates["description"] = description

        updated = watchlist.model_copy(update=updates)
        self._watchlists[watchlist_id] = updated
        self._save_watchlist(updated)
        return updated

    def delete_watchlist(self, watchlist_id: str) -> bool:
        """
        Delete a watchlist.

        Args:
            watchlist_id: Watchlist ID

        Returns:
            True if deleted, False if not found or is default
        """
        watchlist = self._watchlists.get(watchlist_id)
        if not watchlist:
            return False

        if watchlist.is_default:
            logger.warning("Cannot delete the default watchlist")
            return False

        del self._watchlists[watchlist_id]
        file_path = self._storage_path / f"{watchlist_id}.json"
        try:
            file_path.unlink(missing_ok=True)
        except Exception as e:
            logger.error(f"Error deleting watchlist file: {e}")

        logger.info(f"Deleted watchlist: {watchlist.name} ({watchlist_id})")
        return True

    def add_symbol(
        self,
        symbol: str,
        watchlist_id: Optional[str] = None,
        notes: Optional[str] = None,
        alert_price_above: Optional[Decimal] = None,
        alert_price_below: Optional[Decimal] = None,
        priority: int = 0,
    ) -> Optional[Watchlist]:
        """
        Add a symbol to a watchlist.

        Args:
            symbol: Stock ticker symbol
            watchlist_id: Watchlist ID (uses default if not specified)
            notes: Optional notes
            alert_price_above: Alert when price goes above this level
            alert_price_below: Alert when price goes below this level
            priority: Priority level

        Returns:
            Updated watchlist or None if not found
        """
        wl_id = watchlist_id or self._default_watchlist_id
        if not wl_id:
            logger.error("No watchlist ID provided and no default watchlist")
            return None

        watchlist = self._watchlists.get(wl_id)
        if not watchlist:
            return None

        symbol = symbol.upper().strip()
        if symbol in watchlist.symbols:
            logger.debug(f"Symbol {symbol} already in watchlist {wl_id}")
            return watchlist

        new_item = WatchlistItem(
            symbol=symbol,
            notes=notes,
            alert_price_above=alert_price_above,
            alert_price_below=alert_price_below,
            priority=priority,
        )

        updated = watchlist.model_copy(
            update={
                "items": watchlist.items + [new_item],
                "updated_at": datetime.utcnow(),
            }
        )
        self._watchlists[wl_id] = updated
        self._save_watchlist(updated)
        logger.info(f"Added {symbol} to watchlist {watchlist.name}")
        return updated

    def remove_symbol(
        self, symbol: str, watchlist_id: Optional[str] = None
    ) -> Optional[Watchlist]:
        """
        Remove a symbol from a watchlist.

        Args:
            symbol: Stock ticker symbol
            watchlist_id: Watchlist ID (uses default if not specified)

        Returns:
            Updated watchlist or None if not found
        """
        wl_id = watchlist_id or self._default_watchlist_id
        if not wl_id:
            return None

        watchlist = self._watchlists.get(wl_id)
        if not watchlist:
            return None

        symbol = symbol.upper().strip()
        updated = watchlist.remove_symbol(symbol)
        self._watchlists[wl_id] = updated
        self._save_watchlist(updated)
        logger.info(f"Removed {symbol} from watchlist {watchlist.name}")
        return updated

    def update_symbol_alerts(
        self,
        symbol: str,
        watchlist_id: Optional[str] = None,
        alert_price_above: Optional[Decimal] = None,
        alert_price_below: Optional[Decimal] = None,
        notes: Optional[str] = None,
    ) -> Optional[Watchlist]:
        """
        Update alert settings for a symbol.

        Args:
            symbol: Stock ticker symbol
            watchlist_id: Watchlist ID (uses default if not specified)
            alert_price_above: Alert when price goes above this level
            alert_price_below: Alert when price goes below this level
            notes: Optional notes

        Returns:
            Updated watchlist or None if not found
        """
        wl_id = watchlist_id or self._default_watchlist_id
        if not wl_id:
            return None

        watchlist = self._watchlists.get(wl_id)
        if not watchlist:
            return None

        symbol = symbol.upper().strip()
        new_items = []
        found = False

        for item in watchlist.items:
            if item.symbol == symbol:
                found = True
                new_items.append(
                    WatchlistItem(
                        symbol=item.symbol,
                        added_at=item.added_at,
                        notes=notes if notes is not None else item.notes,
                        alert_price_above=alert_price_above
                        if alert_price_above is not None
                        else item.alert_price_above,
                        alert_price_below=alert_price_below
                        if alert_price_below is not None
                        else item.alert_price_below,
                        priority=item.priority,
                    )
                )
            else:
                new_items.append(item)

        if not found:
            return None

        updated = watchlist.model_copy(
            update={"items": new_items, "updated_at": datetime.utcnow()}
        )
        self._watchlists[wl_id] = updated
        self._save_watchlist(updated)
        return updated

    def get_all_symbols(self) -> list[str]:
        """Get all unique symbols across all watchlists."""
        symbols = set()
        for watchlist in self._watchlists.values():
            symbols.update(watchlist.symbols)
        return sorted(list(symbols))

    def check_alerts(self, quotes: dict[str, Quote]) -> list[dict]:
        """
        Check for triggered price alerts.

        Args:
            quotes: Dict mapping symbol to Quote

        Returns:
            List of triggered alerts
        """
        alerts = []

        for watchlist in self._watchlists.values():
            for item in watchlist.items:
                quote = quotes.get(item.symbol)
                if not quote:
                    continue

                price = quote.last_price

                if item.alert_price_above and price >= item.alert_price_above:
                    alerts.append(
                        {
                            "type": "price_above",
                            "symbol": item.symbol,
                            "watchlist": watchlist.name,
                            "price": price,
                            "threshold": item.alert_price_above,
                            "message": f"{item.symbol} hit ${price} (above ${item.alert_price_above})",
                        }
                    )

                if item.alert_price_below and price <= item.alert_price_below:
                    alerts.append(
                        {
                            "type": "price_below",
                            "symbol": item.symbol,
                            "watchlist": watchlist.name,
                            "price": price,
                            "threshold": item.alert_price_below,
                            "message": f"{item.symbol} hit ${price} (below ${item.alert_price_below})",
                        }
                    )

        return alerts

    def set_default_watchlist(self, watchlist_id: str) -> bool:
        """
        Set a watchlist as the default.

        Args:
            watchlist_id: Watchlist ID to set as default

        Returns:
            True if successful, False if not found
        """
        if watchlist_id not in self._watchlists:
            return False

        # Remove default from previous
        if self._default_watchlist_id and self._default_watchlist_id in self._watchlists:
            old_default = self._watchlists[self._default_watchlist_id]
            updated_old = old_default.model_copy(update={"is_default": False})
            self._watchlists[self._default_watchlist_id] = updated_old
            self._save_watchlist(updated_old)

        # Set new default
        new_default = self._watchlists[watchlist_id]
        updated_new = new_default.model_copy(update={"is_default": True})
        self._watchlists[watchlist_id] = updated_new
        self._default_watchlist_id = watchlist_id
        self._save_watchlist(updated_new)

        return True


# Global singleton instance
_watchlist_manager: Optional[WatchlistManager] = None


def get_watchlist_manager(storage_path: Optional[Path] = None) -> WatchlistManager:
    """Get the global watchlist manager instance."""
    global _watchlist_manager
    if _watchlist_manager is None:
        _watchlist_manager = WatchlistManager(storage_path)
    return _watchlist_manager


def set_watchlist_manager(manager: WatchlistManager) -> None:
    """Set the global watchlist manager instance."""
    global _watchlist_manager
    _watchlist_manager = manager
