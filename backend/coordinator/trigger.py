"""
Woden Trading Assistant - Opportunity Triggers

This module implements the trigger system that monitors for trading opportunities
and initiates trade proposal generation when conditions are met.

Trigger types:
- Price alerts (breakouts, support/resistance)
- Indicator signals (RSI extremes, MACD crossovers)
- Scanner opportunities (from market scanner)
- Manual triggers (user-initiated analysis)
"""

import asyncio
import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from typing import Any, Callable, Coroutine, Optional
from zoneinfo import ZoneInfo

from backend.models.enums import TriggerType

logger = logging.getLogger(__name__)

ET = ZoneInfo("America/New_York")


class TriggerCondition(str, Enum):
    """Types of trigger conditions."""
    PRICE_ABOVE = "price_above"
    PRICE_BELOW = "price_below"
    PRICE_BREAKOUT = "price_breakout"
    RSI_OVERSOLD = "rsi_oversold"
    RSI_OVERBOUGHT = "rsi_overbought"
    MACD_BULLISH_CROSS = "macd_bullish_cross"
    MACD_BEARISH_CROSS = "macd_bearish_cross"
    VOLUME_SPIKE = "volume_spike"
    SCANNER_MATCH = "scanner_match"


@dataclass
class TriggerEvent:
    """Represents a triggered event."""
    id: str
    trigger_type: TriggerType
    condition: TriggerCondition
    symbol: str
    timestamp: datetime
    data: dict[str, Any] = field(default_factory=dict)
    processed: bool = False
    proposal_id: Optional[str] = None


@dataclass
class PriceAlert:
    """Configuration for a price alert trigger."""
    id: str
    symbol: str
    condition: TriggerCondition
    target_price: float
    enabled: bool = True
    created_at: datetime = field(default_factory=lambda: datetime.now(ET))
    triggered_at: Optional[datetime] = None
    one_shot: bool = True  # Disable after triggering if True


@dataclass
class IndicatorAlert:
    """Configuration for an indicator-based trigger."""
    id: str
    symbol: str
    indicator: str  # e.g., "RSI", "MACD"
    condition: TriggerCondition
    threshold: Optional[float] = None
    enabled: bool = True
    created_at: datetime = field(default_factory=lambda: datetime.now(ET))
    cooldown_minutes: int = 60  # Prevent repeated triggers
    last_triggered: Optional[datetime] = None


class BaseTrigger(ABC):
    """Base class for all trigger types."""

    @abstractmethod
    async def check(self, market_data: dict[str, Any]) -> Optional[TriggerEvent]:
        """Check if trigger conditions are met."""
        pass

    @abstractmethod
    def is_active(self) -> bool:
        """Check if the trigger is currently active."""
        pass


class PriceTrigger(BaseTrigger):
    """Trigger based on price conditions."""

    def __init__(self, alert: PriceAlert):
        self.alert = alert
        self._last_price: Optional[float] = None

    async def check(self, market_data: dict[str, Any]) -> Optional[TriggerEvent]:
        if not self.is_active():
            return None

        symbol_data = market_data.get(self.alert.symbol)
        if not symbol_data:
            return None

        current_price = symbol_data.get("last_price")
        if current_price is None:
            return None

        triggered = False
        event_data = {
            "target_price": self.alert.target_price,
            "current_price": current_price,
            "previous_price": self._last_price,
        }

        if self.alert.condition == TriggerCondition.PRICE_ABOVE:
            # Trigger when price crosses above target
            if self._last_price is not None:
                if self._last_price < self.alert.target_price <= current_price:
                    triggered = True
            elif current_price >= self.alert.target_price:
                triggered = True

        elif self.alert.condition == TriggerCondition.PRICE_BELOW:
            # Trigger when price crosses below target
            if self._last_price is not None:
                if self._last_price > self.alert.target_price >= current_price:
                    triggered = True
            elif current_price <= self.alert.target_price:
                triggered = True

        elif self.alert.condition == TriggerCondition.PRICE_BREAKOUT:
            # Trigger on significant price movement (>2% move)
            if self._last_price is not None and self._last_price > 0:
                pct_change = abs(current_price - self._last_price) / self._last_price
                if pct_change >= 0.02:
                    triggered = True
                    event_data["pct_change"] = pct_change

        self._last_price = current_price

        if triggered:
            self.alert.triggered_at = datetime.now(ET)
            if self.alert.one_shot:
                self.alert.enabled = False

            return TriggerEvent(
                id=f"price_{self.alert.id}_{datetime.now(ET).timestamp()}",
                trigger_type=TriggerType.PRICE_ALERT,
                condition=self.alert.condition,
                symbol=self.alert.symbol,
                timestamp=datetime.now(ET),
                data=event_data,
            )

        return None

    def is_active(self) -> bool:
        return self.alert.enabled


