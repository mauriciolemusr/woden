"""
Woden Trading Assistant - Market Data Models

Pydantic models for quotes, watchlists, indicators, and market data.
"""

from datetime import datetime
from decimal import Decimal
from typing import Optional

from pydantic import BaseModel, Field, ConfigDict

from .enums import (
    AssetClass,
    IndicatorType,
    MarketSession,
    ScannerSignal,
    SignalStrength,
)


class Quote(BaseModel):
    """Real-time quote data for a symbol."""

    model_config = ConfigDict(frozen=True)

    symbol: str = Field(..., description="Ticker symbol")
    last_price: Decimal = Field(..., description="Last trade price")
    bid: Optional[Decimal] = Field(None, description="Current bid price")
    ask: Optional[Decimal] = Field(None, description="Current ask price")
    bid_size: Optional[int] = Field(None, description="Bid size in shares")
    ask_size: Optional[int] = Field(None, description="Ask size in shares")
    volume: int = Field(0, description="Trading volume")
    avg_volume: Optional[int] = Field(None, description="Average daily volume")
    high: Optional[Decimal] = Field(None, description="Day high")
    low: Optional[Decimal] = Field(None, description="Day low")
    open: Optional[Decimal] = Field(None, description="Day open price")
    previous_close: Optional[Decimal] = Field(None, description="Previous close")
    change: Optional[Decimal] = Field(None, description="Price change")
    change_percent: Optional[Decimal] = Field(None, description="Percentage change")
    week_52_high: Optional[Decimal] = Field(None, description="52-week high")
    week_52_low: Optional[Decimal] = Field(None, description="52-week low")
    market_cap: Optional[Decimal] = Field(None, description="Market capitalization")
    pe_ratio: Optional[Decimal] = Field(None, description="P/E ratio")
    eps: Optional[Decimal] = Field(None, description="Earnings per share")
    dividend_yield: Optional[Decimal] = Field(None, description="Dividend yield")
    timestamp: datetime = Field(
        default_factory=datetime.utcnow, description="Quote timestamp"
    )
    asset_class: AssetClass = Field(
        default=AssetClass.EQUITY, description="Asset class"
    )

    @property
    def spread(self) -> Optional[Decimal]:
        """Calculate bid-ask spread."""
        if self.bid is not None and self.ask is not None:
            return self.ask - self.bid
        return None

    @property
    def spread_percent(self) -> Optional[Decimal]:
        """Calculate bid-ask spread as percentage."""
        if self.spread is not None and self.last_price > 0:
            return (self.spread / self.last_price) * 100
        return None


class WatchlistItem(BaseModel):
    """A symbol on a watchlist."""

    model_config = ConfigDict(frozen=True)

    symbol: str = Field(..., description="Ticker symbol")
    added_at: datetime = Field(
        default_factory=datetime.utcnow, description="When added to watchlist"
    )
    notes: Optional[str] = Field(None, description="User notes")
    alert_price_above: Optional[Decimal] = Field(
        None, description="Alert when price goes above"
    )
    alert_price_below: Optional[Decimal] = Field(
        None, description="Alert when price goes below"
    )
    priority: int = Field(default=0, description="Priority level (higher = more important)")


class Watchlist(BaseModel):
    """A collection of symbols to watch."""

    model_config = ConfigDict(validate_assignment=True)

    id: str = Field(..., description="Watchlist ID")
    name: str = Field(..., description="Watchlist name")
    description: Optional[str] = Field(None, description="Watchlist description")
    items: list[WatchlistItem] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)
    is_default: bool = Field(default=False)

    @property
    def symbols(self) -> list[str]:
        """Get list of symbols in the watchlist."""
        return [item.symbol for item in self.items]

    def add_symbol(self, symbol: str, notes: Optional[str] = None) -> "Watchlist":
        """Add a symbol to the watchlist."""
        if symbol.upper() not in self.symbols:
            new_item = WatchlistItem(symbol=symbol.upper(), notes=notes)
            return self.model_copy(
                update={
                    "items": self.items + [new_item],
                    "updated_at": datetime.utcnow(),
                }
            )
        return self

    def remove_symbol(self, symbol: str) -> "Watchlist":
        """Remove a symbol from the watchlist."""
        symbol_upper = symbol.upper()
        return self.model_copy(
            update={
                "items": [i for i in self.items if i.symbol != symbol_upper],
                "updated_at": datetime.utcnow(),
            }
        )


class IndicatorValue(BaseModel):
    """A single indicator value at a point in time."""

    model_config = ConfigDict(frozen=True)

    indicator_type: IndicatorType
    value: Decimal
    timestamp: datetime = Field(default_factory=datetime.utcnow)
    signal: Optional[SignalStrength] = None
    metadata: dict = Field(default_factory=dict)


class RSIIndicator(BaseModel):
    """RSI (Relative Strength Index) indicator data."""

    model_config = ConfigDict(frozen=True)

    symbol: str
    period: int = Field(default=14)
    value: Decimal = Field(..., ge=0, le=100)
    timestamp: datetime = Field(default_factory=datetime.utcnow)

    @property
    def signal(self) -> SignalStrength:
        """Determine signal based on RSI value."""
        if self.value >= 80:
            return SignalStrength.STRONG_SELL
        elif self.value >= 70:
            return SignalStrength.SELL
        elif self.value <= 20:
            return SignalStrength.STRONG_BUY
        elif self.value <= 30:
            return SignalStrength.BUY
        return SignalStrength.NEUTRAL

    @property
    def is_overbought(self) -> bool:
        return self.value >= 70

    @property
    def is_oversold(self) -> bool:
        return self.value <= 30


