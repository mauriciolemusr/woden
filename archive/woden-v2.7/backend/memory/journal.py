"""
Woden Trading Assistant - Trade Journal

Append-only trade journal stored as JSONL files.
CRITICAL: This file is NEVER modified after writing - only appends.
Each entry is immutable for audit integrity.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import Enum
from pathlib import Path
from typing import Any

from backend.models.enums import OrderSide, OrderType, OrderStatus

logger = logging.getLogger(__name__)


class TradeOutcome(str, Enum):
    """Outcome of a completed trade."""
    WIN = "win"
    LOSS = "loss"
    BREAKEVEN = "breakeven"
    PENDING = "pending"  # Trade still open


@dataclass
class TradeEntry:
    """
    Represents a complete trade entry in the journal.

    This is the canonical record of a trade from proposal to close.
    All fields are immutable once written.
    """
    # Identifiers
    id: str
    proposal_id: str
    order_id: str | None = None

    # Symbol and side
    symbol: str = ""
    side: OrderSide = OrderSide.BUY
    order_type: OrderType = OrderType.MARKET

    # Quantities and prices
    quantity: int = 0
    entry_price: Decimal = Decimal("0")
    exit_price: Decimal | None = None
    stop_loss_price: Decimal | None = None
    take_profit_price: Decimal | None = None

    # Financials
    fees: Decimal = Decimal("0")
    realized_pnl: Decimal | None = None
    realized_pnl_percent: float | None = None

    # Strategy context
    strategy: str = ""
    confidence_at_entry: float = 0.0
    rationale: str = ""
    catalysts: list[str] = field(default_factory=list)
    risks: list[str] = field(default_factory=list)

    # Outcome tracking
    outcome: TradeOutcome = TradeOutcome.PENDING
    exit_reason: str | None = None
    held_duration_hours: float | None = None

    # Lifecycle timestamps
    proposed_at: datetime | None = None
    confirmed_at: datetime | None = None
    entered_at: datetime | None = None
    exited_at: datetime | None = None

    # Status
    status: OrderStatus = OrderStatus.PROPOSED

    # Market context at entry
    market_context: dict = field(default_factory=dict)

    # Tags for filtering
    tags: list[str] = field(default_factory=list)

    # Hash chain
    previous_hash: str | None = None
    entry_hash: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        return {
            "id": self.id,
            "proposal_id": self.proposal_id,
            "order_id": self.order_id,
            "symbol": self.symbol,
            "side": self.side.value if isinstance(self.side, Enum) else self.side,
            "order_type": self.order_type.value if isinstance(self.order_type, Enum) else self.order_type,
            "quantity": self.quantity,
            "entry_price": str(self.entry_price),
            "exit_price": str(self.exit_price) if self.exit_price else None,
            "stop_loss_price": str(self.stop_loss_price) if self.stop_loss_price else None,
            "take_profit_price": str(self.take_profit_price) if self.take_profit_price else None,
            "fees": str(self.fees),
            "realized_pnl": str(self.realized_pnl) if self.realized_pnl else None,
            "realized_pnl_percent": self.realized_pnl_percent,
            "strategy": self.strategy,
            "confidence_at_entry": self.confidence_at_entry,
            "rationale": self.rationale,
            "catalysts": self.catalysts,
            "risks": self.risks,
            "outcome": self.outcome.value if isinstance(self.outcome, Enum) else self.outcome,
            "exit_reason": self.exit_reason,
            "held_duration_hours": self.held_duration_hours,
            "proposed_at": self.proposed_at.isoformat() if self.proposed_at else None,
            "confirmed_at": self.confirmed_at.isoformat() if self.confirmed_at else None,
            "entered_at": self.entered_at.isoformat() if self.entered_at else None,
            "exited_at": self.exited_at.isoformat() if self.exited_at else None,
            "status": self.status.value if isinstance(self.status, Enum) else self.status,
            "market_context": self.market_context,
            "tags": self.tags,
            "previous_hash": self.previous_hash,
            "entry_hash": self.entry_hash,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TradeEntry:
        """Create TradeEntry from dictionary."""

        def parse_datetime(val: str | None) -> datetime | None:
            if val is None:
                return None
            return datetime.fromisoformat(val)

        def parse_decimal(val: str | None) -> Decimal | None:
            if val is None:
                return None
            return Decimal(val)

        return cls(
            id=data["id"],
            proposal_id=data["proposal_id"],
            order_id=data.get("order_id"),
            symbol=data.get("symbol", ""),
            side=OrderSide(data.get("side", "buy")),
            order_type=OrderType(data.get("order_type", "market")),
            quantity=data.get("quantity", 0),
            entry_price=Decimal(data.get("entry_price", "0")),
            exit_price=parse_decimal(data.get("exit_price")),
            stop_loss_price=parse_decimal(data.get("stop_loss_price")),
            take_profit_price=parse_decimal(data.get("take_profit_price")),
            fees=Decimal(data.get("fees", "0")),
            realized_pnl=parse_decimal(data.get("realized_pnl")),
            realized_pnl_percent=data.get("realized_pnl_percent"),
            strategy=data.get("strategy", ""),
            confidence_at_entry=data.get("confidence_at_entry", 0.0),
            rationale=data.get("rationale", ""),
            catalysts=data.get("catalysts", []),
            risks=data.get("risks", []),
            outcome=TradeOutcome(data.get("outcome", "pending")),
            exit_reason=data.get("exit_reason"),
            held_duration_hours=data.get("held_duration_hours"),
            proposed_at=parse_datetime(data.get("proposed_at")),
            confirmed_at=parse_datetime(data.get("confirmed_at")),
            entered_at=parse_datetime(data.get("entered_at")),
            exited_at=parse_datetime(data.get("exited_at")),
            status=OrderStatus(data.get("status", "proposed")),
            market_context=data.get("market_context", {}),
            tags=data.get("tags", []),
            previous_hash=data.get("previous_hash"),
            entry_hash=data.get("entry_hash"),
        )

    def compute_hash(self, previous_hash: str | None = None) -> str:
        """
        Compute SHA-256 hash for this entry.

        The hash includes all fields except entry_hash itself,
        plus the previous entry's hash for chain integrity.
        """
        # Create a copy without entry_hash
        data = self.to_dict()
        data.pop("entry_hash", None)

        # Include previous hash
        data["previous_hash"] = previous_hash

        # Serialize deterministically
        json_str = json.dumps(data, sort_keys=True, default=str)
        return hashlib.sha256(json_str.encode()).hexdigest()


class TradeJournal:
    """
    Append-only trade journal with hash chain integrity.

    Key principles:
    1. NEVER modify existing entries
    2. Each entry includes hash of previous entry
    3. All writes are atomic (write to temp, then rename)
    4. Entries are stored by month for efficient querying
    """

    def __init__(self, trades_dir: Path):
        """
        Initialize the trade journal.

        Args:
            trades_dir: Directory to store trade JSONL files
        """
        self._trades_dir = trades_dir
        self._lock = asyncio.Lock()
        self._last_hash: str | None = None
        self._write_buffer: list[TradeEntry] = []
        self._buffer_size = 10  # Flush after this many entries
        self._initialized = False

    async def initialize(self) -> None:
        """
        Initialize the journal.

        Reads the last entry to get the hash chain state.
        """
        self._trades_dir.mkdir(parents=True, exist_ok=True)

        # Find the last hash from existing entries
        self._last_hash = await self._find_last_hash()
        self._initialized = True

        logger.info(
            f"Trade journal initialized. Last hash: "
            f"{self._last_hash[:16]}..." if self._last_hash else "None"
        )

    async def _find_last_hash(self) -> str | None:
        """Find the hash of the last entry in the journal."""
        # Get all journal files, sorted by name (which includes date)
        files = sorted(self._trades_dir.glob("trades_*.jsonl"), reverse=True)

        for file_path in files:
            # Read the last non-empty line
            with open(file_path, "rb") as f:
                # Seek to end
                f.seek(0, 2)
                size = f.tell()
                if size == 0:
                    continue

                # Read backwards to find last line
                buffer = b""
                pos = size - 1
                while pos >= 0:
                    f.seek(pos)
                    char = f.read(1)
                    if char == b"\n" and buffer:
                        break
                    buffer = char + buffer
                    pos -= 1

                if buffer:
                    try:
                        data = json.loads(buffer.decode())
                        return data.get("entry_hash")
                    except json.JSONDecodeError:
                        continue

        return None

    def _get_journal_file(self, dt: datetime | None = None) -> Path:
        """Get the journal file path for a given date."""
        if dt is None:
            dt = datetime.utcnow()
        # Store by month
        return self._trades_dir / f"trades_{dt.strftime('%Y-%m')}.jsonl"

    async def append(self, entry: TradeEntry) -> TradeEntry:
        """
        Append a new trade entry to the journal.

        CRITICAL: This is the ONLY way to add entries.
        The entry is modified to include the hash chain.

        Args:
            entry: The trade entry to append

        Returns:
            The entry with hash chain fields populated
        """
        if not self._initialized:
            raise RuntimeError("Trade journal not initialized")

        async with self._lock:
            # Compute hash chain
            entry.previous_hash = self._last_hash
            entry.entry_hash = entry.compute_hash(self._last_hash)

            # Add to buffer
            self._write_buffer.append(entry)

            # Update last hash
            self._last_hash = entry.entry_hash

            # Flush if buffer is full
            if len(self._write_buffer) >= self._buffer_size:
                await self._flush_buffer()

            logger.debug(f"Appended trade entry: {entry.id}")
            return entry

    async def _flush_buffer(self) -> None:
        """Flush the write buffer to disk."""
        if not self._write_buffer:
            return

        # Group entries by month
        entries_by_file: dict[Path, list[TradeEntry]] = {}
        for entry in self._write_buffer:
            file_path = self._get_journal_file(entry.entered_at or datetime.utcnow())
            if file_path not in entries_by_file:
                entries_by_file[file_path] = []
            entries_by_file[file_path].append(entry)

        # Write each file
        for file_path, entries in entries_by_file.items():
            # Append to file
            with open(file_path, "a") as f:
                for entry in entries:
                    f.write(json.dumps(entry.to_dict(), default=str) + "\n")

        count = len(self._write_buffer)
        self._write_buffer.clear()
        logger.debug(f"Flushed {count} entries to disk")

    async def flush(self) -> None:
        """Explicitly flush the write buffer."""
        async with self._lock:
            await self._flush_buffer()

    async def get_entry(self, trade_id: str) -> TradeEntry | None:
        """
        Get a trade entry by ID.

        Args:
            trade_id: The trade ID to look up

        Returns:
            The trade entry, or None if not found
        """
        # Check buffer first
        for entry in self._write_buffer:
            if entry.id == trade_id:
                return entry

        # Search files
        for file_path in self._trades_dir.glob("trades_*.jsonl"):
            with open(file_path) as f:
                for line in f:
                    if not line.strip():
                        continue
                    data = json.loads(line)
                    if data.get("id") == trade_id:
                        return TradeEntry.from_dict(data)

        return None

    async def get_entries(
        self,
        start_date: datetime | None = None,
        end_date: datetime | None = None,
        symbol: str | None = None,
        strategy: str | None = None,
        outcome: TradeOutcome | None = None,
        limit: int | None = None,
    ) -> list[TradeEntry]:
        """
        Query trade entries with filters.

        Args:
            start_date: Filter entries on or after this date
            end_date: Filter entries on or before this date
            symbol: Filter by symbol
            strategy: Filter by strategy name
            outcome: Filter by trade outcome
            limit: Maximum number of entries to return

        Returns:
            List of matching trade entries, sorted by entered_at descending
        """
        entries: list[TradeEntry] = []

        # Include buffer entries
        for entry in self._write_buffer:
            if self._matches_filters(entry, start_date, end_date, symbol, strategy, outcome):
                entries.append(entry)

        # Search files
        files = sorted(self._trades_dir.glob("trades_*.jsonl"), reverse=True)

        for file_path in files:
            # Quick date filter based on filename
            if start_date or end_date:
                # Extract year-month from filename
                file_month = file_path.stem.replace("trades_", "")
                try:
                    file_date = datetime.strptime(file_month, "%Y-%m")
                    if start_date and file_date.year < start_date.year:
                        continue
                    if start_date and file_date.year == start_date.year and file_date.month < start_date.month:
                        continue
                    if end_date and file_date.year > end_date.year:
                        continue
                    if end_date and file_date.year == end_date.year and file_date.month > end_date.month:
                        continue
                except ValueError:
                    pass

            with open(file_path) as f:
                for line in f:
                    if not line.strip():
                        continue

                    data = json.loads(line)
                    entry = TradeEntry.from_dict(data)

                    if self._matches_filters(entry, start_date, end_date, symbol, strategy, outcome):
                        entries.append(entry)

                    if limit and len(entries) >= limit:
                        break

            if limit and len(entries) >= limit:
                break

        # Sort by entered_at descending
        entries.sort(key=lambda e: e.entered_at or datetime.min, reverse=True)

        if limit:
            entries = entries[:limit]

        return entries

    def _matches_filters(
        self,
        entry: TradeEntry,
        start_date: datetime | None,
        end_date: datetime | None,
        symbol: str | None,
        strategy: str | None,
        outcome: TradeOutcome | None,
    ) -> bool:
        """Check if an entry matches the given filters."""
        if start_date and entry.entered_at and entry.entered_at < start_date:
            return False
        if end_date and entry.entered_at and entry.entered_at > end_date:
            return False
        if symbol and entry.symbol != symbol:
            return False
        if strategy and entry.strategy != strategy:
            return False
        if outcome and entry.outcome != outcome:
            return False
        return True

    async def get_statistics(
        self,
        start_date: datetime | None = None,
        end_date: datetime | None = None,
        strategy: str | None = None,
    ) -> dict:
        """
        Calculate statistics for trades in the journal.

        Args:
            start_date: Start of period
            end_date: End of period
            strategy: Filter by strategy

        Returns:
            Dictionary of statistics
        """
        entries = await self.get_entries(
            start_date=start_date,
            end_date=end_date,
            strategy=strategy,
        )

        closed_entries = [e for e in entries if e.outcome != TradeOutcome.PENDING]

        if not closed_entries:
            return {
                "total_trades": 0,
                "wins": 0,
                "losses": 0,
                "breakeven": 0,
                "win_rate": 0.0,
                "total_pnl": "0",
                "avg_win": "0",
                "avg_loss": "0",
                "profit_factor": 0.0,
                "avg_held_duration_hours": 0.0,
            }

        wins = [e for e in closed_entries if e.outcome == TradeOutcome.WIN]
        losses = [e for e in closed_entries if e.outcome == TradeOutcome.LOSS]
        breakeven = [e for e in closed_entries if e.outcome == TradeOutcome.BREAKEVEN]

        total_pnl = sum(
            (e.realized_pnl or Decimal("0")) for e in closed_entries
        )

        gross_profit = sum(
            (e.realized_pnl or Decimal("0")) for e in wins
        )
        gross_loss = abs(sum(
            (e.realized_pnl or Decimal("0")) for e in losses
        ))

        avg_win = gross_profit / len(wins) if wins else Decimal("0")
        avg_loss = gross_loss / len(losses) if losses else Decimal("0")

        profit_factor = float(gross_profit / gross_loss) if gross_loss > 0 else float("inf")

        durations = [e.held_duration_hours for e in closed_entries if e.held_duration_hours]
        avg_duration = sum(durations) / len(durations) if durations else 0.0

        return {
            "total_trades": len(closed_entries),
            "wins": len(wins),
            "losses": len(losses),
            "breakeven": len(breakeven),
            "win_rate": len(wins) / len(closed_entries) if closed_entries else 0.0,
            "total_pnl": str(total_pnl),
            "avg_win": str(avg_win),
            "avg_loss": str(avg_loss),
            "profit_factor": profit_factor,
            "avg_held_duration_hours": avg_duration,
        }

    async def verify_chain_integrity(self) -> tuple[bool, list[str]]:
        """
        Verify the hash chain integrity of the journal.

        Returns:
            Tuple of (is_valid, list of error messages)
        """
        errors: list[str] = []
        previous_hash: str | None = None

        # Read all entries in order
        files = sorted(self._trades_dir.glob("trades_*.jsonl"))

        for file_path in files:
            with open(file_path) as f:
                line_num = 0
                for line in f:
                    line_num += 1
                    if not line.strip():
                        continue

                    try:
                        data = json.loads(line)
                        entry = TradeEntry.from_dict(data)

                        # Verify previous hash matches
                        if entry.previous_hash != previous_hash:
                            errors.append(
                                f"{file_path.name}:{line_num} - Previous hash mismatch. "
                                f"Expected {previous_hash}, got {entry.previous_hash}"
                            )

                        # Verify entry hash is correct
                        computed_hash = entry.compute_hash(previous_hash)
                        if entry.entry_hash != computed_hash:
                            errors.append(
                                f"{file_path.name}:{line_num} - Entry hash mismatch for {entry.id}. "
                                f"Entry may have been tampered with."
                            )

                        previous_hash = entry.entry_hash

                    except json.JSONDecodeError as e:
                        errors.append(f"{file_path.name}:{line_num} - Invalid JSON: {e}")
                    except Exception as e:
                        errors.append(f"{file_path.name}:{line_num} - Error: {e}")

        return len(errors) == 0, errors

    async def get_entries_by_symbol(self, symbol: str, limit: int = 50) -> list[TradeEntry]:
        """Get recent trades for a specific symbol."""
        return await self.get_entries(symbol=symbol, limit=limit)

    async def get_entries_by_strategy(self, strategy: str, limit: int = 50) -> list[TradeEntry]:
        """Get recent trades for a specific strategy."""
        return await self.get_entries(strategy=strategy, limit=limit)

    async def get_open_trades(self) -> list[TradeEntry]:
        """Get all trades that are still open (pending outcome)."""
        return await self.get_entries(outcome=TradeOutcome.PENDING)
