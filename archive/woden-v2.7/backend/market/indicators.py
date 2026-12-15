"""
Woden Trading Assistant - Technical Indicators

Implementation of common technical indicators: RSI, MACD, SMA, EMA.
All indicators work with price history data.
"""

import logging
from decimal import Decimal
from datetime import datetime
from typing import Optional

from backend.models.market import (
    MACDIndicator,
    PriceHistory,
    RSIIndicator,
    SMAIndicator,
    TechnicalIndicators,
)
from backend.models.enums import SignalStrength

logger = logging.getLogger(__name__)


class TechnicalIndicatorCalculator:
    """
    Calculator for technical indicators.

    Provides RSI, MACD, SMA, and EMA calculations from price history data.
    """

    def __init__(self):
        """Initialize the indicator calculator."""
        pass

    def calculate_sma(
        self, prices: list[Decimal], period: int
    ) -> Optional[Decimal]:
        """
        Calculate Simple Moving Average.

        Args:
            prices: List of prices (most recent last)
            period: Number of periods for the average

        Returns:
            SMA value or None if insufficient data
        """
        if len(prices) < period:
            return None

        relevant_prices = prices[-period:]
        return sum(relevant_prices) / Decimal(period)

    def calculate_ema(
        self, prices: list[Decimal], period: int
    ) -> Optional[Decimal]:
        """
        Calculate Exponential Moving Average.

        Args:
            prices: List of prices (most recent last)
            period: Number of periods

        Returns:
            EMA value or None if insufficient data
        """
        if len(prices) < period:
            return None

        # Calculate multiplier
        multiplier = Decimal(2) / Decimal(period + 1)

        # Start with SMA for the first EMA value
        ema = self.calculate_sma(prices[:period], period)
        if ema is None:
            return None

        # Calculate EMA for remaining prices
        for price in prices[period:]:
            ema = (price - ema) * multiplier + ema

        return ema

    def calculate_rsi(
        self,
        prices: list[Decimal],
        period: int = 14,
    ) -> Optional[Decimal]:
        """
        Calculate Relative Strength Index (RSI).

        Args:
            prices: List of prices (most recent last)
            period: RSI period (default 14)

        Returns:
            RSI value (0-100) or None if insufficient data
        """
        if len(prices) < period + 1:
            return None

        # Calculate price changes
        changes = []
        for i in range(1, len(prices)):
            changes.append(prices[i] - prices[i - 1])

        if len(changes) < period:
            return None

        # Separate gains and losses
        gains = [max(c, Decimal(0)) for c in changes]
        losses = [abs(min(c, Decimal(0))) for c in changes]

        # Calculate initial averages (SMA)
        avg_gain = sum(gains[:period]) / Decimal(period)
        avg_loss = sum(losses[:period]) / Decimal(period)

        # Apply smoothed averages for remaining periods
        for i in range(period, len(changes)):
            avg_gain = (avg_gain * Decimal(period - 1) + gains[i]) / Decimal(period)
            avg_loss = (avg_loss * Decimal(period - 1) + losses[i]) / Decimal(period)

        # Calculate RSI
        if avg_loss == 0:
            return Decimal(100)

        rs = avg_gain / avg_loss
        rsi = Decimal(100) - (Decimal(100) / (Decimal(1) + rs))

        return rsi.quantize(Decimal("0.01"))

    def calculate_macd(
        self,
        prices: list[Decimal],
        fast_period: int = 12,
        slow_period: int = 26,
        signal_period: int = 9,
    ) -> Optional[tuple[Decimal, Decimal, Decimal]]:
        """
        Calculate MACD (Moving Average Convergence Divergence).

        Args:
            prices: List of prices (most recent last)
            fast_period: Fast EMA period (default 12)
            slow_period: Slow EMA period (default 26)
            signal_period: Signal line period (default 9)

        Returns:
            Tuple of (MACD line, Signal line, Histogram) or None if insufficient data
        """
        min_required = slow_period + signal_period
        if len(prices) < min_required:
            return None

        # Calculate MACD values for building signal line
        macd_values = []

        for i in range(signal_period, len(prices) - slow_period + signal_period + 1):
            end_idx = slow_period + i
            if end_idx > len(prices):
                break

            subset = prices[:end_idx]
            fast_ema = self.calculate_ema(subset, fast_period)
            slow_ema = self.calculate_ema(subset, slow_period)

            if fast_ema is None or slow_ema is None:
                continue

            macd_values.append(fast_ema - slow_ema)

        if len(macd_values) < signal_period:
            return None

        # Current MACD line
        macd_line = macd_values[-1]

        # Signal line (EMA of MACD values)
        signal_line = self.calculate_ema(macd_values, signal_period)
        if signal_line is None:
            return None

        # Histogram
        histogram = macd_line - signal_line

        return (
            macd_line.quantize(Decimal("0.0001")),
            signal_line.quantize(Decimal("0.0001")),
            histogram.quantize(Decimal("0.0001")),
        )

    def calculate_bollinger_bands(
        self,
        prices: list[Decimal],
        period: int = 20,
        std_dev: Decimal = Decimal(2),
    ) -> Optional[tuple[Decimal, Decimal, Decimal]]:
        """
        Calculate Bollinger Bands.

        Args:
            prices: List of prices (most recent last)
            period: Moving average period (default 20)
            std_dev: Standard deviation multiplier (default 2)

        Returns:
            Tuple of (Upper band, Middle band, Lower band) or None
        """
        if len(prices) < period:
            return None

        relevant_prices = prices[-period:]

        # Calculate middle band (SMA)
        middle = sum(relevant_prices) / Decimal(period)

        # Calculate standard deviation
        variance = sum((p - middle) ** 2 for p in relevant_prices) / Decimal(period)
        std = variance.sqrt() if hasattr(variance, "sqrt") else Decimal(variance ** Decimal("0.5"))

        upper = middle + (std_dev * std)
        lower = middle - (std_dev * std)

        return (
            upper.quantize(Decimal("0.01")),
            middle.quantize(Decimal("0.01")),
            lower.quantize(Decimal("0.01")),
        )

    def calculate_atr(
        self,
        highs: list[Decimal],
        lows: list[Decimal],
        closes: list[Decimal],
        period: int = 14,
    ) -> Optional[Decimal]:
        """
        Calculate Average True Range (ATR).

        Args:
            highs: List of high prices
            lows: List of low prices
            closes: List of close prices
            period: ATR period (default 14)

        Returns:
            ATR value or None if insufficient data
        """
        if len(highs) < period + 1 or len(lows) < period + 1 or len(closes) < period + 1:
            return None

        # Calculate True Range for each period
        true_ranges = []
        for i in range(1, len(closes)):
            high_low = highs[i] - lows[i]
            high_close = abs(highs[i] - closes[i - 1])
            low_close = abs(lows[i] - closes[i - 1])
            true_ranges.append(max(high_low, high_close, low_close))

        if len(true_ranges) < period:
            return None

        # Calculate ATR using EMA
        atr = sum(true_ranges[:period]) / Decimal(period)
        multiplier = Decimal(2) / Decimal(period + 1)

        for tr in true_ranges[period:]:
            atr = (tr - atr) * multiplier + atr

        return atr.quantize(Decimal("0.01"))

    def get_rsi_indicator(
        self, symbol: str, prices: list[Decimal], period: int = 14
    ) -> Optional[RSIIndicator]:
        """
        Get RSI indicator for a symbol.

        Args:
            symbol: Stock symbol
            prices: List of close prices
            period: RSI period

        Returns:
            RSIIndicator or None
        """
        rsi = self.calculate_rsi(prices, period)
        if rsi is None:
            return None

        return RSIIndicator(
            symbol=symbol,
            period=period,
            value=rsi,
            timestamp=datetime.utcnow(),
        )

    def get_macd_indicator(
        self,
        symbol: str,
        prices: list[Decimal],
        fast_period: int = 12,
        slow_period: int = 26,
        signal_period: int = 9,
    ) -> Optional[MACDIndicator]:
        """
        Get MACD indicator for a symbol.

        Args:
            symbol: Stock symbol
            prices: List of close prices
            fast_period: Fast EMA period
            slow_period: Slow EMA period
            signal_period: Signal line period

        Returns:
            MACDIndicator or None
        """
        result = self.calculate_macd(prices, fast_period, slow_period, signal_period)
        if result is None:
            return None

        macd_line, signal_line, histogram = result

        return MACDIndicator(
            symbol=symbol,
            macd_line=macd_line,
            signal_line=signal_line,
            histogram=histogram,
            fast_period=fast_period,
            slow_period=slow_period,
            signal_period=signal_period,
            timestamp=datetime.utcnow(),
        )

    def get_sma_indicator(
        self, symbol: str, prices: list[Decimal], period: int
    ) -> Optional[SMAIndicator]:
        """
        Get SMA indicator for a symbol.

        Args:
            symbol: Stock symbol
            prices: List of close prices
            period: SMA period

        Returns:
            SMAIndicator or None
        """
        sma = self.calculate_sma(prices, period)
        if sma is None:
            return None

        return SMAIndicator(
            symbol=symbol,
            period=period,
            value=sma.quantize(Decimal("0.01")),
            timestamp=datetime.utcnow(),
        )

    def get_all_indicators(
        self, symbol: str, price_history: PriceHistory
    ) -> TechnicalIndicators:
        """
        Calculate all technical indicators for a symbol.

        Args:
            symbol: Stock symbol
            price_history: Historical price data

        Returns:
            TechnicalIndicators object with all available indicators
        """
        closes = price_history.closes

        return TechnicalIndicators(
            symbol=symbol,
            rsi=self.get_rsi_indicator(symbol, closes, 14),
            macd=self.get_macd_indicator(symbol, closes, 12, 26, 9),
            sma_20=self.get_sma_indicator(symbol, closes, 20),
            sma_50=self.get_sma_indicator(symbol, closes, 50),
            sma_200=self.get_sma_indicator(symbol, closes, 200),
            timestamp=datetime.utcnow(),
        )

    def get_signal_strength(
        self, indicators: TechnicalIndicators, current_price: Decimal
    ) -> SignalStrength:
        """
        Analyze indicators to get overall signal strength.

        Args:
            indicators: TechnicalIndicators for a symbol
            current_price: Current price of the symbol

        Returns:
            SignalStrength indicating buy/sell/neutral
        """
        scores = []

        # RSI signal
        if indicators.rsi:
            if indicators.rsi.value <= Decimal(30):
                scores.append(2)  # Oversold - bullish
            elif indicators.rsi.value <= Decimal(40):
                scores.append(1)
            elif indicators.rsi.value >= Decimal(70):
                scores.append(-2)  # Overbought - bearish
            elif indicators.rsi.value >= Decimal(60):
                scores.append(-1)
            else:
                scores.append(0)

        # MACD signal
        if indicators.macd:
            if indicators.macd.histogram > 0:
                if indicators.macd.is_bullish_crossover:
                    scores.append(2)  # Fresh bullish crossover
                else:
                    scores.append(1)
            elif indicators.macd.histogram < 0:
                if indicators.macd.is_bearish_crossover:
                    scores.append(-2)  # Fresh bearish crossover
                else:
                    scores.append(-1)
            else:
                scores.append(0)

        # Price vs SMAs
        if indicators.sma_20:
            if current_price > indicators.sma_20.value:
                scores.append(1)
            else:
                scores.append(-1)

        if indicators.sma_50:
            if current_price > indicators.sma_50.value:
                scores.append(1)
            else:
                scores.append(-1)

        if indicators.sma_200:
            if current_price > indicators.sma_200.value:
                scores.append(1)
            else:
                scores.append(-1)

        if not scores:
            return SignalStrength.NEUTRAL

        avg_score = sum(scores) / len(scores)

        if avg_score >= 1.5:
            return SignalStrength.STRONG_BUY
        elif avg_score >= 0.5:
            return SignalStrength.BUY
        elif avg_score <= -1.5:
            return SignalStrength.STRONG_SELL
        elif avg_score <= -0.5:
            return SignalStrength.SELL

        return SignalStrength.NEUTRAL


# Global singleton instance
_indicator_calculator: Optional[TechnicalIndicatorCalculator] = None


def get_indicator_calculator() -> TechnicalIndicatorCalculator:
    """Get the global indicator calculator instance."""
    global _indicator_calculator
    if _indicator_calculator is None:
        _indicator_calculator = TechnicalIndicatorCalculator()
    return _indicator_calculator
