"""
Woden Trading Assistant - Enumerations

This module defines all enumeration types used throughout the trading system.
"""

from enum import Enum, auto


class OrderStatus(str, Enum):
    """Order lifecycle status following the state machine."""
    PROPOSED = "proposed"
    PENDING_CONFIRMATION = "pending_confirmation"
    CONFIRMED = "confirmed"
    SUBMITTED = "submitted"
    OPEN = "open"
    FILLED = "filled"
    PARTIALLY_FILLED = "partially_filled"
    CANCELLED = "cancelled"
    REJECTED = "rejected"
    EXPIRED = "expired"
    FAILED = "failed"


class OrderSide(str, Enum):
    """Buy or sell side of an order."""
    BUY = "buy"
    SELL = "sell"
    BUY_TO_COVER = "buy_to_cover"
    SELL_SHORT = "sell_short"
    # Option actions
    BUY_OPEN = "buy_open"
    SELL_CLOSE = "sell_close"
    BUY_CLOSE = "buy_close"
    SELL_OPEN = "sell_open"


class OrderType(str, Enum):
    """Type of order."""
    MARKET = "market"
    LIMIT = "limit"
    STOP = "stop"
    STOP_LIMIT = "stop_limit"
    TRAILING_STOP = "trailing_stop"


class OrderDuration(str, Enum):
    """Order time-in-force."""
    DAY = "day"
    GTC = "gtc"  # Good Till Cancelled
    IOC = "ioc"  # Immediate or Cancel
    FOK = "fok"  # Fill or Kill


class TradingMode(str, Enum):
    """Trading operation mode."""
    SUPERVISED = "supervised"  # Human confirms each trade
    PAPER = "paper"  # Simulated trading
    LIVE = "live"  # Real money trading


class TriggerType(str, Enum):
    """What triggered the trade proposal."""
    SCHEDULED = "scheduled"
    PRICE_ALERT = "price_alert"
    INDICATOR = "indicator"
    MANUAL = "manual"
    SCANNER = "scanner"


class EnvironmentType(str, Enum):
    """Trading environment."""
    SANDBOX = "sandbox"
    PRODUCTION = "production"


class StopType(str, Enum):
    """Type of stop loss configuration."""
    FIXED_PRICE = "fixed_price"      # Specific price level
    PERCENTAGE = "percentage"        # Percentage from entry
    TRAILING = "trailing"            # Trailing stop
    ATR_BASED = "atr_based"          # Based on ATR multiplier


class ErrorCategory(str, Enum):
    """Categories for error classification and handling."""
    AUTHENTICATION = "authentication"  # OAuth/token errors
    AUTHORIZATION = "authorization"    # Permission denied
    RATE_LIMIT = "rate_limit"          # API rate limiting
    NETWORK = "network"                # Connection issues
    BROKER = "broker"                  # E*Trade API errors
    VALIDATION = "validation"          # Invalid input/request
    INTERNAL = "internal"              # Application errors
    TIMEOUT = "timeout"                # Request timeout
    MARKET_CLOSED = "market_closed"    # Trading outside hours
    INSUFFICIENT_FUNDS = "insufficient_funds"
    POSITION_LIMIT = "position_limit"  # Position size exceeded
    EXTERNAL_SERVICE = "external_service"  # Third-party service errors


class MessageChannel(str, Enum):
    """Messaging channels."""
    WHATSAPP = "whatsapp"
    DISCORD = "discord"
    TELEGRAM = "telegram"
    WEB_UI = "web_ui"


class ConfirmationStatus(str, Enum):
    """Status of trade confirmation."""
    PENDING = "pending"
    CONFIRMED = "confirmed"
    REJECTED = "rejected"
    EXPIRED = "expired"
    MODIFIED = "modified"


class MarketSession(str, Enum):
    """Market trading sessions."""
    PRE_MARKET = "pre_market"
    REGULAR = "regular"
    AFTER_HOURS = "after_hours"
    CLOSED = "closed"


class SignalStrength(str, Enum):
    """Technical signal strength."""
    STRONG_BUY = "strong_buy"
    BUY = "buy"
    NEUTRAL = "neutral"
    SELL = "sell"
    STRONG_SELL = "strong_sell"


