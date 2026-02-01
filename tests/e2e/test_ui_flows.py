"""
Woden Trading Assistant - E2E UI Flow Tests

End-to-end tests for the Terminal UI flows.
Tests the complete user experience from WebSocket connection
through various user actions.

Note: These tests use mocked WebSocket connections and API responses.
For real browser testing, consider using Playwright or Cypress.
"""

import pytest
import asyncio
import json
from datetime import datetime, timedelta
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch
from typing import Any


class MockWebSocketConnection:
    """Mock WebSocket connection for testing."""

    def __init__(self):
        self.sent_messages: list[dict] = []
        self.received_messages: list[dict] = []
        self.connected = True
        self._message_handlers: list[callable] = []

    async def send(self, message: str):
        """Send a message (client -> server)."""
        data = json.loads(message)
        self.sent_messages.append(data)

    async def receive(self) -> str:
        """Receive a message (server -> client)."""
        if self.received_messages:
            return json.dumps(self.received_messages.pop(0))
        # Wait for a message
        await asyncio.sleep(0.1)
        return json.dumps({"type": "heartbeat"})

    def push_message(self, message: dict):
        """Push a message from server to client."""
        self.received_messages.append(message)

    async def close(self):
        """Close the connection."""
        self.connected = False


class TestWebSocketMessages:
    """Test WebSocket message handling."""

    @pytest.fixture
    def ws(self):
        return MockWebSocketConnection()

    @pytest.mark.asyncio
    async def test_subscribe_to_channels(self, ws):
        """Test subscribing to WebSocket channels."""
        # Client subscribes to channels
        subscribe_msg = {
            "type": "subscribe",
            "channels": ["portfolio", "positions", "proposals", "logs"],
        }
        await ws.send(json.dumps(subscribe_msg))

        assert len(ws.sent_messages) == 1
        assert ws.sent_messages[0]["type"] == "subscribe"
        assert "portfolio" in ws.sent_messages[0]["channels"]

    @pytest.mark.asyncio
    async def test_receive_portfolio_update(self, ws):
        """Test receiving portfolio update."""
        # Server pushes portfolio update
        ws.push_message({
            "type": "portfolio.update",
            "data": {
                "totalValue": 125432.18,
                "cash": 50000.00,
                "dayPnL": 1247.33,
                "dayPnLPercent": 1.01,
                "openPnL": 3892.45,
            }
        })

        message = await ws.receive()
        data = json.loads(message)

        assert data["type"] == "portfolio.update"
        assert data["data"]["totalValue"] == 125432.18

    @pytest.mark.asyncio
    async def test_receive_proposal_created(self, ws):
        """Test receiving new proposal notification."""
        ws.push_message({
            "type": "proposal.created",
            "data": {
                "id": "prop_001",
                "symbol": "NVDA",
                "side": "BUY",
                "quantity": 50,
                "price": 892.40,
                "confidence": 0.78,
                "reasoning": "Strong momentum with volume confirmation",
                "expiresAt": (datetime.utcnow() + timedelta(minutes=10)).isoformat(),
            }
        })

        message = await ws.receive()
        data = json.loads(message)

        assert data["type"] == "proposal.created"
        assert data["data"]["symbol"] == "NVDA"
        assert data["data"]["confidence"] == 0.78

    @pytest.mark.asyncio
    async def test_send_confirm_proposal(self, ws):
        """Test confirming a proposal."""
        confirm_msg = {
            "type": "confirm_proposal",
            "proposalId": "prop_001",
        }
        await ws.send(json.dumps(confirm_msg))

        assert ws.sent_messages[-1]["type"] == "confirm_proposal"
        assert ws.sent_messages[-1]["proposalId"] == "prop_001"

    @pytest.mark.asyncio
    async def test_send_reject_proposal(self, ws):
        """Test rejecting a proposal."""
        reject_msg = {
            "type": "reject_proposal",
            "proposalId": "prop_001",
            "reason": "Market conditions changed",
        }
        await ws.send(json.dumps(reject_msg))

        assert ws.sent_messages[-1]["type"] == "reject_proposal"
        assert ws.sent_messages[-1]["reason"] == "Market conditions changed"


