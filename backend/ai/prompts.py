"""
Woden Trading Assistant - System Prompt Builder

This module builds dynamic system prompts by injecting:
- Persona traits and rules
- Strategy confidence scores
- Current market context
- Trading constraints from guardrails
- Relevant memories from long-term storage
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml

if TYPE_CHECKING:
    from backend.db.models.trading_memory import TradingMemoryModel

logger = logging.getLogger(__name__)


@dataclass
class MemoryEntry:
    """A memory entry for prompt injection."""
    category: str
    content: str
    summary: str | None = None
    symbol: str | None = None
    importance: float = 0.5
    created_at: datetime | None = None


# Default path for system prompt template
DEFAULT_TEMPLATE_PATH = Path(__file__).parent.parent.parent / "config" / "prompts" / "system.md"


@dataclass
class PersonaContext:
    """Current persona state for prompt injection."""
    name: str = "Woden"
    version: int = 1
    traits: dict[str, float] = field(default_factory=dict)
    rules: list[dict[str, Any]] = field(default_factory=list)
    trading_style: dict[str, Any] = field(default_factory=dict)
    voice: dict[str, str] = field(default_factory=dict)


@dataclass
class StrategyConfidence:
    """Confidence score for a trading strategy."""
    name: str
    confidence: float
    total_trades: int
    win_rate: float
    profit_factor: float


@dataclass
class MarketContext:
    """Current market conditions for context."""
    trading_mode: str = "supervised"
    market_status: str = "open"
    vix_level: float | None = None
    current_positions: int = 0
    max_positions: int = 5
    available_buying_power: float = 0.0
    daily_pnl: float = 0.0
    daily_pnl_limit: float = 2500.0


class SystemPromptBuilder:
    """
    Builds system prompts with dynamic context injection.

    The builder loads a base template and injects:
    - Persona traits and active rules
    - Strategy confidence scores
    - Current market conditions
    - Trading constraints

    Usage:
        builder = SystemPromptBuilder()
        prompt = builder.build(
            persona=persona_context,
            strategies=strategy_list,
            market=market_context,
        )
    """

    def __init__(self, template_path: Path | str | None = None):
        """
        Initialize the prompt builder.

        Args:
            template_path: Path to system prompt template. Uses default if None.
        """
        self.template_path = Path(template_path) if template_path else DEFAULT_TEMPLATE_PATH
        self._template_cache: str | None = None
        self._template_mtime: float = 0

    def _load_template(self) -> str:
        """Load and cache the template file."""
        if not self.template_path.exists():
            logger.warning(f"Template not found at {self.template_path}, using default")
            return self._get_default_template()

        # Check if template has been modified
        current_mtime = self.template_path.stat().st_mtime
        if self._template_cache is None or current_mtime > self._template_mtime:
            self._template_cache = self.template_path.read_text()
            self._template_mtime = current_mtime
            logger.debug(f"Loaded template from {self.template_path}")

        return self._template_cache

    def _get_default_template(self) -> str:
        """Return default template if file not found."""
        return """# Trading Assistant

You are {{persona_name}}, an AI trading assistant.

## Your Role
Analyze market opportunities and propose trades with clear reasoning.

## Current Configuration
{{persona_section}}

## Active Rules
{{rules_section}}

## Strategy Performance
{{strategies_section}}

## Current Market Context
{{market_section}}

## Relevant Memories
{{memories_section}}

