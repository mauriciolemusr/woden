"""
Woden Trading Assistant - Reflection Prompts

Generates and processes reflection prompts for persona evolution.
Uses Claude to analyze trading performance and suggest improvements.
"""

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import Enum
from typing import Optional, Any

from backend.persona.traits import Persona, TraitChange, RuleChange, RuleType

logger = logging.getLogger(__name__)


class ReflectionType(str, Enum):
    """Types of reflection."""
    POST_TRADE = "post_trade"
    WEEKLY = "weekly"
    MONTHLY = "monthly"
    PERFORMANCE_TRIGGERED = "performance_triggered"
    MANUAL = "manual"


@dataclass
class TradeReflectionContext:
    """Context for reflecting on a single trade."""
    symbol: str
    side: str
    entry_price: float
    exit_price: float
    pnl: float
    pnl_percent: float
    strategy: str
    hold_duration_days: float
    entry_reasoning: str
    exit_reasoning: str
    market_conditions: dict
    was_stopped_out: bool = False
    hit_target: bool = False


@dataclass
class PerformanceContext:
    """Context for performance-based reflection."""
    period_start: datetime
    period_end: datetime
    total_trades: int
    wins: int
    losses: int
    total_pnl: float
    best_trade: Optional[dict] = None
    worst_trade: Optional[dict] = None
    strategy_breakdown: dict = None
    rule_adherence: dict = None
    missed_opportunities: list = None


@dataclass
class ReflectionResult:
    """Result of a reflection session."""
    reflection_type: ReflectionType
    timestamp: datetime
    summary: str
    trait_suggestions: list[dict]
    rule_suggestions: list[dict]
    confidence_adjustments: list[dict]
    insights: list[str]
    requires_human_approval: bool = False
    raw_analysis: str = ""


