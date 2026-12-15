"""
Woden Trading Assistant - Test Configuration

Common fixtures and configuration for pytest.
"""

import asyncio
import tempfile
import shutil
from pathlib import Path
from datetime import datetime, timedelta
from decimal import Decimal
from typing import AsyncGenerator

import pytest
import pytest_asyncio

from backend.models.enums import (
    OrderStatus,
    OrderSide,
    OrderType,
    TradingMode,
    ConfirmationStatus,
)


# Configure pytest-asyncio
@pytest.fixture(scope="session")
def event_loop():
    """Create an instance of the default event loop for the test session."""
    loop = asyncio.get_event_loop_policy().new_event_loop()
    yield loop
    loop.close()


@pytest.fixture
def temp_dir():
    """Create a temporary directory for test files."""
    temp_path = Path(tempfile.mkdtemp(prefix="woden_test_"))
    yield temp_path
    shutil.rmtree(temp_path, ignore_errors=True)


@pytest.fixture
def temp_memory_dir(temp_dir: Path) -> Path:
    """Create a temporary .woden-memory directory."""
    memory_dir = temp_dir / ".woden-memory"
    memory_dir.mkdir(parents=True)
    return memory_dir


@pytest.fixture
def sample_trade_data():
    """Sample trade data for testing."""
    return {
        "id": "trade_001",
        "proposal_id": "prop_001",
        "symbol": "AAPL",
        "side": OrderSide.BUY,
        "order_type": OrderType.LIMIT,
        "quantity": 100,
        "entry_price": Decimal("150.00"),
        "exit_price": Decimal("155.00"),
        "stop_loss_price": Decimal("145.00"),
        "take_profit_price": Decimal("160.00"),
        "strategy": "momentum_breakout",
        "confidence_at_entry": 0.78,
        "rationale": "Strong momentum with volume confirmation",
        "catalysts": ["earnings_beat", "analyst_upgrade"],
        "risks": ["market_volatility", "sector_rotation"],
        "proposed_at": datetime.utcnow() - timedelta(hours=2),
        "confirmed_at": datetime.utcnow() - timedelta(hours=1, minutes=55),
        "entered_at": datetime.utcnow() - timedelta(hours=1, minutes=50),
    }


@pytest.fixture
def sample_proposal_data():
    """Sample proposal data for testing."""
    return {
        "proposal_id": "prop_001",
        "symbol": "NVDA",
        "side": "BUY",
        "quantity": 50,
        "price": 890.00,
        "confidence": 0.82,
        "timeout_seconds": 600,
        "channel": "whatsapp",
    }


@pytest.fixture
def sample_persona_config():
    """Sample persona configuration for testing."""
    return {
        "name": "Woden",
        "version": 1,
        "traits": {
            "risk_tolerance": 0.5,
            "patience": 0.7,
            "adaptability": 0.6,
            "confidence_threshold": 0.7,
        },
        "trading_style": {
            "preferred_timeframe": "swing",
            "max_positions": 5,
            "position_size_pct": 0.05,
            "preferred_sectors": ["tech", "healthcare"],
        },
    }


@pytest.fixture
def sample_guardrail_config():
    """Sample guardrail configuration for testing."""
    return {
        "evolution": {
            "max_confidence_change_per_cycle": 0.1,
            "min_trades_before_adjustment": 10,
            "max_rule_changes_per_week": 3,
            "max_trait_change_per_week": 0.15,
            "require_human_approval_for_major_changes": True,
            "major_change_threshold": 0.2,
        },
        "trading": {
            "max_position_size_pct": 0.35,
            "max_daily_loss": 2500,
            "max_drawdown_pct": 0.10,
            "max_concurrent_positions": 5,
            "min_confidence_to_propose": 0.65,
        },
        "persona": {
            "min_risk_tolerance": 0.2,
            "max_risk_tolerance": 0.8,
            "min_confidence_threshold": 0.5,
            "max_confidence_threshold": 0.9,
        },
    }


