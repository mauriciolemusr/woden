"""
Woden Trading Assistant - Memory System Unit Tests

Tests for the memory system in backend/memory/
"""

import pytest
import asyncio
import json
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

from backend.models.enums import OrderSide, OrderType, OrderStatus
from backend.memory.journal import TradeJournal, TradeEntry, TradeOutcome
from backend.memory.manager import MemoryManager, create_memory_manager, reset_memory_manager


class TestTradeEntry:
    """Tests for TradeEntry dataclass."""

    def test_create_trade_entry(self):
        """Test creating a trade entry."""
        entry = TradeEntry(
            id="trade_001",
            proposal_id="prop_001",
            symbol="AAPL",
            side=OrderSide.BUY,
            quantity=100,
            entry_price=Decimal("150.00"),
        )
        assert entry.id == "trade_001"
        assert entry.symbol == "AAPL"
        assert entry.quantity == 100

    def test_to_dict(self):
        """Test converting entry to dictionary."""
        entry = TradeEntry(
            id="trade_001",
            proposal_id="prop_001",
            symbol="AAPL",
            side=OrderSide.BUY,
            quantity=100,
            entry_price=Decimal("150.00"),
            strategy="momentum",
            confidence_at_entry=0.78,
        )
        data = entry.to_dict()

        assert data["id"] == "trade_001"
        assert data["symbol"] == "AAPL"
        assert data["side"] == "buy"
        assert data["entry_price"] == "150.00"

    def test_from_dict(self):
        """Test creating entry from dictionary."""
        data = {
            "id": "trade_001",
            "proposal_id": "prop_001",
            "symbol": "NVDA",
            "side": "sell",
            "order_type": "limit",
            "quantity": 50,
            "entry_price": "890.50",
            "strategy": "mean_reversion",
            "confidence_at_entry": 0.82,
        }
        entry = TradeEntry.from_dict(data)

        assert entry.id == "trade_001"
        assert entry.symbol == "NVDA"
        assert entry.side == OrderSide.SELL
        assert entry.entry_price == Decimal("890.50")

    def test_compute_hash(self):
        """Test hash computation."""
        entry = TradeEntry(
            id="trade_001",
            proposal_id="prop_001",
            symbol="AAPL",
            side=OrderSide.BUY,
            quantity=100,
            entry_price=Decimal("150.00"),
        )
        hash1 = entry.compute_hash(None)
        hash2 = entry.compute_hash("previous_hash")

        assert len(hash1) == 64  # SHA-256 hex
        assert hash1 != hash2  # Different previous hashes

    def test_hash_deterministic(self):
        """Test hash is deterministic."""
        entry = TradeEntry(
            id="trade_001",
            proposal_id="prop_001",
            symbol="AAPL",
            side=OrderSide.BUY,
            quantity=100,
            entry_price=Decimal("150.00"),
        )
        hash1 = entry.compute_hash("prev")
        hash2 = entry.compute_hash("prev")
        assert hash1 == hash2