class ReflectionPromptBuilder:
    """Builds prompts for reflection sessions."""

    SYSTEM_PROMPT = """You are Woden's self-reflection system. Your role is to analyze trading performance and suggest improvements to Woden's trading persona.

You must respond in a structured JSON format with the following sections:
- summary: A brief summary of your analysis
- trait_suggestions: List of suggested trait changes with trait_name, delta (-0.1 to 0.1), and reason
- rule_suggestions: List of suggested rule changes with action (add/modify/deactivate), rule details, and reason
- confidence_adjustments: List of strategy confidence changes with strategy_id, suggested_change, and reason
- insights: List of key insights from this analysis

IMPORTANT CONSTRAINTS:
- Trait changes must be between -0.1 and 0.1 per suggestion
- Be conservative with changes - only suggest when evidence is strong
- Consider the long-term impact, not just recent performance
- Prioritize risk management over returns
- Never suggest removing all risk rules

Current persona version: {persona_version}
Current traits: {traits}
Active rules: {rules}
"""

    def build_post_trade_prompt(
        self,
        persona: Persona,
        trade_context: TradeReflectionContext,
    ) -> str:
        """Build a prompt for post-trade reflection."""
        system = self._get_system_prompt(persona)

        user_prompt = f"""Analyze this completed trade and suggest improvements:

## Trade Details
- Symbol: {trade_context.symbol}
- Side: {trade_context.side}
- Entry: ${trade_context.entry_price:.2f}
- Exit: ${trade_context.exit_price:.2f}
- P&L: ${trade_context.pnl:.2f} ({trade_context.pnl_percent:.1%})
- Strategy: {trade_context.strategy}
- Duration: {trade_context.hold_duration_days:.1f} days
- Stopped out: {trade_context.was_stopped_out}
- Hit target: {trade_context.hit_target}

## Entry Reasoning
{trade_context.entry_reasoning}

## Exit Reasoning
{trade_context.exit_reasoning}

## Market Conditions
{self._format_market_conditions(trade_context.market_conditions)}

## Questions to Consider
1. Was the entry timing appropriate given the market conditions?
2. Was the position size appropriate for the risk level?
3. Were the stop loss and take profit levels optimal?
4. What could be improved for similar setups in the future?
5. Should any rules be added or modified based on this trade?

Respond with your structured analysis in JSON format.
"""
        return {"system": system, "user": user_prompt}

    def build_weekly_prompt(
        self,
        persona: Persona,
        performance: PerformanceContext,
    ) -> str:
        """Build a prompt for weekly reflection."""
        system = self._get_system_prompt(persona)

        user_prompt = f"""Perform a weekly trading review and suggest improvements:

## Period
{performance.period_start.strftime('%Y-%m-%d')} to {performance.period_end.strftime('%Y-%m-%d')}

## Performance Summary
- Total Trades: {performance.total_trades}
- Wins: {performance.wins}
- Losses: {performance.losses}
- Win Rate: {performance.wins / performance.total_trades:.1%} if performance.total_trades > 0 else "N/A"
- Total P&L: ${performance.total_pnl:.2f}

## Best Trade
{self._format_trade_summary(performance.best_trade)}

## Worst Trade
{self._format_trade_summary(performance.worst_trade)}

## Strategy Breakdown
{self._format_strategy_breakdown(performance.strategy_breakdown)}

## Rule Adherence
{self._format_rule_adherence(performance.rule_adherence)}

## Missed Opportunities
{self._format_missed_opportunities(performance.missed_opportunities)}

## Questions to Consider
1. Which strategies performed best and why?
2. Were there patterns in losing trades?
3. Is the current risk tolerance appropriate?
4. Are there any rules that should be added, modified, or removed?
5. What adjustments would improve next week's performance?

Respond with your structured analysis in JSON format.
"""
        return {"system": system, "user": user_prompt}

    def build_performance_triggered_prompt(
        self,
        persona: Persona,
        trigger_reason: str,
        recent_trades: list[dict],
        current_drawdown: float,
    ) -> str:
        """Build a prompt for performance-triggered reflection."""
        system = self._get_system_prompt(persona)

        user_prompt = f"""URGENT: Performance-triggered reflection needed.

## Trigger Reason
{trigger_reason}

## Current Status
- Current Drawdown: {current_drawdown:.1%}

## Recent Trades
{self._format_recent_trades(recent_trades)}

## Current Persona
Traits:
{self._format_traits(persona.traits)}

Active Rules:
{self._format_rules_list(persona.get_active_rules())}

## Questions to Consider
1. What is causing the underperformance?
2. Should risk tolerance be reduced?
3. Are the current strategies appropriate for market conditions?
4. What emergency adjustments are needed?
5. Should trading be paused until conditions improve?

This requires careful analysis as changes may need human approval.
Respond with your structured analysis in JSON format.
"""
        return {"system": system, "user": user_prompt}

    def _get_system_prompt(self, persona: Persona) -> str:
        """Get the system prompt with persona context."""
        return self.SYSTEM_PROMPT.format(
            persona_version=persona.version,
            traits=self._format_traits(persona.traits),
            rules=self._format_rules_list(persona.get_active_rules()),
        )

    def _format_traits(self, traits) -> str:
        """Format traits for prompt."""
        return "\n".join(
            f"  - {k}: {v:.2f}"
            for k, v in traits.model_dump().items()
        )

    def _format_rules_list(self, rules) -> str:
        """Format rules list for prompt."""
        if not rules:
            return "  (none)"
        return "\n".join(
            f"  - [{r.type.value}] {r.text}"
            for r in rules
        )

    def _format_market_conditions(self, conditions: dict) -> str:
        """Format market conditions for prompt."""
        if not conditions:
            return "  (not available)"
        return "\n".join(f"  - {k}: {v}" for k, v in conditions.items())

    def _format_trade_summary(self, trade: Optional[dict]) -> str:
        """Format a single trade summary."""
        if not trade:
            return "  (none)"
        return f"""  Symbol: {trade.get('symbol', 'N/A')}
  P&L: ${trade.get('pnl', 0):.2f}
  Strategy: {trade.get('strategy', 'N/A')}"""

    def _format_strategy_breakdown(self, breakdown: Optional[dict]) -> str:
        """Format strategy performance breakdown."""
        if not breakdown:
            return "  (not available)"
        lines = []
        for strategy, stats in breakdown.items():
            lines.append(
                f"  {strategy}: {stats.get('trades', 0)} trades, "
                f"${stats.get('pnl', 0):.2f} P&L"
            )
        return "\n".join(lines) if lines else "  (none)"

    def _format_rule_adherence(self, adherence: Optional[dict]) -> str:
        """Format rule adherence stats."""
        if not adherence:
            return "  (not tracked)"
        lines = []
        for rule_id, stats in adherence.items():
            lines.append(
                f"  {rule_id}: {stats.get('followed', 0)} followed, "
                f"{stats.get('violated', 0)} violated"
            )
        return "\n".join(lines) if lines else "  (all rules followed)"

    def _format_missed_opportunities(self, missed: Optional[list]) -> str:
        """Format missed opportunities."""
        if not missed:
            return "  (none identified)"
        return "\n".join(f"  - {m}" for m in missed[:5])  # Top 5

    def _format_recent_trades(self, trades: list[dict]) -> str:
        """Format recent trades list."""
        if not trades:
            return "  (no recent trades)"
        lines = []
        for trade in trades[:10]:  # Last 10
            lines.append(
                f"  - {trade.get('symbol')}: ${trade.get('pnl', 0):.2f} "
                f"({trade.get('strategy', 'N/A')})"
            )
        return "\n".join(lines)


