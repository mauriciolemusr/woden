"""
Woden Trading Assistant - Market Analyst

This module provides AI-powered market analysis using Claude.
It builds specialized prompts for different analysis types and
coordinates with the response extractor for structured output.
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import TYPE_CHECKING, Any

from backend.ai.client import ClaudeClient, ClaudeResponse
from backend.ai.prompts import (
    MarketContext,
    MemoryEntry,
    PersonaContext,
    StrategyConfidence,
    SystemPromptBuilder,
    fetch_memories_for_analysis,
    get_prompt_builder,
)

if TYPE_CHECKING:
    from backend.db.repositories.memory_repo import MemoryRepository

logger = logging.getLogger(__name__)


class AnalysisType(str, Enum):
    """Types of market analysis."""
    OPPORTUNITY_SCAN = "opportunity_scan"
    SYMBOL_DEEP_DIVE = "symbol_deep_dive"
    ENTRY_ANALYSIS = "entry_analysis"
    EXIT_ANALYSIS = "exit_analysis"
    POSITION_REVIEW = "position_review"
    MARKET_OVERVIEW = "market_overview"


@dataclass
class QuoteData:
    """Market quote data for analysis."""
    symbol: str
    price: Decimal
    change: Decimal
    change_pct: float
    volume: int
    avg_volume: int
    high: Decimal
    low: Decimal
    open: Decimal
    prev_close: Decimal
    bid: Decimal | None = None
    ask: Decimal | None = None
    market_cap: float | None = None


@dataclass
class IndicatorData:
    """Technical indicator values."""
    symbol: str
    rsi_14: float | None = None
    macd_line: float | None = None
    macd_signal: float | None = None
    macd_histogram: float | None = None
    sma_20: float | None = None
    sma_50: float | None = None
    sma_200: float | None = None
    atr_14: float | None = None
    bb_upper: float | None = None
    bb_middle: float | None = None
    bb_lower: float | None = None


@dataclass
class PositionData:
    """Current position data for analysis."""
    symbol: str
    quantity: int
    entry_price: Decimal
    current_price: Decimal
    unrealized_pnl: Decimal
    unrealized_pnl_pct: float
    stop_loss: Decimal | None = None
    take_profit: Decimal | None = None
    days_held: int = 0
    strategy: str | None = None


@dataclass
class AnalysisRequest:
    """Request for market analysis."""
    analysis_type: AnalysisType
    symbols: list[str] = field(default_factory=list)
    quotes: list[QuoteData] = field(default_factory=list)
    indicators: list[IndicatorData] = field(default_factory=list)
    positions: list[PositionData] = field(default_factory=list)
    additional_context: str | None = None


@dataclass
class TradeRecommendation:
    """Structured trade recommendation from analysis."""
    symbol: str
    action: str  # BUY, SELL, HOLD
    confidence: float
    entry_price: Decimal | None
    stop_loss: Decimal | None
    take_profit: Decimal | None
    position_size_pct: float
    strategy: str
    thesis: str
    catalysts: list[str]
    risks: list[str]
    timeframe: str


@dataclass
class AnalysisResult:
    """Result of market analysis."""
    analysis_type: AnalysisType
    timestamp: datetime
    recommendations: list[TradeRecommendation]
    market_summary: str
    raw_response: str
    confidence: float
    tokens_used: int


class MarketAnalyst:
    """
    AI-powered market analyst using Claude.

    Provides structured analysis for:
    - Opportunity scanning
    - Symbol deep dives
    - Entry/exit timing
    - Position reviews
    - Market overviews

    Usage:
        analyst = MarketAnalyst(client)
        result = await analyst.analyze(
            AnalysisRequest(
                analysis_type=AnalysisType.SYMBOL_DEEP_DIVE,
                symbols=["AAPL"],
                quotes=[apple_quote],
                indicators=[apple_indicators],
            )
        )
    """

    def __init__(
        self,
        client: ClaudeClient,
        prompt_builder: SystemPromptBuilder | None = None,
    ):
        """
        Initialize the market analyst.

        Args:
            client: Claude API client.
            prompt_builder: Optional prompt builder (uses default if None).
        """
        self.client = client
        self.prompt_builder = prompt_builder or get_prompt_builder()

    def _format_quote(self, quote: QuoteData) -> str:
        """Format a quote for the prompt."""
        direction = "▲" if quote.change >= 0 else "▼"
        return (
            f"**{quote.symbol}**: ${quote.price:.2f} {direction} "
            f"${quote.change:+.2f} ({quote.change_pct:+.2f}%)\n"
            f"  Volume: {quote.volume:,} (avg: {quote.avg_volume:,})\n"
            f"  Range: ${quote.low:.2f} - ${quote.high:.2f}\n"
            f"  Open: ${quote.open:.2f}, Prev Close: ${quote.prev_close:.2f}"
        )

    def _format_indicators(self, indicators: IndicatorData) -> str:
        """Format technical indicators for the prompt."""
        lines = [f"**{indicators.symbol} Technical Indicators:**"]

        if indicators.rsi_14 is not None:
            rsi_status = (
                "OVERBOUGHT" if indicators.rsi_14 > 70
                else "OVERSOLD" if indicators.rsi_14 < 30
                else "NEUTRAL"
            )
            lines.append(f"  RSI(14): {indicators.rsi_14:.1f} [{rsi_status}]")

        if indicators.macd_line is not None:
            macd_signal = "BULLISH" if (indicators.macd_histogram or 0) > 0 else "BEARISH"
            lines.append(
                f"  MACD: {indicators.macd_line:.2f} / Signal: {indicators.macd_signal:.2f} "
                f"/ Hist: {indicators.macd_histogram:.2f} [{macd_signal}]"
            )

        if indicators.sma_20 is not None:
            lines.append(f"  SMA(20): ${indicators.sma_20:.2f}")
        if indicators.sma_50 is not None:
            lines.append(f"  SMA(50): ${indicators.sma_50:.2f}")
        if indicators.sma_200 is not None:
            lines.append(f"  SMA(200): ${indicators.sma_200:.2f}")

        if indicators.bb_upper is not None:
            lines.append(
                f"  Bollinger Bands: ${indicators.bb_lower:.2f} / "
                f"${indicators.bb_middle:.2f} / ${indicators.bb_upper:.2f}"
            )

        if indicators.atr_14 is not None:
            lines.append(f"  ATR(14): ${indicators.atr_14:.2f}")

        return "\n".join(lines)

    def _format_position(self, position: PositionData) -> str:
        """Format position data for the prompt."""
        pnl_sign = "+" if position.unrealized_pnl >= 0 else ""
        return (
            f"**{position.symbol}**: {position.quantity} shares @ ${position.entry_price:.2f}\n"
            f"  Current: ${position.current_price:.2f}\n"
            f"  P&L: {pnl_sign}${position.unrealized_pnl:.2f} "
            f"({pnl_sign}{position.unrealized_pnl_pct:.2f}%)\n"
            f"  Stop: ${position.stop_loss:.2f}" if position.stop_loss else ""
            f"  Days Held: {position.days_held}"
        )

    def _build_analysis_prompt(self, request: AnalysisRequest) -> str:
        """Build the user message for analysis."""
        sections = []

        # Analysis type header
        type_descriptions = {
            AnalysisType.OPPORTUNITY_SCAN: (
                "Scan the following symbols for trading opportunities. "
                "Identify the best setups based on technical and momentum factors."
            ),
            AnalysisType.SYMBOL_DEEP_DIVE: (
                "Perform a deep analysis of the following symbol(s). "
                "Evaluate entry points, risk levels, and potential catalysts."
            ),
            AnalysisType.ENTRY_ANALYSIS: (
                "Analyze the optimal entry point for the following opportunity. "
                "Consider timing, price levels, and risk/reward."
            ),
            AnalysisType.EXIT_ANALYSIS: (
                "Analyze exit timing for the following position(s). "
                "Evaluate whether to hold, take profits, or cut losses."
            ),
            AnalysisType.POSITION_REVIEW: (
                "Review the current portfolio positions. "
                "Assess risk exposure and recommend any adjustments."
            ),
            AnalysisType.MARKET_OVERVIEW: (
                "Provide an overview of current market conditions. "
                "Identify key themes, risks, and opportunities."
            ),
        }
        sections.append(type_descriptions.get(request.analysis_type, "Analyze the following:"))

        # Add quotes
        if request.quotes:
            sections.append("\n## Current Quotes\n")
            for quote in request.quotes:
                sections.append(self._format_quote(quote))
                sections.append("")

        # Add indicators
        if request.indicators:
            sections.append("\n## Technical Indicators\n")
            for indicators in request.indicators:
                sections.append(self._format_indicators(indicators))
                sections.append("")

        # Add positions
        if request.positions:
            sections.append("\n## Current Positions\n")
            for position in request.positions:
                sections.append(self._format_position(position))
                sections.append("")

        # Add additional context
        if request.additional_context:
            sections.append(f"\n## Additional Context\n{request.additional_context}")

        # Add response format requirements
        sections.append("""