class MACDIndicator(BaseModel):
    """MACD (Moving Average Convergence Divergence) indicator data."""

    model_config = ConfigDict(frozen=True)

    symbol: str
    macd_line: Decimal = Field(..., description="MACD line value")
    signal_line: Decimal = Field(..., description="Signal line value")
    histogram: Decimal = Field(..., description="MACD histogram")
    fast_period: int = Field(default=12)
    slow_period: int = Field(default=26)
    signal_period: int = Field(default=9)
    timestamp: datetime = Field(default_factory=datetime.utcnow)

    @property
    def signal(self) -> SignalStrength:
        """Determine signal based on MACD crossover."""
        if self.histogram > 0:
            if self.macd_line > self.signal_line * Decimal("1.02"):
                return SignalStrength.STRONG_BUY
            return SignalStrength.BUY
        elif self.histogram < 0:
            if self.macd_line < self.signal_line * Decimal("0.98"):
                return SignalStrength.STRONG_SELL
            return SignalStrength.SELL
        return SignalStrength.NEUTRAL

    @property
    def is_bullish_crossover(self) -> bool:
        """Check if MACD crossed above signal line."""
        return self.histogram > 0 and abs(self.histogram) < abs(self.macd_line) * Decimal("0.1")

    @property
    def is_bearish_crossover(self) -> bool:
        """Check if MACD crossed below signal line."""
        return self.histogram < 0 and abs(self.histogram) < abs(self.macd_line) * Decimal("0.1")


class SMAIndicator(BaseModel):
    """SMA (Simple Moving Average) indicator data."""

    model_config = ConfigDict(frozen=True)

    symbol: str
    period: int
    value: Decimal
    timestamp: datetime = Field(default_factory=datetime.utcnow)


class TechnicalIndicators(BaseModel):
    """Collection of technical indicators for a symbol."""

    symbol: str
    rsi: Optional[RSIIndicator] = None
    macd: Optional[MACDIndicator] = None
    sma_20: Optional[SMAIndicator] = None
    sma_50: Optional[SMAIndicator] = None
    sma_200: Optional[SMAIndicator] = None
    timestamp: datetime = Field(default_factory=datetime.utcnow)

    @property
    def overall_signal(self) -> SignalStrength:
        """Calculate overall signal from all indicators."""
        signals = []
        if self.rsi:
            signals.append(self.rsi.signal)
        if self.macd:
            signals.append(self.macd.signal)

        if not signals:
            return SignalStrength.NEUTRAL

        # Convert to numeric values
        signal_values = {
            SignalStrength.STRONG_BUY: 2,
            SignalStrength.BUY: 1,
            SignalStrength.NEUTRAL: 0,
            SignalStrength.SELL: -1,
            SignalStrength.STRONG_SELL: -2,
        }
        avg = sum(signal_values[s] for s in signals) / len(signals)

        if avg >= 1.5:
            return SignalStrength.STRONG_BUY
        elif avg >= 0.5:
            return SignalStrength.BUY
        elif avg <= -1.5:
            return SignalStrength.STRONG_SELL
        elif avg <= -0.5:
            return SignalStrength.SELL
        return SignalStrength.NEUTRAL


class ScannerOpportunity(BaseModel):
    """An opportunity detected by the scanner."""

    model_config = ConfigDict(frozen=True)

    symbol: str
    signal: ScannerSignal
    strength: SignalStrength
    current_price: Decimal
    description: str
    indicators: Optional[TechnicalIndicators] = None
    confidence: Decimal = Field(..., ge=0, le=1)
    detected_at: datetime = Field(default_factory=datetime.utcnow)
    expires_at: Optional[datetime] = None


class MarketStatus(BaseModel):
    """Current market status."""

    model_config = ConfigDict(frozen=True)

    session: MarketSession
    is_open: bool
    next_open: Optional[datetime] = None
    next_close: Optional[datetime] = None
    is_holiday: bool = False
    holiday_name: Optional[str] = None
    timestamp: datetime = Field(default_factory=datetime.utcnow)


class PriceBar(BaseModel):
    """OHLCV price bar."""

    model_config = ConfigDict(frozen=True)

    timestamp: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: int


class PriceHistory(BaseModel):
    """Historical price data for a symbol."""

    symbol: str
    bars: list[PriceBar] = Field(default_factory=list)
    interval: str = Field(default="1d", description="Bar interval (1m, 5m, 15m, 1h, 1d)")

    @property
    def closes(self) -> list[Decimal]:
        """Get list of close prices."""
        return [bar.close for bar in self.bars]

    @property
    def highs(self) -> list[Decimal]:
        """Get list of high prices."""
        return [bar.high for bar in self.bars]

    @property
    def lows(self) -> list[Decimal]:
        """Get list of low prices."""
        return [bar.low for bar in self.bars]

    @property
    def volumes(self) -> list[int]:
        """Get list of volumes."""
        return [bar.volume for bar in self.bars]