class IndicatorTrigger(BaseTrigger):
    """Trigger based on technical indicator conditions."""

    def __init__(self, alert: IndicatorAlert):
        self.alert = alert

    async def check(self, market_data: dict[str, Any]) -> Optional[TriggerEvent]:
        if not self.is_active():
            return None

        # Check cooldown
        if self.alert.last_triggered:
            cooldown_end = self.alert.last_triggered + timedelta(minutes=self.alert.cooldown_minutes)
            if datetime.now(ET) < cooldown_end:
                return None

        symbol_data = market_data.get(self.alert.symbol)
        if not symbol_data:
            return None

        indicators = symbol_data.get("indicators", {})
        triggered = False
        event_data = {"indicator": self.alert.indicator}

        if self.alert.condition == TriggerCondition.RSI_OVERSOLD:
            rsi = indicators.get("rsi")
            if rsi is not None:
                threshold = self.alert.threshold or 30.0
                if rsi <= threshold:
                    triggered = True
                    event_data["rsi"] = rsi
                    event_data["threshold"] = threshold

        elif self.alert.condition == TriggerCondition.RSI_OVERBOUGHT:
            rsi = indicators.get("rsi")
            if rsi is not None:
                threshold = self.alert.threshold or 70.0
                if rsi >= threshold:
                    triggered = True
                    event_data["rsi"] = rsi
                    event_data["threshold"] = threshold

        elif self.alert.condition == TriggerCondition.MACD_BULLISH_CROSS:
            macd = indicators.get("macd")
            macd_signal = indicators.get("macd_signal")
            macd_prev = indicators.get("macd_prev")
            macd_signal_prev = indicators.get("macd_signal_prev")

            if all(v is not None for v in [macd, macd_signal, macd_prev, macd_signal_prev]):
                # Bullish cross: MACD crosses above signal line
                if macd_prev < macd_signal_prev and macd > macd_signal:
                    triggered = True
                    event_data["macd"] = macd
                    event_data["macd_signal"] = macd_signal

        elif self.alert.condition == TriggerCondition.MACD_BEARISH_CROSS:
            macd = indicators.get("macd")
            macd_signal = indicators.get("macd_signal")
            macd_prev = indicators.get("macd_prev")
            macd_signal_prev = indicators.get("macd_signal_prev")

            if all(v is not None for v in [macd, macd_signal, macd_prev, macd_signal_prev]):
                # Bearish cross: MACD crosses below signal line
                if macd_prev > macd_signal_prev and macd < macd_signal:
                    triggered = True
                    event_data["macd"] = macd
                    event_data["macd_signal"] = macd_signal

        elif self.alert.condition == TriggerCondition.VOLUME_SPIKE:
            volume = symbol_data.get("volume")
            avg_volume = symbol_data.get("avg_volume")
            if volume is not None and avg_volume is not None and avg_volume > 0:
                volume_ratio = volume / avg_volume
                threshold = self.alert.threshold or 2.0
                if volume_ratio >= threshold:
                    triggered = True
                    event_data["volume"] = volume
                    event_data["avg_volume"] = avg_volume
                    event_data["volume_ratio"] = volume_ratio

        if triggered:
            self.alert.last_triggered = datetime.now(ET)

            return TriggerEvent(
                id=f"indicator_{self.alert.id}_{datetime.now(ET).timestamp()}",
                trigger_type=TriggerType.INDICATOR,
                condition=self.alert.condition,
                symbol=self.alert.symbol,
                timestamp=datetime.now(ET),
                data=event_data,
            )

        return None

    def is_active(self) -> bool:
        return self.alert.enabled


