"""
Woden Trading Assistant - AI Module

Claude AI integration for market analysis and trade reasoning.
"""

from backend.ai.client import (
    ClaudeClient,
    ClaudeClientError,
    ClaudeAPIError,
    ClaudeRateLimitError,
    ClaudeResponse,
    RetryConfig,
    ToolCall,
    get_claude_client,
)

from backend.ai.prompts import (
    PersonaContext,
    MarketContext,
    StrategyConfidence,
    SystemPromptBuilder,
    get_prompt_builder,
    build_system_prompt,
)

from backend.ai.analyst import (
    AnalysisType,
    QuoteData,
    IndicatorData,
    PositionData,
    AnalysisRequest,
    MarketAnalyst,
)

from backend.ai.agent import (
    AgentEvent,
    AgentResult,
    run_agent,
)

from backend.ai.extractor import (
    ResponseExtractor,
    ExtractionError,
    ValidationError,
    TradeRecommendation,
    AnalysisResult,
    get_extractor,
    extract_analysis,
)

__all__ = [
    # Client
    "ClaudeClient",
    "ClaudeClientError",
    "ClaudeAPIError",
    "ClaudeRateLimitError",
    "ClaudeResponse",
    "RetryConfig",
    "ToolCall",
    "get_claude_client",
    # Prompts
    "PersonaContext",
    "MarketContext",
    "StrategyConfidence",
    "SystemPromptBuilder",
    "get_prompt_builder",
    "build_system_prompt",
    # Analyst
    "AnalysisType",
    "QuoteData",
    "IndicatorData",
    "PositionData",
    "AnalysisRequest",
    "MarketAnalyst",
    # Agent
    "AgentEvent",
    "AgentResult",
    "run_agent",
    # Extractor
    "ResponseExtractor",
    "ExtractionError",
    "ValidationError",
    "TradeRecommendation",
    "AnalysisResult",
    "get_extractor",
    "extract_analysis",
]