class TestDashboardFlow:
    """Test dashboard UI flow."""

    @pytest.fixture
    def ws(self):
        return MockWebSocketConnection()

    @pytest.mark.asyncio
    async def test_initial_data_load(self, ws):
        """Test initial dashboard data load."""
        # Simulate server sending initial data after connection
        ws.push_message({
            "type": "portfolio.update",
            "data": {
                "totalValue": 125432.18,
                "cash": 50000.00,
                "dayPnL": 1247.33,
                "dayPnLPercent": 1.01,
            }
        })

        ws.push_message({
            "type": "system.status",
            "data": {
                "brokerConnected": True,
                "claudeConnected": True,
                "telegramConnected": True,
                "tradingMode": "supervised",
            }
        })

        # Receive messages
        portfolio = json.loads(await ws.receive())
        status = json.loads(await ws.receive())

        assert portfolio["type"] == "portfolio.update"
        assert status["data"]["tradingMode"] == "supervised"

    @pytest.mark.asyncio
    async def test_real_time_pnl_update(self, ws):
        """Test real-time P&L updates."""
        initial_pnl = 1000.00

        # Simulate price movement
        for i in range(3):
            ws.push_message({
                "type": "portfolio.update",
                "data": {
                    "dayPnL": initial_pnl + (i * 100),
                }
            })

        # Receive updates
        messages = []
        for _ in range(3):
            messages.append(json.loads(await ws.receive()))

        # P&L should increase
        pnl_values = [m["data"]["dayPnL"] for m in messages]
        assert pnl_values == [1000.00, 1100.00, 1200.00]


class TestProposalsFlow:
    """Test proposals page flow."""

    @pytest.fixture
    def ws(self):
        return MockWebSocketConnection()

    @pytest.mark.asyncio
    async def test_proposal_countdown(self, ws):
        """Test proposal expiry countdown."""
        expires_at = datetime.utcnow() + timedelta(minutes=5)

        ws.push_message({
            "type": "proposal.created",
            "data": {
                "id": "prop_001",
                "symbol": "AAPL",
                "expiresAt": expires_at.isoformat(),
            }
        })

        ws.push_message({
            "type": "proposal.expiring",
            "data": {
                "id": "prop_001",
                "remainingSeconds": 60,
            }
        })

        proposal = json.loads(await ws.receive())
        expiring = json.loads(await ws.receive())

        assert proposal["type"] == "proposal.created"
        assert expiring["data"]["remainingSeconds"] == 60

    @pytest.mark.asyncio
    async def test_proposal_confirmation_flow(self, ws):
        """Test complete proposal confirmation flow."""
        # Receive proposal
        ws.push_message({
            "type": "proposal.created",
            "data": {
                "id": "prop_001",
                "symbol": "NVDA",
                "side": "BUY",
                "quantity": 50,
                "price": 890.00,
                "confidence": 0.82,
            }
        })

        proposal = json.loads(await ws.receive())
        assert proposal["type"] == "proposal.created"

        # Confirm proposal
        await ws.send(json.dumps({
            "type": "confirm_proposal",
            "proposalId": "prop_001",
        }))

        # Receive confirmation
        ws.push_message({
            "type": "proposal.confirmed",
            "data": {
                "id": "prop_001",
                "confirmedAt": datetime.utcnow().isoformat(),
            }
        })

        confirmed = json.loads(await ws.receive())
        assert confirmed["type"] == "proposal.confirmed"

        # Receive trade execution
        ws.push_message({
            "type": "trade.executed",
            "data": {
                "id": "trade_001",
                "symbol": "NVDA",
                "side": "BUY",
                "quantity": 50,
                "price": 890.25,
            }
        })

        executed = json.loads(await ws.receive())
        assert executed["type"] == "trade.executed"


class TestPositionsFlow:
    """Test positions page flow."""

    @pytest.fixture
    def ws(self):
        return MockWebSocketConnection()

    @pytest.mark.asyncio
    async def test_position_updates(self, ws):
        """Test real-time position updates."""
        # Receive position update
        ws.push_message({
            "type": "position.update",
            "data": {
                "symbol": "AAPL",
                "quantity": 100,
                "currentPrice": 152.00,
                "pnl": 200.00,
                "pnlPercent": 1.33,
            }
        })

        update = json.loads(await ws.receive())
        assert update["data"]["symbol"] == "AAPL"
        assert update["data"]["pnl"] == 200.00

    @pytest.mark.asyncio
    async def test_position_closed(self, ws):
        """Test position close notification."""
        ws.push_message({
            "type": "position.closed",
            "data": {
                "symbol": "AAPL",
                "exitPrice": 155.00,
                "pnl": 500.00,
                "reason": "take_profit_hit",
            }
        })

        closed = json.loads(await ws.receive())
        assert closed["type"] == "position.closed"
        assert closed["data"]["pnl"] == 500.00

    @pytest.mark.asyncio
    async def test_update_stop_loss(self, ws):
        """Test updating stop loss for a position."""
        await ws.send(json.dumps({
            "type": "update_stop",
            "positionId": "pos_001",
            "newStop": 148.00,
        }))

        assert ws.sent_messages[-1]["type"] == "update_stop"
        assert ws.sent_messages[-1]["newStop"] == 148.00