## Required Response Format

Respond with a JSON object containing:
```json
{
    "market_summary": "Brief overall market assessment",
    "recommendations": [
        {
            "symbol": "AAPL",
            "action": "BUY|SELL|HOLD",
            "confidence": 0.75,
            "entry_price": 150.00,
            "stop_loss": 145.00,
            "take_profit": 165.00,
            "position_size_pct": 0.05,
            "strategy": "momentum_breakout",
            "thesis": "Clear explanation of the trade thesis",
            "catalysts": ["catalyst1", "catalyst2"],
            "risks": ["risk1", "risk2"],
            "timeframe": "1-2 weeks"
        }
    ],
    "overall_confidence": 0.7
}
```

Important:
- Confidence scores must be between 0 and 1
- Only recommend trades where confidence >= your threshold
- Include specific price levels for entries, stops, and targets
- Explain your reasoning clearly
- Acknowledge risks and uncertainties
""")

        return "\n".join(sections)

    async def analyze(
        self,
        request: AnalysisRequest,
        persona: PersonaContext | None = None,
        strategies: list[StrategyConfidence] | None = None,
        market: MarketContext | None = None,
    ) -> ClaudeResponse:
        """
        Perform market analysis.

        Args:
            request: Analysis request with market data.
            persona: Current persona context.
            strategies: Strategy confidence scores.
            market: Current market conditions.

        Returns:
            ClaudeResponse with the analysis result.
        """
        # Build system prompt with context
        system_prompt = self.prompt_builder.build(
            persona=persona,
            strategies=strategies,
            market=market,
        )

        # Build analysis prompt
        user_message = self._build_analysis_prompt(request)

        logger.info(
            f"Starting {request.analysis_type.value} analysis for "
            f"{len(request.symbols)} symbols"
        )

        # Get Claude's analysis
        response = await self.client.complete(
            system_prompt=system_prompt,
            user_message=user_message,
            temperature=0.7,  # Some creativity for analysis
        )

        logger.info(
            f"Analysis complete: {response.total_tokens} tokens, "
            f"{response.latency_ms:.0f}ms"
        )

        return response

    async def scan_opportunities(
        self,
        quotes: list[QuoteData],
        indicators: list[IndicatorData],
        persona: PersonaContext | None = None,
        strategies: list[StrategyConfidence] | None = None,
        market: MarketContext | None = None,
    ) -> ClaudeResponse:
        """
        Scan multiple symbols for trading opportunities.

        Convenience method for opportunity scanning.
        """
        request = AnalysisRequest(
            analysis_type=AnalysisType.OPPORTUNITY_SCAN,
            symbols=[q.symbol for q in quotes],
            quotes=quotes,
            indicators=indicators,
        )
        return await self.analyze(request, persona, strategies, market)

    async def deep_dive(
        self,
        symbol: str,
        quote: QuoteData,
        indicators: IndicatorData,
        additional_context: str | None = None,
        persona: PersonaContext | None = None,
        strategies: list[StrategyConfidence] | None = None,
        market: MarketContext | None = None,
    ) -> ClaudeResponse:
        """
        Perform deep analysis on a single symbol.

        Convenience method for symbol analysis.
        """
        request = AnalysisRequest(
            analysis_type=AnalysisType.SYMBOL_DEEP_DIVE,
            symbols=[symbol],
            quotes=[quote],
            indicators=[indicators],
            additional_context=additional_context,
        )
        return await self.analyze(request, persona, strategies, market)

    async def review_positions(
        self,
        positions: list[PositionData],
        quotes: list[QuoteData],
        persona: PersonaContext | None = None,
        strategies: list[StrategyConfidence] | None = None,
        market: MarketContext | None = None,
    ) -> ClaudeResponse:
        """
        Review current portfolio positions.

        Convenience method for position review.
        """
        request = AnalysisRequest(
            analysis_type=AnalysisType.POSITION_REVIEW,
            symbols=[p.symbol for p in positions],
            positions=positions,
            quotes=quotes,
        )
        return await self.analyze(request, persona, strategies, market)

    async def analyze_exit(
        self,
        position: PositionData,
        quote: QuoteData,
        indicators: IndicatorData,
        reason: str | None = None,
        persona: PersonaContext | None = None,
        strategies: list[StrategyConfidence] | None = None,
        market: MarketContext | None = None,
    ) -> ClaudeResponse:
        """
        Analyze exit timing for a position.

        Convenience method for exit analysis.
        """
        context = reason if reason else "Evaluate whether to hold, take profits, or cut losses."
        request = AnalysisRequest(
            analysis_type=AnalysisType.EXIT_ANALYSIS,
            symbols=[position.symbol],
            positions=[position],
            quotes=[quote],
            indicators=[indicators],
            additional_context=context,
        )
        return await self.analyze(request, persona, strategies, market)

    async def analyze_with_memory(
        self,
        request: AnalysisRequest,
        memory_repo: "MemoryRepository",
        persona: PersonaContext | None = None,
        strategies: list[StrategyConfidence] | None = None,
        market: MarketContext | None = None,
    ) -> ClaudeResponse:
        """
        Perform market analysis with memory context injection.

        This method fetches relevant memories from the database and
        includes them in the system prompt for context-aware analysis.

        Args:
            request: Analysis request with market data.
            memory_repo: MemoryRepository for fetching memories.
            persona: Current persona context.
            strategies: Strategy confidence scores.
            market: Current market conditions.

        Returns:
            ClaudeResponse with the analysis result.
        """
        # Fetch relevant memories for the symbols being analyzed
        memories = await fetch_memories_for_analysis(
            memory_repo=memory_repo,
            symbols=request.symbols,
            include_general=True,
            limit_per_category=5,
        )

        # Build system prompt with memories
        system_prompt = self.prompt_builder.build(
            persona=persona,
            strategies=strategies,
            market=market,
            memories=memories,
        )

        # Build analysis prompt
        user_message = self._build_analysis_prompt(request)

        logger.info(
            f"Starting {request.analysis_type.value} analysis for "
            f"{len(request.symbols)} symbols with {len(memories)} memories"
        )

        # Get Claude's analysis
        response = await self.client.complete(
            system_prompt=system_prompt,
            user_message=user_message,
            temperature=0.7,
        )

        logger.info(
            f"Analysis complete: {response.total_tokens} tokens, "
            f"{response.latency_ms:.0f}ms"
        )

        return response


async def write_analysis_insight_memory(
    memory_repo: "MemoryRepository",
    symbol: str,
    analysis_type: AnalysisType,
    insight: str,
    confidence: float,
    action: str | None = None,
    importance: float = 0.5,
) -> None:
    """
    Write a memory entry for an analysis insight.

    Call this after an analysis produces notable insights that
    should be remembered for future context.

    Args:
        memory_repo: MemoryRepository instance for database access.
        symbol: The analyzed symbol.
        analysis_type: Type of analysis performed.
        insight: The key insight from the analysis.
        confidence: Confidence score of the insight.
        action: Optional recommended action (BUY/SELL/HOLD).
        importance: Importance score (default 0.5).
    """
    category = "insight"
    summary = f"{analysis_type.value}: {symbol}"

    metadata = {
        "analysis_type": analysis_type.value,
        "confidence": confidence,
    }
    if action:
        metadata["action"] = action

    try:
        await memory_repo.write(
            category=category,
            content=insight,
            summary=summary,
            symbol=symbol,
            metadata=metadata,
            importance=importance,
        )
        logger.info(f"Wrote analysis insight memory for {symbol}")
    except Exception as e:
        logger.warning(f"Failed to write analysis insight memory: {e}")


async def write_pattern_memory(
    memory_repo: "MemoryRepository",
    symbol: str,
    pattern_name: str,
    description: str,
    outcome: str | None = None,
    importance: float = 0.6,
) -> None:
    """
    Write a memory entry for a recognized pattern.

    Call this when the analyst recognizes a significant
    technical or behavioral pattern worth remembering.

    Args:
        memory_repo: MemoryRepository instance for database access.
        symbol: The symbol where pattern was detected.
        pattern_name: Name of the pattern (e.g., "double_bottom").
        description: Description of the pattern and context.
        outcome: Optional outcome if pattern has resolved.
        importance: Importance score (default 0.6).
    """
    category = "pattern"
    summary = f"Pattern: {pattern_name} on {symbol}"

    content = description
    if outcome:
        content += f"\nOutcome: {outcome}"

    metadata = {
        "pattern_name": pattern_name,
    }
    if outcome:
        metadata["outcome"] = outcome

    try:
        await memory_repo.write(
            category=category,
            content=content,
            summary=summary,
            symbol=symbol,
            metadata=metadata,
            importance=importance,
        )
        logger.info(f"Wrote pattern memory for {symbol}: {pattern_name}")
    except Exception as e:
        logger.warning(f"Failed to write pattern memory: {e}")


async def write_lesson_memory(
    memory_repo: "MemoryRepository",
    symbol: str | None,
    lesson: str,
    context: str,
    trade_id: str | None = None,
    importance: float = 0.8,
) -> None:
    """
    Write a memory entry for a lesson learned.

    Call this when a trade outcome or analysis reveals
    something worth remembering for future decisions.

    Args:
        memory_repo: MemoryRepository instance for database access.
        symbol: Optional symbol the lesson relates to.
        lesson: The lesson learned.
        context: Context of how the lesson was learned.
        trade_id: Optional related trade ID.
        importance: Importance score (default 0.8 - lessons are important).
    """
    from uuid import UUID

    category = "lesson"
    summary = f"Lesson: {lesson[:50]}..."

    content = f"{lesson}\n\nContext: {context}"

    metadata = {"context": context}
    trade_uuid = None
    if trade_id:
        try:
            trade_uuid = UUID(trade_id)
            metadata["trade_id"] = trade_id
        except ValueError:
            pass

    try:
        await memory_repo.write(
            category=category,
            content=content,
            summary=summary,
            symbol=symbol,
            metadata=metadata,
            importance=importance,
            trade_id=trade_uuid,
        )
        logger.info(f"Wrote lesson memory: {lesson[:30]}...")
    except Exception as e:
        logger.warning(f"Failed to write lesson memory: {e}")
