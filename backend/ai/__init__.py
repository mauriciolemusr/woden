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

from backend.ai.prompts import build_system_prompt

from backend.ai.context_builder import build_agent_context, load_memory_files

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
    # Prompts & context
    "build_system_prompt",
    "build_agent_context",
    "load_memory_files",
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
