"""
Woden v2 — Daily Tracker

Tracks per-day API usage (tokens + estimated cost) and trade suggestion counts.
Persists to data/heartbeat_api_usage.json so state survives restarts.
"""

import json
import logging
import os
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

USAGE_FILE = Path("data/heartbeat_api_usage.json")

# Anthropic pricing (per million tokens) by model family
_MODEL_PRICING: dict[str, tuple[float, float]] = {
    "claude-opus-4": (5.00, 25.00),
    "claude-sonnet-4": (3.00, 15.00),
    "claude-haiku-4": (0.80, 4.00),
}


def _get_pricing() -> tuple[float, float]:
    """Return (input_cost, output_cost) per million tokens for the configured model."""
    from backend.config import config
    model = config.get("claude.model", "claude-sonnet-4-6")
    return _get_pricing_for_model(model)


def _get_pricing_for_model(model: str) -> tuple[float, float]:
    """Return (input_cost, output_cost) per million tokens for a specific model."""
    for prefix, pricing in _MODEL_PRICING.items():
        if model.startswith(prefix):
            return pricing
    return (3.00, 15.00)  # fallback to Sonnet


class DailyTracker:
    """
    Tracks daily API usage, spend, and trade suggestion counts.

    State is kept in memory and flushed to disk after each update
    so it survives process restarts.
    """

    def __init__(self, usage_file: Path | None = None):
        self._file = usage_file or USAGE_FILE
        self._data: dict[str, Any] = {}
        self._load()

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    def _load(self) -> None:
        """Load usage data from disk."""
        if self._file.exists():
            try:
                self._data = json.loads(self._file.read_text())
            except (json.JSONDecodeError, OSError) as e:
                logger.warning(f"Failed to load heartbeat usage file: {e}")
                self._data = {}
        else:
            self._data = {}

    def _save(self) -> None:
        """Flush current state to disk."""
        self._file.parent.mkdir(parents=True, exist_ok=True)
        try:
            self._file.write_text(json.dumps(self._data, indent=2, default=str))
        except OSError as e:
            logger.error(f"Failed to save heartbeat usage file: {e}")

    # ------------------------------------------------------------------
    # Day key helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _today_key() -> str:
        return date.today().isoformat()

    def _ensure_day(self, day: str | None = None) -> dict:
        """Ensure the day entry exists and return it."""
        key = day or self._today_key()
        if key not in self._data:
            self._data[key] = {
                "input_tokens": 0,
                "output_tokens": 0,
                "estimated_cost_usd": 0.0,
                "heartbeat_cycles": 0,
                "suggestions_count": 0,
                "cycles": [],
            }
        return self._data[key]

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def record_cycle(
        self,
        schedule_type: str,
        input_tokens: int,
        output_tokens: int,
        suggestions_found: int = 0,
        model: str | None = None,
    ) -> None:
        """Record a completed heartbeat cycle.

        Args:
            schedule_type: Heartbeat schedule or cycle type (e.g. "morning_scan", "mimir_verification").
            input_tokens: Input tokens consumed.
            output_tokens: Output tokens consumed.
            suggestions_found: Number of trade suggestions in this cycle.
            model: Model used for this cycle. When provided, uses model-specific
                   pricing instead of the configured default.
        """
        day = self._ensure_day()

        day["input_tokens"] += input_tokens
        day["output_tokens"] += output_tokens
        day["heartbeat_cycles"] += 1
        day["suggestions_count"] += suggestions_found

        # Estimate cost — use model-specific pricing when provided
        if model:
            input_rate, output_rate = _get_pricing_for_model(model)
        else:
            input_rate, output_rate = _get_pricing()
        cost = (
            (input_tokens / 1_000_000) * input_rate
            + (output_tokens / 1_000_000) * output_rate
        )
        day["estimated_cost_usd"] += cost

        # Append cycle detail (keep last 50 per day to limit file size)
        cycle_detail: dict[str, Any] = {
            "type": schedule_type,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "suggestions": suggestions_found,
            "cost_usd": round(cost, 4),
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        if model:
            cycle_detail["model"] = model
        day["cycles"].append(cycle_detail)
        if len(day["cycles"]) > 50:
            day["cycles"] = day["cycles"][-50:]

        self._save()

    def get_daily_spend(self) -> float:
        """Get today's estimated Claude API spend in USD."""
        day = self._ensure_day()
        return day["estimated_cost_usd"]

    def get_daily_suggestions(self) -> int:
        """Get today's trade suggestion count."""
        day = self._ensure_day()
        return day["suggestions_count"]

    def is_spend_limit_reached(self) -> bool:
        """Check if the daily spend limit has been reached."""
        return self.get_daily_spend() >= self.get_spend_limit()

    def get_spend_limit(self) -> float:
        """Get the configured daily spend limit (from config system / control panel)."""
        from backend.config import config
        limit = config.get("claude.daily_spend_limit")
        if limit is not None:
            return float(limit)
        # Fallback to env var (either naming convention)
        env_val = os.getenv("CLAUDE_DAILY_SPEND_LIMIT") or os.getenv("CLAUDE_DAILY_SPEND_LIMIT_USD")
        if env_val:
            return float(env_val)
        return 10.0

    def get_today_summary(self) -> dict[str, Any]:
        """Get a summary of today's usage."""
        day = self._ensure_day()
        return {
            "date": self._today_key(),
            "input_tokens": day["input_tokens"],
            "output_tokens": day["output_tokens"],
            "total_tokens": day["input_tokens"] + day["output_tokens"],
            "estimated_cost_usd": round(day["estimated_cost_usd"], 4),
            "spend_limit_usd": self.get_spend_limit(),
            "spend_limit_reached": self.is_spend_limit_reached(),
            "heartbeat_cycles": day["heartbeat_cycles"],
            "suggestions_count": day["suggestions_count"],
        }