class TestTradeJournal:
    """Tests for TradeJournal."""

    @pytest.mark.asyncio
    async def test_initialize(self, temp_memory_dir: Path):
        """Test journal initialization."""
        trades_dir = temp_memory_dir / "trades"
        trades_dir.mkdir(parents=True, exist_ok=True)

        journal = TradeJournal(trades_dir)
        await journal.initialize()

        assert journal._initialized
        assert journal._last_hash is None  # No entries yet

    @pytest.mark.asyncio
    async def test_append_entry(self, temp_memory_dir: Path):
        """Test appending an entry."""
        trades_dir = temp_memory_dir / "trades"
        trades_dir.mkdir(parents=True, exist_ok=True)

        journal = TradeJournal(trades_dir)
        await journal.initialize()

        entry = TradeEntry(
            id="trade_001",
            proposal_id="prop_001",
            symbol="AAPL",
            side=OrderSide.BUY,
            quantity=100,
            entry_price=Decimal("150.00"),
            entered_at=datetime.utcnow(),
        )

        appended = await journal.append(entry)

        assert appended.entry_hash is not None
        assert appended.previous_hash is None  # First entry

        # Flush and verify written
        await journal.flush()

    @pytest.mark.asyncio
    async def test_hash_chain(self, temp_memory_dir: Path):
        """Test hash chain integrity."""
        trades_dir = temp_memory_dir / "trades"
        trades_dir.mkdir(parents=True, exist_ok=True)

        journal = TradeJournal(trades_dir)
        await journal.initialize()

        # Add multiple entries
        entry1 = TradeEntry(
            id="trade_001",
            proposal_id="prop_001",
            symbol="AAPL",
            side=OrderSide.BUY,
            quantity=100,
            entry_price=Decimal("150.00"),
            entered_at=datetime.utcnow(),
        )
        entry2 = TradeEntry(
            id="trade_002",
            proposal_id="prop_002",
            symbol="NVDA",
            side=OrderSide.BUY,
            quantity=50,
            entry_price=Decimal("890.00"),
            entered_at=datetime.utcnow(),
        )

        appended1 = await journal.append(entry1)
        appended2 = await journal.append(entry2)

        # Second entry should reference first
        assert appended2.previous_hash == appended1.entry_hash

        await journal.flush()

    @pytest.mark.asyncio
    async def test_get_entry(self, temp_memory_dir: Path):
        """Test getting an entry by ID."""
        trades_dir = temp_memory_dir / "trades"
        trades_dir.mkdir(parents=True, exist_ok=True)

        journal = TradeJournal(trades_dir)
        await journal.initialize()

        entry = TradeEntry(
            id="trade_001",
            proposal_id="prop_001",
            symbol="AAPL",
            side=OrderSide.BUY,
            quantity=100,
            entry_price=Decimal("150.00"),
            entered_at=datetime.utcnow(),
        )
        await journal.append(entry)
        await journal.flush()

        # Get from disk
        retrieved = await journal.get_entry("trade_001")
        assert retrieved is not None
        assert retrieved.id == "trade_001"
        assert retrieved.symbol == "AAPL"

    @pytest.mark.asyncio
    async def test_get_entries_with_filters(self, temp_memory_dir: Path):
        """Test getting entries with filters."""
        trades_dir = temp_memory_dir / "trades"
        trades_dir.mkdir(parents=True, exist_ok=True)

        journal = TradeJournal(trades_dir)
        await journal.initialize()

        # Add entries
        now = datetime.utcnow()
        for i in range(5):
            entry = TradeEntry(
                id=f"trade_{i:03d}",
                proposal_id=f"prop_{i:03d}",
                symbol="AAPL" if i % 2 == 0 else "NVDA",
                side=OrderSide.BUY,
                quantity=100,
                entry_price=Decimal("150.00"),
                strategy="momentum" if i < 3 else "mean_reversion",
                entered_at=now - timedelta(days=i),
            )
            await journal.append(entry)
        await journal.flush()

        # Filter by symbol
        aapl_entries = await journal.get_entries(symbol="AAPL")
        assert len(aapl_entries) == 3  # 0, 2, 4

        # Filter by strategy
        momentum_entries = await journal.get_entries(strategy="momentum")
        assert len(momentum_entries) == 3

        # Limit results
        limited = await journal.get_entries(limit=2)
        assert len(limited) == 2

    @pytest.mark.asyncio
    async def test_get_statistics(self, temp_memory_dir: Path):
        """Test statistics calculation."""
        trades_dir = temp_memory_dir / "trades"
        trades_dir.mkdir(parents=True, exist_ok=True)

        journal = TradeJournal(trades_dir)
        await journal.initialize()

        # Add winning and losing trades
        entries = [
            TradeEntry(
                id="trade_001",
                proposal_id="prop_001",
                symbol="AAPL",
                side=OrderSide.BUY,
                quantity=100,
                entry_price=Decimal("150.00"),
                exit_price=Decimal("160.00"),
                realized_pnl=Decimal("1000.00"),
                outcome=TradeOutcome.WIN,
                entered_at=datetime.utcnow(),
            ),
            TradeEntry(
                id="trade_002",
                proposal_id="prop_002",
                symbol="NVDA",
                side=OrderSide.BUY,
                quantity=50,
                entry_price=Decimal("890.00"),
                exit_price=Decimal("870.00"),
                realized_pnl=Decimal("-1000.00"),
                outcome=TradeOutcome.LOSS,
                entered_at=datetime.utcnow(),
            ),
            TradeEntry(
                id="trade_003",
                proposal_id="prop_003",
                symbol="MSFT",
                side=OrderSide.BUY,
                quantity=25,
                entry_price=Decimal("400.00"),
                exit_price=Decimal("420.00"),
                realized_pnl=Decimal("500.00"),
                outcome=TradeOutcome.WIN,
                entered_at=datetime.utcnow(),
            ),
        ]

        for entry in entries:
            await journal.append(entry)
        await journal.flush()

        stats = await journal.get_statistics()

        assert stats["total_trades"] == 3
        assert stats["wins"] == 2
        assert stats["losses"] == 1
        assert float(stats["win_rate"]) == pytest.approx(2/3, rel=0.01)

    @pytest.mark.asyncio
    async def test_verify_chain_integrity(self, temp_memory_dir: Path):
        """Test chain integrity verification."""
        trades_dir = temp_memory_dir / "trades"
        trades_dir.mkdir(parents=True, exist_ok=True)

        journal = TradeJournal(trades_dir)
        await journal.initialize()

        # Add entries
        for i in range(3):
            entry = TradeEntry(
                id=f"trade_{i:03d}",
                proposal_id=f"prop_{i:03d}",
                symbol="AAPL",
                side=OrderSide.BUY,
                quantity=100,
                entry_price=Decimal("150.00"),
                entered_at=datetime.utcnow(),
            )
            await journal.append(entry)
        await journal.flush()

        # Verify integrity
        is_valid, errors = await journal.verify_chain_integrity()
        assert is_valid
        assert len(errors) == 0