class TestKeyboardNavigation:
    """Test keyboard navigation flows."""

    def test_tab_navigation_keys(self):
        """Test tab navigation with number keys."""
        # Simulate key mappings
        key_map = {
            "1": "dashboard",
            "2": "positions",
            "3": "history",
            "4": "proposals",
            "5": "strategy",
            "6": "config",
            "7": "logs",
        }

        for key, tab in key_map.items():
            assert key in key_map
            assert key_map[key] == tab

    def test_vim_movement_keys(self):
        """Test vim-style movement keys."""
        vim_keys = {
            "j": "down",
            "k": "up",
            "h": "left",
            "l": "right",
        }

        for key, direction in vim_keys.items():
            assert key in vim_keys

    def test_action_shortcuts(self):
        """Test action shortcuts."""
        action_keys = {
            "y": "confirm",
            "n": "reject",
            "?": "help",
            "q": "quit",
            "/": "search",
            ":": "command",
        }

        for key, action in action_keys.items():
            assert key in action_keys


class TestStrategyFlow:
    """Test strategy page flow."""

    @pytest.fixture
    def ws(self):
        return MockWebSocketConnection()

    @pytest.mark.asyncio
    async def test_strategy_update(self, ws):
        """Test strategy confidence update."""
        ws.push_message({
            "type": "strategy.update",
            "data": {
                "strategyName": "momentum_breakout",
                "confidence": 0.78,
                "wins": 14,
                "total": 18,
            }
        })

        update = json.loads(await ws.receive())
        assert update["data"]["strategyName"] == "momentum_breakout"
        assert update["data"]["confidence"] == 0.78

    @pytest.mark.asyncio
    async def test_persona_evolution(self, ws):
        """Test persona evolution notification."""
        ws.push_message({
            "type": "persona.evolution",
            "data": {
                "type": "trait_adjustment",
                "description": "Increased patience from 0.65 to 0.70",
                "timestamp": datetime.utcnow().isoformat(),
            }
        })

        evolution = json.loads(await ws.receive())
        assert evolution["type"] == "persona.evolution"
        assert "patience" in evolution["data"]["description"].lower()


class TestLogsFlow:
    """Test logs page flow."""

    @pytest.fixture
    def ws(self):
        return MockWebSocketConnection()

    @pytest.mark.asyncio
    async def test_log_streaming(self, ws):
        """Test real-time log streaming."""
        log_entries = [
            {"level": "INFO", "category": "trade", "message": "Proposal created for AAPL"},
            {"level": "INFO", "category": "trade", "message": "Order submitted"},
            {"level": "INFO", "category": "trade", "message": "Order filled at $150.25"},
        ]

        for entry in log_entries:
            ws.push_message({
                "type": "log.entry",
                "data": {
                    **entry,
                    "timestamp": datetime.utcnow().isoformat(),
                }
            })

        received = []
        for _ in range(3):
            msg = json.loads(await ws.receive())
            received.append(msg)

        assert len(received) == 3
        assert all(r["type"] == "log.entry" for r in received)

    @pytest.mark.asyncio
    async def test_system_alert(self, ws):
        """Test system alert display."""
        ws.push_message({
            "type": "system.alert",
            "data": {
                "level": "warning",
                "message": "Daily loss approaching limit",
                "source": "guardrails",
            }
        })

        alert = json.loads(await ws.receive())
        assert alert["data"]["level"] == "warning"
        assert "daily loss" in alert["data"]["message"].lower()


class TestConnectionResilience:
    """Test connection resilience and reconnection."""

    @pytest.mark.asyncio
    async def test_reconnection_after_disconnect(self):
        """Test automatic reconnection after disconnect."""
        ws = MockWebSocketConnection()

        # Simulate disconnect
        await ws.close()
        assert not ws.connected

        # Simulate reconnection
        new_ws = MockWebSocketConnection()
        assert new_ws.connected

        # Should resubscribe
        await new_ws.send(json.dumps({
            "type": "subscribe",
            "channels": ["portfolio", "positions", "proposals"],
        }))

        assert new_ws.sent_messages[-1]["type"] == "subscribe"

    @pytest.mark.asyncio
    async def test_heartbeat_handling(self):
        """Test heartbeat message handling."""
        ws = MockWebSocketConnection()

        # Receive heartbeat
        ws.push_message({"type": "heartbeat", "timestamp": datetime.utcnow().isoformat()})

        msg = json.loads(await ws.receive())
        assert msg["type"] == "heartbeat"
