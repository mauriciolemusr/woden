"""
Woden Trading Assistant - Opportunity Scanner

Scans watchlist symbols for trading opportunities based on
technical indicators and price patterns.
"""

import asyncio
import logging
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Optional

from backend.models.market import (
    PriceHistory,
    Quote,
    ScannerOpportunity,
    TechnicalIndicators,
)
from backend.models.enums import MarketSession, ScannerSignal, SignalStrength

from .calendar import MarketCalendar, get_market_calendar
from .indicators import TechnicalIndicatorCalculator, get_indicator_calculator
from .quotes import QuoteProvider, get_quote_provider
from .watchlist import WatchlistManager, get_watchlist_manager

logger = logging.getLogger(__name__)

# Scanner configuration
DEFAULT_SCAN_INTERVAL_SECONDS = 60
MIN_CONFIDENCE_THRESHOLD = Decimal("0.65")


class OpportunityScanner:
    """
    Scans for trading opportunities based on technical analysis.

    Features:
    - Scans watchlist symbols for opportunities
    - Detects oversold/overbought conditions
    - Identifies MACD crossovers
    - Tracks volume spikes
    - Detects support/resistance levels
    - Calculates opportunity confidence scores
    """

    def __init__(
        self,
        quote_provider: Optional[QuoteProvider] = None,
        watchlist_manager: Optional[WatchlistManager] = None,
        indicator_calculator: Optional[TechnicalIndicatorCalculator] = None,
        market_calendar: Optional[MarketCalendar] = None,
        min_confidence: Decimal = MIN_CONFIDENCE_THRESHOLD,
    ):
        """
        Initialize the opportunity scanner.

        Args:
            quote_provider: Provider for fetching quotes
            watchlist_manager: Manager for watchlists
            indicator_calculator: Calculator for technical indicators
            market_calendar: Calendar for market hours
            min_confidence: Minimum confidence threshold for opportunities
        """
        self._quote_provider = quote_provider
        self._watchlist_manager = watchlist_manager
        self._indicator_calculator = indicator_calculator
        self._market_calendar = market_calendar
        self._min_confidence = min_confidence
        self._price_history: dict[str, PriceHistory] = {}
        self._last_scan: Optional[datetime] = None
        self._opportunities: list[ScannerOpportunity] = []

    @property
    def quote_provider(self) -> QuoteProvider:
        """Get the quote provider."""
        if self._quote_provider is None:
            self._quote_provider = get_quote_provider()
        return self._quote_provider

    @property
    def watchlist_manager(self) -> WatchlistManager:
        """Get the watchlist manager."""
        if self._watchlist_manager is None:
            self._watchlist_manager = get_watchlist_manager()
        return self._watchlist_manager

    @property
    def indicator_calculator(self) -> TechnicalIndicatorCalculator:
        """Get the indicator calculator."""
        if self._indicator_calculator is None:
            self._indicator_calculator = get_indicator_calculator()
        return self._indicator_calculator

    @property
    def market_calendar(self) -> MarketCalendar:
        """Get the market calendar."""
        if self._market_calendar is None:
            self._market_calendar = get_market_calendar()
        return self._market_calendar

    def update_price_history(
        self, symbol: str, price_history: PriceHistory
    ) -> None:
        """
        Update price history for a symbol.

        Args:
            symbol: Stock symbol
            price_history: Historical price data
        """
        self._price_history[symbol.upper()] = price_history

    def get_price_history(self, symbol: str) -> Optional[PriceHistory]:
        """
        Get price history for a symbol.

        Args:
            symbol: Stock symbol

        Returns:
            PriceHistory or None if not available
        """
        return self._price_history.get(symbol.upper())

    async def scan(
        self, symbols: Optional[list[str]] = None
    ) -> list[ScannerOpportunity]:
        """
        Scan symbols for trading opportunities.

        Args:
            symbols: List of symbols to scan (defaults to watchlist)

        Returns:
            List of detected opportunities
        """
        # Get symbols to scan
        if symbols is None:
            symbols = self.watchlist_manager.get_all_symbols()

        if not symbols:
            logger.debug("No symbols to scan")
            return []

        # Check if market is open
        status = self.market_calendar.get_market_status()
        if status.session == MarketSession.CLOSED:
            logger.debug("Market is closed, skipping scan")
            return []

        # Fetch quotes
        quotes = await self.quote_provider.get_quotes(symbols)
        opportunities = []

        for symbol in symbols:
            quote = quotes.get(symbol)
            if not quote:
                continue

            # Get or create price history
            history = self.get_price_history(symbol)

            # Scan for opportunities
            opps = self._scan_symbol(symbol, quote, history)
            opportunities.extend(opps)

        # Filter by minimum confidence
        opportunities = [
            opp for opp in opportunities if opp.confidence >= self._min_confidence
        ]

        # Sort by confidence (highest first)
        opportunities.sort(key=lambda x: x.confidence, reverse=True)

        self._opportunities = opportunities
        self._last_scan = datetime.utcnow()

        logger.info(f"Scanner found {len(opportunities)} opportunities")
        return opportunities

    def _scan_symbol(
        self,
        symbol: str,
        quote: Quote,
        history: Optional[PriceHistory],
    ) -> list[ScannerOpportunity]:
        """
        Scan a single symbol for opportunities.

        Args:
            symbol: Stock symbol
            quote: Current quote
            history: Price history (optional)

        Returns:
            List of opportunities for this symbol
        """
        opportunities = []

        # If we have price history, calculate indicators
        if history and len(history.bars) >= 26:
            indicators = self.indicator_calculator.get_all_indicators(symbol, history)

            # Check for RSI opportunities
            rsi_opp = self._check_rsi(symbol, quote, indicators)
            if rsi_opp:
                opportunities.append(rsi_opp)

            # Check for MACD crossovers
            macd_opp = self._check_macd(symbol, quote, indicators)
            if macd_opp:
                opportunities.append(macd_opp)

            # Check for SMA crossovers
            sma_opp = self._check_sma_crossover(symbol, quote, indicators)
            if sma_opp:
                opportunities.append(sma_opp)

        # Check for volume spikes (uses quote data)
        volume_opp = self._check_volume_spike(symbol, quote)
        if volume_opp:
            opportunities.append(volume_opp)

        # Check for price breakout (uses quote data)
        breakout_opp = self._check_breakout(symbol, quote)
        if breakout_opp:
            opportunities.append(breakout_opp)

        return opportunities

    def _check_rsi(
        self,
        symbol: str,
        quote: Quote,
        indicators: TechnicalIndicators,
    ) -> Optional[ScannerOpportunity]:
        """Check for RSI-based opportunities."""
        if not indicators.rsi:
            return None

        rsi = indicators.rsi

        if rsi.is_oversold:
            # Oversold condition - potential buy
            confidence = self._calculate_rsi_confidence(rsi.value, oversold=True)
            return ScannerOpportunity(
                symbol=symbol,
                signal=ScannerSignal.OVERSOLD,
                strength=rsi.signal,
                current_price=quote.last_price,
                description=f"RSI at {rsi.value:.1f} indicates oversold condition",
                indicators=indicators,
                confidence=confidence,
                expires_at=datetime.utcnow() + timedelta(hours=4),
            )

        elif rsi.is_overbought:
            # Overbought condition - potential sell
            confidence = self._calculate_rsi_confidence(rsi.value, oversold=False)
            return ScannerOpportunity(
                symbol=symbol,
                signal=ScannerSignal.OVERBOUGHT,
                strength=rsi.signal,
                current_price=quote.last_price,
                description=f"RSI at {rsi.value:.1f} indicates overbought condition",
                indicators=indicators,
                confidence=confidence,
                expires_at=datetime.utcnow() + timedelta(hours=4),
            )

        return None

    def _calculate_rsi_confidence(
        self, rsi_value: Decimal, oversold: bool
    ) -> Decimal:
        """Calculate confidence score for RSI signals."""
        if oversold:
            # Lower RSI = higher confidence for buy
            if rsi_value <= Decimal(20):
                return Decimal("0.85")
            elif rsi_value <= Decimal(25):
                return Decimal("0.75")
            else:
                return Decimal("0.65")
        else:
            # Higher RSI = higher confidence for sell
            if rsi_value >= Decimal(80):
                return Decimal("0.85")
            elif rsi_value >= Decimal(75):
                return Decimal("0.75")
            else:
                return Decimal("0.65")

    def _check_macd(
        self,
        symbol: str,
        quote: Quote,
        indicators: TechnicalIndicators,
    ) -> Optional[ScannerOpportunity]:
        """Check for MACD crossover opportunities."""
        if not indicators.macd:
            return None

        macd = indicators.macd

        if macd.is_bullish_crossover:
            confidence = Decimal("0.75")
            return ScannerOpportunity(
                symbol=symbol,
                signal=ScannerSignal.MACD_CROSSOVER,
                strength=SignalStrength.BUY,
                current_price=quote.last_price,
                description="MACD bullish crossover detected",
                indicators=indicators,
                confidence=confidence,
                expires_at=datetime.utcnow() + timedelta(hours=6),
            )

        elif macd.is_bearish_crossover:
            confidence = Decimal("0.75")
            return ScannerOpportunity(
                symbol=symbol,
                signal=ScannerSignal.MACD_CROSSOVER,
                strength=SignalStrength.SELL,
                current_price=quote.last_price,
                description="MACD bearish crossover detected",
                indicators=indicators,
                confidence=confidence,
                expires_at=datetime.utcnow() + timedelta(hours=6),
            )

        return None

    def _check_sma_crossover(
        self,
        symbol: str,
        quote: Quote,
        indicators: TechnicalIndicators,
    ) -> Optional[ScannerOpportunity]:
        """Check for SMA crossover opportunities (Golden/Death Cross)."""
        if not indicators.sma_50 or not indicators.sma_200:
            return None

        sma_50 = indicators.sma_50.value
        sma_200 = indicators.sma_200.value

        # Golden Cross: 50 SMA crosses above 200 SMA
        diff_pct = abs((sma_50 - sma_200) / sma_200) * 100

        if sma_50 > sma_200 and diff_pct < Decimal(2):
            # Recent golden cross (within 2% of crossover)
            confidence = Decimal("0.80")
            return ScannerOpportunity(
                symbol=symbol,
                signal=ScannerSignal.GOLDEN_CROSS,
                strength=SignalStrength.STRONG_BUY,
                current_price=quote.last_price,
                description="Golden Cross - 50 SMA crossed above 200 SMA",
                indicators=indicators,
                confidence=confidence,
                expires_at=datetime.utcnow() + timedelta(days=1),
            )

        elif sma_50 < sma_200 and diff_pct < Decimal(2):
            # Recent death cross (within 2% of crossover)
            confidence = Decimal("0.80")
            return ScannerOpportunity(
                symbol=symbol,
                signal=ScannerSignal.DEATH_CROSS,
                strength=SignalStrength.STRONG_SELL,
                current_price=quote.last_price,
                description="Death Cross - 50 SMA crossed below 200 SMA",
                indicators=indicators,
                confidence=confidence,
                expires_at=datetime.utcnow() + timedelta(days=1),
            )

        return None

    def _check_volume_spike(
        self, symbol: str, quote: Quote
    ) -> Optional[ScannerOpportunity]:
        """Check for volume spike opportunities."""
        if not quote.volume or not quote.avg_volume:
            return None

        if quote.avg_volume == 0:
            return None

        volume_ratio = Decimal(quote.volume) / Decimal(quote.avg_volume)

        # Volume spike: current volume > 2x average
        if volume_ratio >= Decimal(2):
            # Determine direction based on price change
            if quote.change and quote.change > 0:
                strength = SignalStrength.BUY
                description = f"Volume spike ({volume_ratio:.1f}x avg) with positive price action"
            elif quote.change and quote.change < 0:
                strength = SignalStrength.SELL
                description = f"Volume spike ({volume_ratio:.1f}x avg) with negative price action"
            else:
                strength = SignalStrength.NEUTRAL
                description = f"Volume spike ({volume_ratio:.1f}x avg) detected"

            # Higher volume ratio = higher confidence
            if volume_ratio >= Decimal(5):
                confidence = Decimal("0.85")
            elif volume_ratio >= Decimal(3):
                confidence = Decimal("0.75")
            else:
                confidence = Decimal("0.65")

            return ScannerOpportunity(
                symbol=symbol,
                signal=ScannerSignal.VOLUME_SPIKE,
                strength=strength,
                current_price=quote.last_price,
                description=description,
                confidence=confidence,
                expires_at=datetime.utcnow() + timedelta(hours=2),
            )

        return None

    def _check_breakout(
        self, symbol: str, quote: Quote
    ) -> Optional[ScannerOpportunity]:
        """Check for price breakout opportunities."""
        if not quote.week_52_high or not quote.week_52_low:
            return None

        price = quote.last_price
        high_52 = quote.week_52_high
        low_52 = quote.week_52_low

        # Check for 52-week high breakout
        if price >= high_52 * Decimal("0.98"):
            confidence = Decimal("0.80") if price >= high_52 else Decimal("0.70")
            return ScannerOpportunity(
                symbol=symbol,
                signal=ScannerSignal.BREAKOUT,
                strength=SignalStrength.STRONG_BUY,
                current_price=price,
                description=f"Price near 52-week high (${high_52})",
                confidence=confidence,
                expires_at=datetime.utcnow() + timedelta(hours=4),
            )

        # Check for 52-week low breakdown
        if price <= low_52 * Decimal("1.02"):
            confidence = Decimal("0.80") if price <= low_52 else Decimal("0.70")
            return ScannerOpportunity(
                symbol=symbol,
                signal=ScannerSignal.BREAKDOWN,
                strength=SignalStrength.STRONG_SELL,
                current_price=price,
                description=f"Price near 52-week low (${low_52})",
                confidence=confidence,
                expires_at=datetime.utcnow() + timedelta(hours=4),
            )

        return None

    def get_opportunities(
        self, min_confidence: Optional[Decimal] = None
    ) -> list[ScannerOpportunity]:
        """
        Get current opportunities.

        Args:
            min_confidence: Optional minimum confidence filter

        Returns:
            List of opportunities
        """
        threshold = min_confidence or self._min_confidence
        now = datetime.utcnow()

        # Filter expired opportunities
        valid = [
            opp
            for opp in self._opportunities
            if (opp.expires_at is None or opp.expires_at > now)
            and opp.confidence >= threshold
        ]

        return valid

    def get_opportunities_by_signal(
        self, signal: ScannerSignal
    ) -> list[ScannerOpportunity]:
        """
        Get opportunities filtered by signal type.

        Args:
            signal: Signal type to filter by

        Returns:
            List of matching opportunities
        """
        return [opp for opp in self.get_opportunities() if opp.signal == signal]

    def get_buy_opportunities(self) -> list[ScannerOpportunity]:
        """Get opportunities with bullish signals."""
        bullish_signals = [
            ScannerSignal.OVERSOLD,
            ScannerSignal.BREAKOUT,
            ScannerSignal.MACD_CROSSOVER,
            ScannerSignal.GOLDEN_CROSS,
            ScannerSignal.SUPPORT_BOUNCE,
        ]
        return [
            opp
            for opp in self.get_opportunities()
            if opp.signal in bullish_signals
            and opp.strength in (SignalStrength.BUY, SignalStrength.STRONG_BUY)
        ]

    def get_sell_opportunities(self) -> list[ScannerOpportunity]:
        """Get opportunities with bearish signals."""
        bearish_signals = [
            ScannerSignal.OVERBOUGHT,
            ScannerSignal.BREAKDOWN,
            ScannerSignal.MACD_CROSSOVER,
            ScannerSignal.DEATH_CROSS,
            ScannerSignal.RESISTANCE_REJECTION,
        ]
        return [
            opp
            for opp in self.get_opportunities()
            if opp.signal in bearish_signals
            and opp.strength in (SignalStrength.SELL, SignalStrength.STRONG_SELL)
        ]

    @property
    def last_scan_time(self) -> Optional[datetime]:
        """Get the time of the last scan."""
        return self._last_scan


# Global singleton instance
_scanner: Optional[OpportunityScanner] = None


def get_opportunity_scanner() -> OpportunityScanner:
    """Get the global opportunity scanner instance."""
    global _scanner
    if _scanner is None:
        _scanner = OpportunityScanner()
    return _scanner


def set_opportunity_scanner(scanner: OpportunityScanner) -> None:
    """Set the global opportunity scanner instance."""
    global _scanner
    _scanner = scanner