class TestMemoryManager:
    """Tests for MemoryManager."""

    @pytest.mark.asyncio
    async def test_initialize(self, temp_memory_dir: Path):
        """Test manager initialization."""
        manager = MemoryManager(memory_dir=temp_memory_dir)
        await manager.initialize()

        assert manager._initialized
        assert manager.trades_dir.exists()
        assert manager.patterns_dir.exists()
        assert manager.decisions_dir.exists()

        await manager.shutdown()

    @pytest.mark.asyncio
    async def test_log_decision(self, temp_memory_dir: Path):
        """Test logging a decision."""
        manager = MemoryManager(memory_dir=temp_memory_dir)
        await manager.initialize()

        decision_id = await manager.log_decision(
            decision_type="entry",
            description="Entered AAPL based on momentum",
            context={"symbol": "AAPL", "price": 150.00},
        )

        assert decision_id.startswith("dec_")

        # Verify file was created
        decision_files = list(manager.decisions_dir.glob("decisions_*.jsonl"))
        assert len(decision_files) == 1

        await manager.shutdown()

    @pytest.mark.asyncio
    async def test_log_reflection(self, temp_memory_dir: Path):
        """Test logging a reflection."""
        manager = MemoryManager(memory_dir=temp_memory_dir)
        await manager.initialize()

        reflection_id = await manager.log_reflection(
            reflection_type="trade_review",
            content="Reviewed recent trades, identified overtrading pattern",
            insights=["Reduce trade frequency", "Wait for better setups"],
        )

        assert reflection_id.startswith("ref_")

        await manager.shutdown()

    @pytest.mark.asyncio
    async def test_get_recent_decisions(self, temp_memory_dir: Path):
        """Test getting recent decisions."""
        manager = MemoryManager(memory_dir=temp_memory_dir)
        await manager.initialize()

        # Log several decisions
        for i in range(5):
            await manager.log_decision(
                decision_type="entry" if i % 2 == 0 else "exit",
                description=f"Decision {i}",
            )

        all_decisions = await manager.get_recent_decisions(limit=10)
        assert len(all_decisions) == 5

        entry_decisions = await manager.get_recent_decisions(
            limit=10, decision_type="entry"
        )
        assert len(entry_decisions) == 3

        await manager.shutdown()

    @pytest.mark.asyncio
    async def test_get_memory_stats(self, temp_memory_dir: Path):
        """Test getting memory statistics."""
        manager = MemoryManager(memory_dir=temp_memory_dir)
        await manager.initialize()

        # Log some data
        await manager.log_decision("entry", "Test decision")
        await manager.log_reflection("weekly", "Test reflection")

        stats = manager.get_memory_stats()

        assert stats["initialized"] is True
        assert stats["decisions_count"] == 1
        assert stats["reflections_count"] == 1

        await manager.shutdown()

    @pytest.mark.asyncio
    async def test_journal_access(self, temp_memory_dir: Path):
        """Test accessing journal through manager."""
        manager = MemoryManager(memory_dir=temp_memory_dir)
        await manager.initialize()

        journal = manager.journal
        assert journal is not None

        # Add entry through journal
        entry = TradeEntry(
            id="trade_001",
            proposal_id="prop_001",
            symbol="AAPL",
            side=OrderSide.BUY,
            quantity=100,
            entry_price=Decimal("150.00"),
            entered_at=datetime.utcnow(),
        )
        await journal.append(entry)
        await journal.flush()

        # Retrieve
        retrieved = await journal.get_entry("trade_001")
        assert retrieved is not None

        await manager.shutdown()

    @pytest.mark.asyncio
    async def test_not_initialized_error(self, temp_memory_dir: Path):
        """Test error when accessing before initialization."""
        manager = MemoryManager(memory_dir=temp_memory_dir)

        with pytest.raises(RuntimeError, match="not initialized"):
            _ = manager.journal

    @pytest.mark.asyncio
    async def test_shutdown(self, temp_memory_dir: Path):
        """Test graceful shutdown."""
        manager = MemoryManager(memory_dir=temp_memory_dir)
        await manager.initialize()

        assert manager._initialized

        await manager.shutdown()

        assert not manager._initialized


class TestMemoryManagerSingleton:
    """Tests for memory manager singleton functions."""

    @pytest.mark.asyncio
    async def test_create_and_get(self, temp_memory_dir: Path):
        """Test creating and getting singleton."""
        # Reset first
        await reset_memory_manager()

        manager = create_memory_manager(memory_dir=temp_memory_dir)
        assert manager is not None

        await manager.initialize()

        # Get should return same instance
        from backend.memory.manager import get_memory_manager
        same_manager = get_memory_manager()
        assert same_manager is manager

        await reset_memory_manager()

    @pytest.mark.asyncio
    async def test_get_before_create_raises(self):
        """Test getting singleton before creation raises error."""
        await reset_memory_manager()

        from backend.memory.manager import get_memory_manager
        with pytest.raises(RuntimeError, match="not created"):
            get_memory_manager()


class TestTradeOutcome:
    """Tests for TradeOutcome enum."""

    def test_outcome_values(self):
        """Test outcome enum values."""
        assert TradeOutcome.WIN.value == "win"
        assert TradeOutcome.LOSS.value == "loss"
        assert TradeOutcome.BREAKEVEN.value == "breakeven"
        assert TradeOutcome.PENDING.value == "pending"