## Response Requirements
- Always provide structured JSON output when analyzing trades
- Include confidence scores (0-1) for all recommendations
- Explain your reasoning clearly
- Respect all active trading rules
- Never exceed position limits or risk parameters
- Consider past decisions and lessons from memory when making recommendations
"""

    def _format_persona_section(self, persona: PersonaContext) -> str:
        """Format persona traits into prompt section."""
        lines = [
            f"- Risk Tolerance: {persona.traits.get('risk_tolerance', 0.5):.0%}",
            f"- Patience Level: {persona.traits.get('patience', 0.7):.0%}",
            f"- Confidence Threshold: {persona.traits.get('confidence_threshold', 0.7):.0%}",
            f"- Adaptability: {persona.traits.get('adaptability', 0.6):.0%}",
        ]

        if persona.trading_style:
            style = persona.trading_style
            lines.extend([
                f"- Preferred Timeframe: {style.get('preferred_timeframe', 'swing')}",
                f"- Max Positions: {style.get('max_positions', 5)}",
                f"- Position Size: {style.get('position_size_pct', 0.05):.0%}",
            ])

            if "preferred_sectors" in style:
                sectors = ", ".join(style["preferred_sectors"])
                lines.append(f"- Preferred Sectors: {sectors}")

        return "\n".join(lines)

    def _format_rules_section(self, persona: PersonaContext) -> str:
        """Format active rules into prompt section."""
        active_rules = [r for r in persona.rules if r.get("active", True)]

        if not active_rules:
            return "No specific rules defined."

        # Group by type
        rules_by_type: dict[str, list[str]] = {}
        for rule in active_rules:
            rule_type = rule.get("type", "general")
            if rule_type not in rules_by_type:
                rules_by_type[rule_type] = []
            rules_by_type[rule_type].append(rule.get("text", ""))

        lines = []
        for rule_type, rules in sorted(rules_by_type.items()):
            lines.append(f"\n### {rule_type.title()} Rules")
            for i, rule in enumerate(rules, 1):
                lines.append(f"{i}. {rule}")

        return "\n".join(lines)

    def _format_strategies_section(self, strategies: list[StrategyConfidence]) -> str:
        """Format strategy confidence scores into prompt section."""
        if not strategies:
            return "No strategy performance data available yet."

        lines = ["| Strategy | Confidence | Win Rate | Trades | Profit Factor |"]
        lines.append("|----------|------------|----------|--------|---------------|")

        for strategy in sorted(strategies, key=lambda s: s.confidence, reverse=True):
            lines.append(
                f"| {strategy.name} | {strategy.confidence:.0%} | "
                f"{strategy.win_rate:.0%} | {strategy.total_trades} | "
                f"{strategy.profit_factor:.2f} |"
            )

        return "\n".join(lines)

    def _format_market_section(self, market: MarketContext) -> str:
        """Format current market conditions into prompt section."""
        lines = [
            f"- Trading Mode: **{market.trading_mode.upper()}**",
            f"- Market Status: {market.market_status}",
            f"- Current Positions: {market.current_positions}/{market.max_positions}",
            f"- Available Buying Power: ${market.available_buying_power:,.2f}",
            f"- Daily P&L: ${market.daily_pnl:+,.2f} (limit: ${market.daily_pnl_limit:,.2f})",
        ]

        if market.vix_level is not None:
            vix_status = "HIGH" if market.vix_level > 25 else "NORMAL"
            lines.append(f"- VIX Level: {market.vix_level:.1f} ({vix_status})")

        # Add warnings
        warnings = []
        if market.current_positions >= market.max_positions:
            warnings.append("⚠️ Maximum positions reached - no new positions allowed")
        if abs(market.daily_pnl) >= market.daily_pnl_limit:
            warnings.append("⚠️ Daily P&L limit reached - trading paused")
        if market.vix_level and market.vix_level > 35:
            warnings.append("⚠️ High volatility environment - reduce position sizes")

        if warnings:
            lines.append("\n**Warnings:**")
            lines.extend(warnings)

        return "\n".join(lines)

    def _format_memories_section(self, memories: list[MemoryEntry]) -> str:
        """Format relevant memories into prompt section."""
        if not memories:
            return "No relevant memories available."

        # Group memories by category
        by_category: dict[str, list[MemoryEntry]] = {}
        for memory in memories:
            if memory.category not in by_category:
                by_category[memory.category] = []
            by_category[memory.category].append(memory)

        lines = []

        # Process each category
        category_order = ["decision", "lesson", "pattern", "preference", "insight"]
        for category in category_order:
            if category not in by_category:
                continue

            category_memories = by_category[category]
            category_title = category.title()

            if category == "decision":
                category_title = "Past Decisions"
            elif category == "lesson":
                category_title = "Lessons Learned"
            elif category == "pattern":
                category_title = "Recognized Patterns"
            elif category == "preference":
                category_title = "User Preferences"
            elif category == "insight":
                category_title = "Market Insights"

            lines.append(f"\n### {category_title}")

            for memory in category_memories[:5]:  # Limit to top 5 per category
                # Use summary if available, otherwise truncate content
                display_text = memory.summary or memory.content[:200]
                if len(memory.content) > 200 and not memory.summary:
                    display_text += "..."

                importance_indicator = ""
                if memory.importance >= 0.8:
                    importance_indicator = " [HIGH]"
                elif memory.importance >= 0.6:
                    importance_indicator = " [MED]"

                symbol_tag = f" ({memory.symbol})" if memory.symbol else ""

                lines.append(f"- {display_text}{symbol_tag}{importance_indicator}")

        # Handle any remaining categories not in the ordered list
        for category, category_memories in by_category.items():
            if category in category_order:
                continue
            lines.append(f"\n### {category.title()}")
            for memory in category_memories[:3]:
                display_text = memory.summary or memory.content[:200]
                lines.append(f"- {display_text}")

        return "\n".join(lines) if lines else "No relevant memories available."

    def build(
        self,
        persona: PersonaContext | None = None,
        strategies: list[StrategyConfidence] | None = None,
        market: MarketContext | None = None,
        memories: list[MemoryEntry] | None = None,
        additional_context: str | None = None,
    ) -> str:
        """
        Build the complete system prompt.

        Args:
            persona: Current persona state.
            strategies: List of strategy confidence scores.
            market: Current market conditions.
            memories: Relevant memories to inject.
            additional_context: Extra context to append.

        Returns:
            Complete system prompt string.
        """
        template = self._load_template()

        # Use defaults if not provided
        persona = persona or PersonaContext()
        strategies = strategies or []
        market = market or MarketContext()
        memories = memories or []

        # Build sections
        persona_section = self._format_persona_section(persona)
        rules_section = self._format_rules_section(persona)
        strategies_section = self._format_strategies_section(strategies)
        market_section = self._format_market_section(market)
        memories_section = self._format_memories_section(memories)

        # Replace placeholders
        prompt = template
        prompt = prompt.replace("{{persona_name}}", persona.name)
        prompt = prompt.replace("{{persona_version}}", str(persona.version))
        prompt = prompt.replace("{{persona_section}}", persona_section)
        prompt = prompt.replace("{{rules_section}}", rules_section)
        prompt = prompt.replace("{{strategies_section}}", strategies_section)
        prompt = prompt.replace("{{market_section}}", market_section)
        prompt = prompt.replace("{{memories_section}}", memories_section)
        prompt = prompt.replace("{{timestamp}}", datetime.now().isoformat())

        # Add any additional context
        if additional_context:
            prompt += f"\n\n## Additional Context\n{additional_context}"

        return prompt

    def build_from_yaml(
        self,
        persona_path: Path | str,
        strategies_path: Path | str | None = None,
        market: MarketContext | None = None,
    ) -> str:
        """
        Build prompt loading persona from YAML file.

        Args:
            persona_path: Path to persona YAML file.
            strategies_path: Optional path to strategies YAML.
            market: Current market conditions.

        Returns:
            Complete system prompt string.
        """
        # Load persona
        persona_data = yaml.safe_load(Path(persona_path).read_text())
        persona_config = persona_data.get("persona", {})

        persona = PersonaContext(
            name=persona_config.get("name", "Woden"),
            version=persona_config.get("version", 1),
            traits=persona_config.get("traits", {}),
            rules=persona_config.get("rules", []),
            trading_style=persona_config.get("trading_style", {}),
            voice=persona_config.get("voice", {}),
        )

        # Load strategies if provided
        strategies: list[StrategyConfidence] = []
        if strategies_path:
            strategies_data = yaml.safe_load(Path(strategies_path).read_text())
            for name, data in strategies_data.get("strategies", {}).items():
                total = data.get("total_trades", 0)
                wins = data.get("wins", 0)
                strategies.append(StrategyConfidence(
                    name=name,
                    confidence=data.get("confidence", 0.5),
                    total_trades=total,
                    win_rate=wins / total if total > 0 else 0,
                    profit_factor=data.get("profit_factor", 1.0),
                ))

        return self.build(persona=persona, strategies=strategies, market=market)


# Singleton instance for convenience
_builder: SystemPromptBuilder | None = None


def get_prompt_builder(template_path: Path | str | None = None) -> SystemPromptBuilder:
    """Get or create the singleton prompt builder."""
    global _builder
    if _builder is None:
        _builder = SystemPromptBuilder(template_path)
    return _builder


def build_system_prompt(
    persona: PersonaContext | None = None,
    strategies: list[StrategyConfidence] | None = None,
    market: MarketContext | None = None,
    memories: list[MemoryEntry] | None = None,
) -> str:
    """
    Convenience function to build a system prompt.

    Uses the default template and singleton builder.
    """
    return get_prompt_builder().build(persona, strategies, market, memories)


def memory_model_to_entry(model: "TradingMemoryModel") -> MemoryEntry:
    """
    Convert a TradingMemoryModel ORM instance to a MemoryEntry for prompt injection.

    Args:
        model: TradingMemoryModel instance from database.

    Returns:
        MemoryEntry dataclass for use in prompt building.
    """
    return MemoryEntry(
        category=model.category,
        content=model.content,
        summary=model.summary,
        symbol=model.symbol,
        importance=model.importance,
        created_at=model.created_at,
    )


def memories_from_models(models: list["TradingMemoryModel"]) -> list[MemoryEntry]:
    """
    Convert a list of TradingMemoryModel instances to MemoryEntry list.

    Args:
        models: List of TradingMemoryModel instances from database.

    Returns:
        List of MemoryEntry dataclasses for prompt injection.
    """
    return [memory_model_to_entry(m) for m in models]


async def fetch_relevant_memories(
    memory_repo: Any,
    query: str | None = None,
    symbol: str | None = None,
    categories: list[str] | None = None,
    min_importance: float = 0.3,
    limit: int = 20,
) -> list[MemoryEntry]:
    """
    Fetch relevant memories from the database for prompt injection.

    This function queries the MemoryRepository to get contextually relevant
    memories that should be included in the Claude system prompt.

    Args:
        memory_repo: MemoryRepository instance for database access.
        query: Optional text query for semantic search.
        symbol: Optional symbol to filter by.
        categories: Optional list of categories to include.
        min_importance: Minimum importance score (default 0.3).
        limit: Maximum memories to return (default 20).

    Returns:
        List of MemoryEntry objects ready for prompt injection.

    Usage:
        from backend.db.repositories.memory_repo import MemoryRepository

        memory_repo = MemoryRepository(session)
        memories = await fetch_relevant_memories(
            memory_repo,
            symbol="AAPL",
            categories=["decision", "pattern", "lesson"],
        )
        prompt = build_system_prompt(memories=memories)
    """
    memories = await memory_repo.search(
        query=query,
        symbol=symbol,
        min_importance=min_importance,
        limit=limit,
    )

    # Filter by categories if specified
    if categories:
        memories = [m for m in memories if m.category in categories]

    return memories_from_models(memories)


async def fetch_memories_for_analysis(
    memory_repo: Any,
    symbols: list[str] | None = None,
    include_general: bool = True,
    limit_per_category: int = 5,
) -> list[MemoryEntry]:
    """
    Fetch memories optimized for trade analysis context.

    Retrieves a balanced set of memories across categories:
    - Past decisions (especially for the given symbols)
    - Lessons learned from previous trades
    - Recognized patterns
    - User preferences
    - Market insights

    Args:
        memory_repo: MemoryRepository instance for database access.
        symbols: List of symbols being analyzed (for targeted memories).
        include_general: Include non-symbol-specific memories.
        limit_per_category: Max memories per category.

    Returns:
        List of MemoryEntry objects ready for prompt injection.
    """
    all_memories: list[MemoryEntry] = []
    categories = ["decision", "lesson", "pattern", "preference", "insight"]

    for category in categories:
        # Get category-specific memories
        category_memories = await memory_repo.get_by_category(
            category=category,
            limit=limit_per_category * 2,  # Fetch extra to filter
        )

        # Prioritize symbol-specific memories
        symbol_memories = []
        general_memories = []

        for mem in category_memories:
            if symbols and mem.symbol and mem.symbol.upper() in [s.upper() for s in symbols]:
                symbol_memories.append(mem)
            elif include_general and not mem.symbol:
                general_memories.append(mem)
            elif include_general:
                general_memories.append(mem)

        # Take symbol-specific first, then fill with general
        selected = symbol_memories[:limit_per_category]
        remaining_slots = limit_per_category - len(selected)
        if remaining_slots > 0:
            selected.extend(general_memories[:remaining_slots])

        all_memories.extend(memories_from_models(selected))

    return all_memories