class MockBrokerClient:
    """Mock E*Trade broker client for testing."""

    def __init__(self):
        self.orders = {}
        self.positions = {}
        self.account_balance = Decimal("100000.00")
        self.connected = True

    async def get_quote(self, symbol: str):
        """Get mock quote."""
        quotes = {
            "AAPL": {"last": 150.00, "bid": 149.95, "ask": 150.05, "volume": 50000000},
            "NVDA": {"last": 890.00, "bid": 889.50, "ask": 890.50, "volume": 30000000},
            "MSFT": {"last": 412.00, "bid": 411.90, "ask": 412.10, "volume": 25000000},
        }
        return quotes.get(symbol, {"last": 100.00, "bid": 99.95, "ask": 100.05, "volume": 1000000})

    async def preview_order(self, **kwargs):
        """Preview an order."""
        return {
            "order_id": f"preview_{kwargs.get('symbol')}",
            "estimated_total": kwargs.get("quantity", 0) * kwargs.get("limit_price", 100),
            "commission": Decimal("0.00"),
        }

    async def place_order(self, **kwargs):
        """Place an order."""
        order_id = f"order_{len(self.orders) + 1}"
        self.orders[order_id] = {
            **kwargs,
            "order_id": order_id,
            "status": "OPEN",
            "filled_quantity": 0,
        }
        return {"order_id": order_id, "status": "OPEN"}

    async def get_order_status(self, order_id: str):
        """Get order status."""
        order = self.orders.get(order_id, {})
        return {"order_id": order_id, "status": order.get("status", "NOT_FOUND")}

    async def cancel_order(self, order_id: str):
        """Cancel an order."""
        if order_id in self.orders:
            self.orders[order_id]["status"] = "CANCELLED"
            return {"success": True}
        return {"success": False, "error": "Order not found"}

    async def get_account_balance(self):
        """Get account balance."""
        return {
            "available_cash": self.account_balance,
            "total_value": self.account_balance + sum(
                p.get("value", 0) for p in self.positions.values()
            ),
        }


@pytest.fixture
def mock_broker():
    """Create a mock broker client."""
    return MockBrokerClient()


class MockClaudeClient:
    """Mock Claude AI client for testing."""

    def __init__(self):
        self.messages = []
        self.responses = {}

    def set_response(self, prompt_contains: str, response: str):
        """Set a canned response for prompts containing a string."""
        self.responses[prompt_contains] = response

    async def analyze(self, prompt: str, **kwargs):
        """Analyze market data."""
        self.messages.append(prompt)
        for key, response in self.responses.items():
            if key in prompt:
                return {"content": response}
        return {"content": "No analysis available"}


@pytest.fixture
def mock_claude():
    """Create a mock Claude client."""
    return MockClaudeClient()


# Async fixtures for memory system
@pytest_asyncio.fixture
async def memory_manager(temp_memory_dir: Path):
    """Create a memory manager for testing."""
    from backend.memory.manager import MemoryManager

    manager = MemoryManager(memory_dir=temp_memory_dir)
    await manager.initialize()
    yield manager
    await manager.shutdown()


@pytest_asyncio.fixture
async def trade_journal(temp_memory_dir: Path):
    """Create a trade journal for testing."""
    from backend.memory.journal import TradeJournal

    trades_dir = temp_memory_dir / "trades"
    trades_dir.mkdir(parents=True, exist_ok=True)
    journal = TradeJournal(trades_dir)
    await journal.initialize()
    yield journal
    await journal.flush()


@pytest.fixture
def confirmation_flow():
    """Create a confirmation flow for testing."""
    from backend.trading.confirmation import ConfirmationFlow

    return ConfirmationFlow(timeout_seconds=60)


@pytest.fixture
def state_machine():
    """Get the state machine module."""
    from backend.trading import state_machine
    return state_machine


@pytest.fixture
def guardrails():
    """Create evolution guardrails for testing."""
    from backend.evolution.guardrails import EvolutionGuardrails, GuardrailConfig

    config = GuardrailConfig(
        max_confidence_change_per_cycle=0.1,
        min_trades_before_adjustment=10,
        max_rule_changes_per_week=3,
        max_trait_change_per_week=0.15,
        max_position_size_pct=0.35,
        max_daily_loss=2500.0,
        min_confidence_to_propose=0.65,
    )
    return EvolutionGuardrails(config)