class ReflectionProcessor:
    """Processes reflection results and validates suggestions."""

    def __init__(
        self,
        max_trait_change: float = 0.1,
        max_suggestions_per_reflection: int = 3,
    ):
        """
        Initialize the processor.

        Args:
            max_trait_change: Maximum allowed trait change per suggestion
            max_suggestions_per_reflection: Max number of changes to apply
        """
        self.max_trait_change = max_trait_change
        self.max_suggestions_per_reflection = max_suggestions_per_reflection

    def parse_response(self, response_text: str) -> ReflectionResult:
        """
        Parse the AI response into a ReflectionResult.

        Args:
            response_text: Raw response from Claude

        Returns:
            Parsed ReflectionResult
        """
        import json

        # Try to extract JSON from response
        try:
            # Look for JSON block
            if "```json" in response_text:
                start = response_text.find("```json") + 7
                end = response_text.find("```", start)
                json_str = response_text[start:end].strip()
            elif "{" in response_text:
                # Find the JSON object
                start = response_text.find("{")
                end = response_text.rfind("}") + 1
                json_str = response_text[start:end]
            else:
                raise ValueError("No JSON found in response")

            data = json.loads(json_str)

        except (json.JSONDecodeError, ValueError) as e:
            logger.warning(f"Failed to parse reflection response: {e}")
            return ReflectionResult(
                reflection_type=ReflectionType.MANUAL,
                timestamp=datetime.utcnow(),
                summary="Failed to parse reflection response",
                trait_suggestions=[],
                rule_suggestions=[],
                confidence_adjustments=[],
                insights=[],
                raw_analysis=response_text,
            )

        # Validate and constrain suggestions
        trait_suggestions = self._validate_trait_suggestions(
            data.get("trait_suggestions", [])
        )
        rule_suggestions = self._validate_rule_suggestions(
            data.get("rule_suggestions", [])
        )
        confidence_adjustments = self._validate_confidence_adjustments(
            data.get("confidence_adjustments", [])
        )

        # Check if human approval is needed
        requires_approval = self._check_requires_approval(
            trait_suggestions, rule_suggestions
        )

        return ReflectionResult(
            reflection_type=ReflectionType.WEEKLY,  # Default, caller should set
            timestamp=datetime.utcnow(),
            summary=data.get("summary", ""),
            trait_suggestions=trait_suggestions[:self.max_suggestions_per_reflection],
            rule_suggestions=rule_suggestions[:self.max_suggestions_per_reflection],
            confidence_adjustments=confidence_adjustments,
            insights=data.get("insights", [])[:10],
            requires_human_approval=requires_approval,
            raw_analysis=response_text,
        )

    def _validate_trait_suggestions(
        self, suggestions: list[dict]
    ) -> list[dict]:
        """Validate and constrain trait suggestions."""
        validated = []
        for s in suggestions:
            if not isinstance(s, dict):
                continue

            trait_name = s.get("trait_name", "")
            delta = s.get("delta", 0)
            reason = s.get("reason", "")

            # Validate trait name
            valid_traits = [
                "risk_tolerance", "patience", "adaptability",
                "confidence_threshold", "decisiveness", "discipline"
            ]
            if trait_name not in valid_traits:
                continue

            # Constrain delta
            delta = max(-self.max_trait_change, min(self.max_trait_change, delta))

            validated.append({
                "trait_name": trait_name,
                "delta": delta,
                "reason": reason,
            })

        return validated

    def _validate_rule_suggestions(
        self, suggestions: list[dict]
    ) -> list[dict]:
        """Validate rule suggestions."""
        validated = []
        for s in suggestions:
            if not isinstance(s, dict):
                continue

            action = s.get("action", "")
            if action not in ["add", "modify", "deactivate"]:
                continue

            validated.append({
                "action": action,
                "rule_id": s.get("rule_id", ""),
                "text": s.get("text", ""),
                "type": s.get("type", "execution"),
                "reason": s.get("reason", ""),
            })

        return validated

    def _validate_confidence_adjustments(
        self, adjustments: list[dict]
    ) -> list[dict]:
        """Validate confidence adjustments."""
        validated = []
        for a in adjustments:
            if not isinstance(a, dict):
                continue

            strategy_id = a.get("strategy_id", "")
            if not strategy_id:
                continue

            change = a.get("suggested_change", 0)
            change = max(-0.1, min(0.1, change))  # Constrain to +-10%

            validated.append({
                "strategy_id": strategy_id,
                "suggested_change": change,
                "reason": a.get("reason", ""),
            })

        return validated

    def _check_requires_approval(
        self,
        trait_suggestions: list[dict],
        rule_suggestions: list[dict],
    ) -> bool:
        """Check if changes require human approval."""
        # Large trait changes
        for s in trait_suggestions:
            if abs(s.get("delta", 0)) > 0.05:  # >5% change
                return True

        # Rule additions/removals
        for s in rule_suggestions:
            if s.get("action") in ["add", "deactivate"]:
                return True

        return False