class TriggerManager:
    """
    Manages all trigger types and coordinates opportunity detection.

    This class monitors market data for trigger conditions and invokes
    the appropriate handlers when opportunities are detected.
    """

    def __init__(self):
        self._price_triggers: dict[str, PriceTrigger] = {}
        self._indicator_triggers: dict[str, IndicatorTrigger] = {}
        self._pending_events: list[TriggerEvent] = []
        self._processed_events: list[TriggerEvent] = []
        self._running = False
        self._check_interval = 5.0  # seconds

        # Callback for when triggers fire
        self._on_trigger: Optional[Callable[[TriggerEvent], Coroutine[Any, Any, None]]] = None

        # Market data provider callback
        self._get_market_data: Optional[Callable[[], Coroutine[Any, Any, dict[str, Any]]]] = None

    def set_trigger_handler(
        self, handler: Callable[[TriggerEvent], Coroutine[Any, Any, None]]
    ) -> None:
        """Set the callback for when triggers fire."""
        self._on_trigger = handler

    def set_market_data_provider(
        self, provider: Callable[[], Coroutine[Any, Any, dict[str, Any]]]
    ) -> None:
        """Set the market data provider callback."""
        self._get_market_data = provider

    def add_price_alert(self, alert: PriceAlert) -> str:
        """Add a price alert trigger."""
        trigger = PriceTrigger(alert)
        self._price_triggers[alert.id] = trigger
        logger.info(f"Added price alert: {alert.symbol} {alert.condition.value} @ {alert.target_price}")
        return alert.id

    def remove_price_alert(self, alert_id: str) -> bool:
        """Remove a price alert trigger."""
        if alert_id in self._price_triggers:
            del self._price_triggers[alert_id]
            logger.info(f"Removed price alert: {alert_id}")
            return True
        return False

    def add_indicator_alert(self, alert: IndicatorAlert) -> str:
        """Add an indicator alert trigger."""
        trigger = IndicatorTrigger(alert)
        self._indicator_triggers[alert.id] = trigger
        logger.info(f"Added indicator alert: {alert.symbol} {alert.condition.value}")
        return alert.id

    def remove_indicator_alert(self, alert_id: str) -> bool:
        """Remove an indicator alert trigger."""
        if alert_id in self._indicator_triggers:
            del self._indicator_triggers[alert_id]
            logger.info(f"Removed indicator alert: {alert_id}")
            return True
        return False

    def get_active_triggers(self) -> dict[str, list[dict[str, Any]]]:
        """Get a summary of all active triggers."""
        return {
            "price_alerts": [
                {
                    "id": t.alert.id,
                    "symbol": t.alert.symbol,
                    "condition": t.alert.condition.value,
                    "target_price": t.alert.target_price,
                    "enabled": t.alert.enabled,
                }
                for t in self._price_triggers.values()
            ],
            "indicator_alerts": [
                {
                    "id": t.alert.id,
                    "symbol": t.alert.symbol,
                    "indicator": t.alert.indicator,
                    "condition": t.alert.condition.value,
                    "enabled": t.alert.enabled,
                }
                for t in self._indicator_triggers.values()
            ],
        }

    def get_pending_events(self) -> list[TriggerEvent]:
        """Get all pending (unprocessed) trigger events."""
        return [e for e in self._pending_events if not e.processed]

    def mark_event_processed(self, event_id: str, proposal_id: Optional[str] = None) -> bool:
        """Mark a trigger event as processed."""
        for event in self._pending_events:
            if event.id == event_id:
                event.processed = True
                event.proposal_id = proposal_id
                self._processed_events.append(event)
                self._pending_events.remove(event)
                return True
        return False

    async def check_all_triggers(self) -> list[TriggerEvent]:
        """Check all triggers against current market data."""
        if self._get_market_data is None:
            logger.warning("No market data provider configured")
            return []

        try:
            market_data = await self._get_market_data()
        except Exception as e:
            logger.error(f"Failed to get market data: {e}")
            return []

        events: list[TriggerEvent] = []

        # Check price triggers
        for trigger in self._price_triggers.values():
            try:
                event = await trigger.check(market_data)
                if event:
                    events.append(event)
                    self._pending_events.append(event)
                    logger.info(f"Price trigger fired: {event.symbol} - {event.condition.value}")
            except Exception as e:
                logger.error(f"Error checking price trigger: {e}")

        # Check indicator triggers
        for trigger in self._indicator_triggers.values():
            try:
                event = await trigger.check(market_data)
                if event:
                    events.append(event)
                    self._pending_events.append(event)
                    logger.info(f"Indicator trigger fired: {event.symbol} - {event.condition.value}")
            except Exception as e:
                logger.error(f"Error checking indicator trigger: {e}")

        # Invoke handler for each event
        if self._on_trigger:
            for event in events:
                try:
                    await self._on_trigger(event)
                except Exception as e:
                    logger.error(f"Error in trigger handler: {e}")

        return events

    async def _monitoring_loop(self) -> None:
        """Background loop for monitoring triggers."""
        while self._running:
            try:
                await self.check_all_triggers()
            except Exception as e:
                logger.error(f"Error in trigger monitoring loop: {e}")

            await asyncio.sleep(self._check_interval)

    async def start(self, check_interval: float = 5.0) -> None:
        """Start the trigger monitoring loop."""
        if self._running:
            logger.warning("Trigger manager already running")
            return

        self._check_interval = check_interval
        self._running = True
        logger.info(f"Starting trigger manager (check interval: {check_interval}s)")

        # Start monitoring in background
        asyncio.create_task(self._monitoring_loop())

    async def stop(self) -> None:
        """Stop the trigger monitoring loop."""
        if not self._running:
            return

        logger.info("Stopping trigger manager...")
        self._running = False

    async def trigger_manual_analysis(self, symbol: str) -> TriggerEvent:
        """Create a manual trigger event for a specific symbol."""
        event = TriggerEvent(
            id=f"manual_{symbol}_{datetime.now(ET).timestamp()}",
            trigger_type=TriggerType.MANUAL,
            condition=TriggerCondition.SCANNER_MATCH,  # Using scanner_match as generic
            symbol=symbol,
            timestamp=datetime.now(ET),
            data={"source": "manual", "requested_by": "user"},
        )

        self._pending_events.append(event)
        logger.info(f"Manual analysis triggered for {symbol}")

        if self._on_trigger:
            try:
                await self._on_trigger(event)
            except Exception as e:
                logger.error(f"Error in trigger handler for manual analysis: {e}")

        return event

    async def process_scanner_opportunities(
        self, opportunities: list[dict[str, Any]]
    ) -> list[TriggerEvent]:
        """Process opportunities from the market scanner."""
        events: list[TriggerEvent] = []

        for opp in opportunities:
            symbol = opp.get("symbol")
            if not symbol:
                continue

            event = TriggerEvent(
                id=f"scanner_{symbol}_{datetime.now(ET).timestamp()}",
                trigger_type=TriggerType.SCANNER,
                condition=TriggerCondition.SCANNER_MATCH,
                symbol=symbol,
                timestamp=datetime.now(ET),
                data=opp,
            )

            events.append(event)
            self._pending_events.append(event)
            logger.info(f"Scanner opportunity: {symbol}")

            if self._on_trigger:
                try:
                    await self._on_trigger(event)
                except Exception as e:
                    logger.error(f"Error in trigger handler for scanner opportunity: {e}")

        return events

    @property
    def is_running(self) -> bool:
        """Check if the trigger manager is running."""
        return self._running


# Global trigger manager instance
_trigger_manager: Optional[TriggerManager] = None


def get_trigger_manager() -> TriggerManager:
    """Get or create the global trigger manager instance."""
    global _trigger_manager
    if _trigger_manager is None:
        _trigger_manager = TriggerManager()
    return _trigger_manager


async def shutdown_trigger_manager() -> None:
    """Shutdown the global trigger manager."""
    global _trigger_manager
    if _trigger_manager is not None:
        await _trigger_manager.stop()
        _trigger_manager = None