class IndicatorType(str, Enum):
    """Technical indicator types."""
    RSI = "rsi"
    MACD = "macd"
    SMA = "sma"
    EMA = "ema"
    BOLLINGER = "bollinger"
    ATR = "atr"
    VOLUME = "volume"
    VWAP = "vwap"


class ScannerSignal(str, Enum):
    """Scanner opportunity signals."""
    BREAKOUT = "breakout"
    BREAKDOWN = "breakdown"
    OVERSOLD = "oversold"
    OVERBOUGHT = "overbought"
    VOLUME_SPIKE = "volume_spike"
    TREND_REVERSAL = "trend_reversal"
    SUPPORT_BOUNCE = "support_bounce"
    RESISTANCE_REJECTION = "resistance_rejection"
    MACD_CROSSOVER = "macd_crossover"
    GOLDEN_CROSS = "golden_cross"
    DEATH_CROSS = "death_cross"


class AssetClass(str, Enum):
    """Asset class types."""
    EQUITY = "equity"
    OPTION = "option"
    ETF = "etf"
    MUTUAL_FUND = "mutual_fund"


class TakeProfitType(str, Enum):
    """Type of take profit configuration."""
    FIXED_PRICE = "fixed_price"
    PERCENTAGE = "percentage"
    RISK_REWARD = "risk_reward"  # Multiple of risk (1R, 2R, etc.)


class PositionStatus(str, Enum):
    """Status of an open position."""
    OPEN = "open"
    CLOSING = "closing"  # Exit order placed
    CLOSED = "closed"


class AlertLevel(str, Enum):
    """System alert severity levels."""
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"


class TimeFrame(str, Enum):
    """Trading timeframes."""
    MINUTE_1 = "1m"
    MINUTE_5 = "5m"
    MINUTE_15 = "15m"
    MINUTE_30 = "30m"
    HOUR_1 = "1h"
    HOUR_4 = "4h"
    DAILY = "1d"
    WEEKLY = "1w"
    MONTHLY = "1M"


class TradingStyle(str, Enum):
    """Trading style/approach."""
    SCALP = "scalp"        # Minutes
    DAY = "day"            # Same day
    SWING = "swing"        # Days to weeks
    POSITION = "position"  # Weeks to months


class StrategyType(str, Enum):
    """Predefined strategy types."""
    MOMENTUM_BREAKOUT = "momentum_breakout"
    MEAN_REVERSION = "mean_reversion"
    SUPPORT_BOUNCE = "support_bounce"
    TREND_FOLLOWING = "trend_following"
    PULLBACK = "pullback"


class RuleType(str, Enum):
    """Types of trading rules in the persona."""
    RISK = "risk"            # Risk management rules
    TIMING = "timing"        # Entry/exit timing rules
    EXECUTION = "execution"  # Order execution rules
    POSITION = "position"    # Position sizing rules
    SECTOR = "sector"        # Sector/symbol restrictions


class EvolutionEventType(str, Enum):
    """Types of persona evolution events."""
    CONFIDENCE_ADJUSTED = "confidence_adjusted"
    RULE_ADDED = "rule_added"
    RULE_MODIFIED = "rule_modified"
    RULE_REMOVED = "rule_removed"
    TRAIT_ADJUSTED = "trait_adjusted"
    STRATEGY_PAUSED = "strategy_paused"
    STRATEGY_RESUMED = "strategy_resumed"
    PATTERN_LEARNED = "pattern_learned"


class MarketStatus(str, Enum):
    """Market trading status."""
    PRE_MARKET = "pre_market"
    OPEN = "open"
    CLOSED = "closed"
    AFTER_HOURS = "after_hours"
    HOLIDAY = "holiday"


class QuoteType(str, Enum):
    """Type of market quote."""
    REALTIME = "realtime"
    DELAYED = "delayed"
    CACHED = "cached"


class JournalEntryType(str, Enum):
    """Types of trade journal entries."""
    ENTRY = "entry"
    EXIT = "exit"
    PARTIAL_EXIT = "partial_exit"
    STOP_HIT = "stop_hit"
    TARGET_HIT = "target_hit"
    MANUAL_CLOSE = "manual_close"


class RecoveryAction(str, Enum):
    """Actions for error recovery."""
    RETRY = "retry"
    SKIP = "skip"
    ABORT = "abort"
    ESCALATE = "escalate"
    ROLLBACK = "rollback"
