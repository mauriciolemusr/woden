"""
Woden Trading Assistant - Evolution Engine

Orchestrates the self-evolution process including:
- Triggering reflections
- Processing reflection results
- Applying changes with guardrail enforcement
- Managing rollbacks

CRITICAL: All changes MUST go through guardrails before application.
"""

import logging
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional, Callable

from backend.persona.traits import (
    Persona,
    TraitChange,
    RuleChange,
    PersonaEvolutionEvent,
    RuleType,
)
from backend.persona.manager import PersonaManager
from backend.persona.snapshot import PersonaSnapshotManager, create_snapshot_callback
from backend.evolution.confidence import ConfidenceScorer
from backend.evolution.rules import RuleManager
from backend.evolution.reflection import (
    ReflectionType,
    ReflectionResult,
    ReflectionPromptBuilder,
    ReflectionProcessor,
    ReflectionScheduler,
    TradeReflectionContext,
    PerformanceContext,
)
from backend.evolution.guardrails import (
    EvolutionGuardrails,
    GuardrailConfig,
    GuardrailCheckResult,
)

logger = logging.getLogger(__name__)


class EvolutionEngine:
    """
    Orchestrates the persona evolution process.

    This is the main entry point for all evolution-related operations.
    It coordinates between:
    - PersonaManager (current persona state)
    - SnapshotManager (version history)
    - ConfidenceScorer (strategy confidence)
    - RuleManager (rule performance)
    - ReflectionProcessor (AI-driven reflection)
    - EvolutionGuardrails (safety enforcement)

    Evolution Flow:
    1. Trigger (post-trade, weekly, performance-based)
    2. Gather context (trades, performance, patterns)
    3. Generate reflection (via Claude)
    4. Process suggestions
    5. Validate against guardrails
    6. Apply changes (with human approval if required)
    7. Log evolution event
    8. Monitor performance for potential rollback
    """

    def __init__(
        self,
        config_path: Path,
        memory_path: Path,
        ai_client: Optional[object] = None,
    ):
        """
        Initialize the evolution engine.

        Args:
            config_path: Path to config/ directory
            memory_path: Path to .woden-memory/ directory
            ai_client: Claude API client for reflections (optional)
        """
        self.config_path = config_path
        self.memory_path = memory_path
        self.ai_client = ai_client

        # Initialize components
        self._init_components()

        # State tracking
        self._last_reflection: Optional[datetime] = None
        self._reflections_this_week: int = 0
        self._pending_changes: list[dict] = []
        self._last_evolution_version: int = 0
        self._pnl_since_last_evolution: float = 0.0
        self._trades_since_last_evolution: int = 0

    def _init_components(self) -> None:
        """Initialize all sub-components."""
        persona_memory_path = self.memory_path / "persona"
        guardrails_config_path = self.config_path / "guardrails.yaml"
        persona_config_path = self.config_path / "persona.yaml"

        # Guardrails (must be first - enforces safety)
        self.guardrail_config = GuardrailConfig.from_yaml(guardrails_config_path)
        self.guardrails = EvolutionGuardrails(config=self.guardrail_config)

        # Snapshot manager
        self.snapshot_manager = PersonaSnapshotManager(
            memory_path=persona_memory_path,
            max_snapshots=self.guardrail_config.max_snapshots_to_keep if hasattr(self.guardrail_config, 'max_snapshots_to_keep') else 100,
        )

        # Persona manager with snapshot callback
        self.persona_manager = PersonaManager(
            config_path=persona_config_path,
            memory_path=persona_memory_path,
            snapshot_callback=create_snapshot_callback(self.snapshot_manager),
        )

        # Confidence scorer
        self.confidence_scorer = ConfidenceScorer(
            memory_path=persona_memory_path,
            min_confidence=0.2,
            max_confidence=0.95,
            max_change_per_cycle=self.guardrail_config.max_confidence_change_per_cycle,
            min_trades_for_adjustment=self.guardrail_config.min_trades_before_adjustment,
        )
        self.confidence_scorer.load()

        # Rule manager
        self.rule_manager = RuleManager(
            memory_path=persona_memory_path,
            max_rules=20,
            max_changes_per_week=self.guardrail_config.max_rule_changes_per_week,
        )
        self.rule_manager.load()

        # Reflection components
        self.prompt_builder = ReflectionPromptBuilder()
        self.reflection_processor = ReflectionProcessor(
            max_trait_change=self.guardrail_config.max_confidence_change_per_cycle,
        )
        self.reflection_scheduler = ReflectionScheduler(
            min_hours_between=24,
            weekly_day="friday",
            weekly_time="17:00",
        )

    @property
    def persona(self) -> Persona:
        """Get the current persona."""
        return self.persona_manager.persona

    def trigger_post_trade_reflection(
        self,
        trade_context: TradeReflectionContext,
    ) -> Optional[ReflectionResult]:
        """
        Trigger reflection after a trade completes.

        Args:
            trade_context: Context about the completed trade

        Returns:
            ReflectionResult if reflection was performed
        """
        if not self.persona.learning.reflect_after_every_trade:
            return None

        # Check if reflection is allowed
        can_reflect, violations = self._check_reflection_allowed()
        if not can_reflect:
            logger.info(f"Post-trade reflection skipped: {violations}")
            return None

        # Record trade in confidence scorer
        self.confidence_scorer.record_trade(
            strategy_id=trade_context.strategy,
            pnl=trade_context.pnl,
            is_win=trade_context.pnl > 0,
        )
        self._pnl_since_last_evolution += trade_context.pnl
        self._trades_since_last_evolution += 1

        # Check if rollback is needed
        if self._check_rollback_needed():
            return None

        # Build reflection prompt
        prompt_data = self.prompt_builder.build_post_trade_prompt(
            self.persona, trade_context
        )

        # Get reflection from AI
        result = self._perform_reflection(
            prompt_data, ReflectionType.POST_TRADE
        )

        if result:
            self._process_reflection_result(result)

        return result

    def trigger_weekly_reflection(
        self,
        performance: PerformanceContext,
    ) -> Optional[ReflectionResult]:
        """
        Trigger weekly reflection session.

        Args:
            performance: Performance context for the week

        Returns:
            ReflectionResult if reflection was performed
        """
        if not self.persona.learning.weekly_reflection_enabled:
            return None

        # Check if reflection is allowed
        can_reflect, violations = self._check_reflection_allowed()
        if not can_reflect:
            logger.warning(f"Weekly reflection blocked: {violations}")
            return None

        # Build reflection prompt
        prompt_data = self.prompt_builder.build_weekly_prompt(
            self.persona, performance
        )

        # Get reflection from AI
        result = self._perform_reflection(
            prompt_data, ReflectionType.WEEKLY
        )

        if result:
            self._process_reflection_result(result)

        return result

    def trigger_performance_reflection(
        self,
        trigger_reason: str,
        recent_trades: list[dict],
        current_drawdown: float,
    ) -> Optional[ReflectionResult]:
        """
        Trigger urgent reflection due to performance issues.

        Args:
            trigger_reason: Why this reflection was triggered
            recent_trades: Recent trade history
            current_drawdown: Current drawdown percentage

        Returns:
            ReflectionResult if reflection was performed
        """
        # Build reflection prompt
        prompt_data = self.prompt_builder.build_performance_triggered_prompt(
            self.persona, trigger_reason, recent_trades, current_drawdown
        )

        # Get reflection from AI
        result = self._perform_reflection(
            prompt_data, ReflectionType.PERFORMANCE_TRIGGERED
        )

        if result:
            # Performance-triggered reflections always require approval
            result.requires_human_approval = True
            self._process_reflection_result(result)

        return result

    def _check_reflection_allowed(self) -> tuple[bool, str]:
        """Check if a reflection is currently allowed."""
        allowed, reason = self.reflection_scheduler.can_reflect()
        if not allowed:
            return (False, reason)
        return (True, "")

    def _perform_reflection(
        self,
        prompt_data: dict,
        reflection_type: ReflectionType,
    ) -> Optional[ReflectionResult]:
        """
        Perform a reflection using the AI client.

        Args:
            prompt_data: System and user prompts
            reflection_type: Type of reflection

        Returns:
            ReflectionResult or None if AI not available
        """
        if self.ai_client is None:
            logger.warning("AI client not available for reflection")
            return None

        try:
            # Call Claude API
            response = self.ai_client.messages.create(
                model="claude-sonnet-4-20250514",
                max_tokens=2000,
                system=prompt_data["system"],
                messages=[{"role": "user", "content": prompt_data["user"]}],
            )

            # Extract response text
            response_text = response.content[0].text

            # Process response
            result = self.reflection_processor.parse_response(response_text)
            result.reflection_type = reflection_type

            # Record that reflection occurred
            self.reflection_scheduler.record_reflection()
            self._last_reflection = datetime.utcnow()
            self._reflections_this_week += 1

            logger.info(f"Completed {reflection_type.value} reflection")
            return result

        except Exception as e:
            logger.error(f"Reflection failed: {e}")
            return None

    def _process_reflection_result(self, result: ReflectionResult) -> None:
        """
        Process a reflection result and queue changes.

        Args:
            result: The reflection result to process
        """
        # Log the reflection
        self.snapshot_manager.log_evolution_event(
            PersonaEvolutionEvent(
                id=f"reflection_{uuid.uuid4().hex[:8]}",
                persona_version_before=self.persona.version,
                persona_version_after=self.persona.version,  # Updated after changes
                trigger=result.reflection_type.value,
                summary=result.summary,
                approved=False,
            )
        )

        # Queue trait suggestions
        for suggestion in result.trait_suggestions:
            self._queue_trait_change(
                trait_name=suggestion["trait_name"],
                delta=suggestion["delta"],
                reason=suggestion["reason"],
                requires_approval=result.requires_human_approval,
            )

        # Queue rule suggestions
        for suggestion in result.rule_suggestions:
            self._queue_rule_change(
                action=suggestion["action"],
                rule_id=suggestion.get("rule_id", ""),
                text=suggestion.get("text", ""),
                rule_type=suggestion.get("type", "execution"),
                reason=suggestion["reason"],
                requires_approval=result.requires_human_approval,
            )

        # Update confidence scores
        for adjustment in result.confidence_adjustments:
            self._apply_confidence_adjustment(
                strategy_id=adjustment["strategy_id"],
                change=adjustment["suggested_change"],
                reason=adjustment["reason"],
            )

        # Apply queued changes if no approval required
        if not result.requires_human_approval:
            self._apply_pending_changes()

    def _queue_trait_change(
        self,
        trait_name: str,
        delta: float,
        reason: str,
        requires_approval: bool,
    ) -> None:
        """Queue a trait change for application."""
        # Check guardrails first
        current_value = self.persona_manager.get_trait_value(trait_name)
        result = self.guardrails.check_trait_change(
            trait_name, current_value, delta
        )

        if not result.passed:
            logger.warning(
                f"Trait change blocked: {trait_name} delta={delta}, "
                f"violations={[v.message for v in result.violations]}"
            )
            return

        # Use clamped value if available
        actual_delta = result.clamped_values.get(trait_name, delta)
        if trait_name in result.clamped_values:
            actual_delta = result.clamped_values[trait_name] - current_value

        self._pending_changes.append({
            "type": "trait",
            "trait_name": trait_name,
            "delta": actual_delta,
            "reason": reason,
            "requires_approval": requires_approval or result.requires_human_approval,
        })

    def _queue_rule_change(
        self,
        action: str,
        rule_id: str,
        text: str,
        rule_type: str,
        reason: str,
        requires_approval: bool,
    ) -> None:
        """Queue a rule change for application."""
        # Check guardrails
        result = self.guardrails.check_rule_change()

        if not result.passed:
            logger.warning(
                f"Rule change blocked: {action} {rule_id}, "
                f"violations={[v.message for v in result.violations]}"
            )
            return

        self._pending_changes.append({
            "type": "rule",
            "action": action,
            "rule_id": rule_id or self.rule_manager.generate_rule_id(),
            "text": text,
            "rule_type": rule_type,
            "reason": reason,
            "requires_approval": requires_approval or result.requires_human_approval,
        })

    def _apply_confidence_adjustment(
        self,
        strategy_id: str,
        change: float,
        reason: str,
    ) -> None:
        """Apply a confidence score adjustment."""
        current = self.confidence_scorer.get_confidence(strategy_id)
        proposed = current + change

        # Check guardrails
        result = self.guardrails.check_confidence_change(
            strategy_id, current, proposed,
            self.confidence_scorer.get_stats(strategy_id).total_trades
            if self.confidence_scorer.get_stats(strategy_id) else 0
        )

        if not result.passed:
            logger.warning(
                f"Confidence change blocked: {strategy_id}, "
                f"violations={[v.message for v in result.violations]}"
            )
            return

        # Apply with clamping
        final_confidence = result.clamped_values.get("confidence", proposed)
        old, new = self.confidence_scorer.update_confidence(strategy_id, force=True)

        logger.info(
            f"Confidence adjusted: {strategy_id} {old:.3f} -> {new:.3f} ({reason})"
        )

    def _apply_pending_changes(self) -> None:
        """Apply all pending changes that don't require approval."""
        changes_to_apply = [
            c for c in self._pending_changes if not c["requires_approval"]
        ]

        if not changes_to_apply:
            return

        trait_changes = []
        rule_changes = []

        for change in changes_to_apply:
            if change["type"] == "trait":
                trait_change = self.persona_manager.apply_trait_change(
                    trait_name=change["trait_name"],
                    delta=change["delta"],
                    reason=change["reason"],
                )
                trait_changes.append(trait_change)
                self.guardrails.record_trait_change(
                    change["trait_name"], change["delta"]
                )

            elif change["type"] == "rule":
                if change["action"] == "add":
                    rule_change = self.persona_manager.add_rule(
                        rule_id=change["rule_id"],
                        text=change["text"],
                        rule_type=RuleType(change["rule_type"]),
                        reason=change["reason"],
                    )
                    rule_changes.append(rule_change)
                elif change["action"] == "deactivate":
                    rule_change = self.persona_manager.deactivate_rule(
                        rule_id=change["rule_id"],
                        reason=change["reason"],
                    )
                    rule_changes.append(rule_change)
                elif change["action"] == "modify":
                    rule_change = self.persona_manager.modify_rule(
                        rule_id=change["rule_id"],
                        new_text=change["text"],
                        reason=change["reason"],
                    )
                    rule_changes.append(rule_change)

                self.guardrails.record_rule_change()
                self.rule_manager.record_change(rule_change)

        # Clear applied changes
        self._pending_changes = [
            c for c in self._pending_changes if c["requires_approval"]
        ]

        # Reset evolution tracking
        self._last_evolution_version = self.persona.version
        self._pnl_since_last_evolution = 0.0
        self._trades_since_last_evolution = 0

        logger.info(
            f"Applied {len(trait_changes)} trait changes, "
            f"{len(rule_changes)} rule changes"
        )

    def apply_approved_changes(self, approved_by: str) -> int:
        """
        Apply changes that were waiting for human approval.

        Args:
            approved_by: Identifier of who approved the changes

        Returns:
            Number of changes applied
        """
        pending_count = len([c for c in self._pending_changes if c["requires_approval"]])

        if pending_count == 0:
            return 0

        # Mark all as approved and apply
        for change in self._pending_changes:
            if change["requires_approval"]:
                change["requires_approval"] = False
                change["approved_by"] = approved_by

        self._apply_pending_changes()
        return pending_count

    def reject_pending_changes(self, reason: str) -> int:
        """
        Reject all pending changes.

        Args:
            reason: Why the changes were rejected

        Returns:
            Number of changes rejected
        """
        pending_count = len([c for c in self._pending_changes if c["requires_approval"]])
        self._pending_changes = [
            c for c in self._pending_changes if not c["requires_approval"]
        ]

        logger.info(f"Rejected {pending_count} pending changes: {reason}")
        return pending_count

    def get_pending_changes(self) -> list[dict]:
        """Get all pending changes waiting for approval."""
        return [c for c in self._pending_changes if c["requires_approval"]]

    def _check_rollback_needed(self) -> bool:
        """Check if a rollback is needed due to poor performance."""
        should_rollback = self.guardrails.should_rollback(
            self._pnl_since_last_evolution
        )

        if should_rollback:
            logger.warning(
                f"Rollback triggered: P&L since evolution = "
                f"{self._pnl_since_last_evolution:.2f}"
            )
            self._perform_rollback()
            return True

        return False

    def _perform_rollback(self) -> bool:
        """Rollback to the previous persona version."""
        previous_version = self._last_evolution_version - 1
        if previous_version < 1:
            logger.error("Cannot rollback: no previous version")
            return False

        success = self.persona_manager.rollback_to_version(previous_version)
        if success:
            # Reset tracking
            self._pnl_since_last_evolution = 0.0
            self._trades_since_last_evolution = 0
            self._last_evolution_version = previous_version

            logger.info(f"Rolled back to version {previous_version}")

        return success

    def get_evolution_summary(self) -> dict:
        """Get a summary of current evolution state."""
        return {
            "persona_version": self.persona.version,
            "last_reflection": self._last_reflection.isoformat() if self._last_reflection else None,
            "reflections_this_week": self._reflections_this_week,
            "pending_changes": len(self.get_pending_changes()),
            "pnl_since_evolution": self._pnl_since_last_evolution,
            "trades_since_evolution": self._trades_since_last_evolution,
            "next_weekly_reflection": self.reflection_scheduler.next_weekly_reflection().isoformat(),
        }

    def get_confidence_summary(self) -> str:
        """Get strategy confidence summary."""
        return self.confidence_scorer.get_summary()

    def get_rules_summary(self) -> str:
        """Get active rules summary."""
        return self.persona_manager.get_rules_summary()