class ReflectionScheduler:
    """Manages reflection scheduling."""

    def __init__(
        self,
        min_hours_between: int = 24,
        weekly_day: str = "friday",
        weekly_time: str = "17:00",
    ):
        self.min_hours_between = min_hours_between
        self.weekly_day = weekly_day
        self.weekly_time = weekly_time
        self._last_reflection: Optional[datetime] = None

    def can_reflect(self) -> tuple[bool, str]:
        """Check if enough time has passed since last reflection."""
        if self._last_reflection is None:
            return (True, "")

        hours_since = (datetime.utcnow() - self._last_reflection).total_seconds() / 3600
        if hours_since < self.min_hours_between:
            return (
                False,
                f"Only {hours_since:.1f} hours since last reflection, "
                f"need {self.min_hours_between}"
            )

        return (True, "")

    def record_reflection(self) -> None:
        """Record that a reflection was performed."""
        self._last_reflection = datetime.utcnow()

    def is_weekly_time(self) -> bool:
        """Check if it's time for weekly reflection."""
        now = datetime.utcnow()
        day_name = now.strftime("%A").lower()

        if day_name != self.weekly_day:
            return False

        # Parse weekly time
        hour, minute = map(int, self.weekly_time.split(":"))
        return now.hour == hour and now.minute < minute + 30

    def next_weekly_reflection(self) -> datetime:
        """Calculate the next scheduled weekly reflection."""
        now = datetime.utcnow()
        days_ahead = {
            "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3,
            "friday": 4, "saturday": 5, "sunday": 6
        }

        target_day = days_ahead.get(self.weekly_day, 4)  # Default Friday
        current_day = now.weekday()

        days_until = (target_day - current_day) % 7
        if days_until == 0:
            # Check if we've already passed the time today
            hour, minute = map(int, self.weekly_time.split(":"))
            if now.hour > hour or (now.hour == hour and now.minute >= minute):
                days_until = 7

        next_date = now + timedelta(days=days_until)
        hour, minute = map(int, self.weekly_time.split(":"))
        return next_date.replace(hour=hour, minute=minute, second=0, microsecond=0)
