"""
Woden Trading Assistant - Response Extractor

This module extracts structured data from Claude's responses.
It handles:
- JSON extraction from mixed content
- Malformed JSON recovery
- Schema validation
- Confidence score normalization
"""

import json
import logging
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

logger = logging.getLogger(__name__)


class ExtractionError(Exception):
    """Error during response extraction."""
    pass


class ValidationError(ExtractionError):
    """Extracted data failed validation."""
    pass


@dataclass
class TradeRecommendation:
    """Validated trade recommendation."""
    symbol: str
    action: str  # BUY, SELL, HOLD
    confidence: float
    entry_price: Decimal | None = None
    stop_loss: Decimal | None = None
    take_profit: Decimal | None = None
    position_size_pct: float = 0.05
    strategy: str = "unknown"
    thesis: str = ""
    catalysts: list[str] = field(default_factory=list)
    risks: list[str] = field(default_factory=list)
    timeframe: str = "unknown"


@dataclass
class AnalysisResult:
    """Validated analysis result."""
    market_summary: str
    recommendations: list[TradeRecommendation]
    overall_confidence: float
    raw_response: str
    extraction_warnings: list[str] = field(default_factory=list)


class ResponseExtractor:
    """
    Extracts and validates structured data from Claude responses.

    Handles various response formats:
    - Pure JSON
    - JSON in markdown code blocks
    - Mixed text with embedded JSON
    - Partial/malformed JSON

    Usage:
        extractor = ResponseExtractor()
        result = extractor.extract_analysis(response.content)
    """

    # Patterns for JSON extraction
    JSON_BLOCK_PATTERN = re.compile(r"```(?:json)?\s*\n?(.*?)\n?```", re.DOTALL)
    JSON_OBJECT_PATTERN = re.compile(r"\{[\s\S]*\}", re.MULTILINE)

    # Valid actions
    VALID_ACTIONS = {"BUY", "SELL", "HOLD", "CLOSE", "REDUCE", "ADD"}

    def __init__(
        self,
        min_confidence: float = 0.0,
        max_confidence: float = 1.0,
        require_stop_loss: bool = True,
        default_position_size: float = 0.05,
    ):
        """
        Initialize the extractor.

        Args:
            min_confidence: Minimum valid confidence score.
            max_confidence: Maximum valid confidence score.
            require_stop_loss: Whether stop loss is required for BUY recommendations.
            default_position_size: Default position size if not specified.
        """
        self.min_confidence = min_confidence
        self.max_confidence = max_confidence
        self.require_stop_loss = require_stop_loss
        self.default_position_size = default_position_size

    def _find_json(self, text: str) -> str | None:
        """
        Find JSON content in text.

        Tries multiple strategies:
        1. JSON in code blocks
        2. Raw JSON object
        3. First { to last }
        """
        # Try code block first
        match = self.JSON_BLOCK_PATTERN.search(text)
        if match:
            return match.group(1).strip()

        # Try finding JSON object
        match = self.JSON_OBJECT_PATTERN.search(text)
        if match:
            return match.group(0)

        # Try first { to last }
        first_brace = text.find("{")
        last_brace = text.rfind("}")
        if first_brace != -1 and last_brace > first_brace:
            return text[first_brace : last_brace + 1]

        return None

    def _fix_common_json_issues(self, json_str: str) -> str:
        """Fix common JSON formatting issues."""
        # Remove trailing commas before ] or }
        json_str = re.sub(r",\s*([}\]])", r"\1", json_str)

        # Fix unquoted keys
        json_str = re.sub(r"(\{|\,)\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*:", r'\1 "\2":', json_str)

        # Fix single quotes to double quotes (careful with apostrophes)
        # Only replace single quotes that look like string delimiters
        json_str = re.sub(r":\s*'([^']*)'", r': "\1"', json_str)
        json_str = re.sub(r"\[\s*'([^']*)'", r'[ "\1"', json_str)

        # Fix None/True/False to JSON equivalents
        json_str = re.sub(r"\bNone\b", "null", json_str)
        json_str = re.sub(r"\bTrue\b", "true", json_str)
        json_str = re.sub(r"\bFalse\b", "false", json_str)

        # Remove comments
        json_str = re.sub(r"//.*$", "", json_str, flags=re.MULTILINE)

        return json_str

    def _parse_json(self, text: str) -> dict[str, Any]:
        """
        Parse JSON from text with error recovery.

        Args:
            text: Text potentially containing JSON.

        Returns:
            Parsed JSON as dict.

        Raises:
            ExtractionError: If JSON cannot be parsed.
        """
        json_str = self._find_json(text)
        if not json_str:
            raise ExtractionError("No JSON content found in response")

        # Try parsing as-is
        try:
            return json.loads(json_str)
        except json.JSONDecodeError:
            pass

        # Try fixing common issues
        fixed = self._fix_common_json_issues(json_str)
        try:
            return json.loads(fixed)
        except json.JSONDecodeError as e:
            # Log the problematic JSON for debugging
            logger.warning(f"Failed to parse JSON after fixes: {e}")
            logger.debug(f"Problematic JSON: {fixed[:500]}...")
            raise ExtractionError(f"Failed to parse JSON: {e}")

    def _parse_decimal(self, value: Any) -> Decimal | None:
        """Parse a value to Decimal, handling various formats."""
        if value is None:
            return None

        try:
            if isinstance(value, (int, float)):
                return Decimal(str(value))
            if isinstance(value, str):
                # Remove currency symbols and commas
                cleaned = value.replace("$", "").replace(",", "").strip()
                if cleaned:
                    return Decimal(cleaned)
            return None
        except (InvalidOperation, ValueError):
            return None

    def _normalize_confidence(self, value: Any) -> float:
        """Normalize confidence score to 0-1 range."""
        if value is None:
            return 0.5  # Default neutral confidence

        try:
            conf = float(value)

            # Handle percentage format (0-100)
            if conf > 1.0:
                conf = conf / 100.0

            # Clamp to valid range
            return max(self.min_confidence, min(self.max_confidence, conf))
        except (ValueError, TypeError):
            return 0.5

    def _normalize_action(self, action: str) -> str:
        """Normalize action string."""
        action = action.upper().strip()

        # Handle variations
        action_map = {
            "LONG": "BUY",
            "SHORT": "SELL",
            "EXIT": "CLOSE",
            "TRIM": "REDUCE",
            "INCREASE": "ADD",
        }

        return action_map.get(action, action)

    def _validate_recommendation(
        self,
        data: dict[str, Any],
        warnings: list[str],
    ) -> TradeRecommendation | None:
        """
        Validate and create a trade recommendation.

        Args:
            data: Raw recommendation data.
            warnings: List to append warnings to.

        Returns:
            Validated TradeRecommendation or None if invalid.
        """
        # Required field: symbol
        symbol = data.get("symbol", "").upper().strip()
        if not symbol:
            warnings.append("Recommendation missing symbol, skipped")
            return None

        # Required field: action
        action = self._normalize_action(data.get("action", ""))
        if action not in self.VALID_ACTIONS:
            warnings.append(f"Invalid action '{action}' for {symbol}, skipped")
            return None

        # Parse confidence
        confidence = self._normalize_confidence(data.get("confidence"))

        # Parse prices
        entry_price = self._parse_decimal(data.get("entry_price"))
        stop_loss = self._parse_decimal(data.get("stop_loss"))
        take_profit = self._parse_decimal(data.get("take_profit"))

        # Validate stop loss for BUY recommendations
        if action == "BUY" and self.require_stop_loss and stop_loss is None:
            warnings.append(f"No stop loss for BUY recommendation on {symbol}")
            # Don't skip, just warn

        # Parse position size
        pos_size = data.get("position_size_pct", self.default_position_size)
        if isinstance(pos_size, str):
            pos_size = float(pos_size.rstrip("%")) / 100 if "%" in pos_size else float(pos_size)
        position_size_pct = max(0.01, min(0.5, float(pos_size)))  # Clamp 1-50%

        # Parse lists with fallback
        catalysts = data.get("catalysts", [])
        if isinstance(catalysts, str):
            catalysts = [c.strip() for c in catalysts.split(",") if c.strip()]

        risks = data.get("risks", [])
        if isinstance(risks, str):
            risks = [r.strip() for r in risks.split(",") if r.strip()]

        return TradeRecommendation(
            symbol=symbol,
            action=action,
            confidence=confidence,
            entry_price=entry_price,
            stop_loss=stop_loss,
            take_profit=take_profit,
            position_size_pct=position_size_pct,
            strategy=str(data.get("strategy", "unknown")),
            thesis=str(data.get("thesis", "")),
            catalysts=catalysts if isinstance(catalysts, list) else [],
            risks=risks if isinstance(risks, list) else [],
            timeframe=str(data.get("timeframe", "unknown")),
        )

    def extract_analysis(self, response: str) -> AnalysisResult:
        """
        Extract analysis result from Claude's response.

        Args:
            response: Raw response text from Claude.

        Returns:
            Validated AnalysisResult.

        Raises:
            ExtractionError: If extraction fails completely.
        """
        warnings: list[str] = []

        try:
            data = self._parse_json(response)
        except ExtractionError:
            # Return a minimal result with the raw response
            logger.warning("Could not extract JSON, returning raw response only")
            return AnalysisResult(
                market_summary="Analysis could not be parsed. See raw response.",
                recommendations=[],
                overall_confidence=0.0,
                raw_response=response,
                extraction_warnings=["Failed to parse JSON from response"],
            )

        # Extract market summary
        market_summary = str(data.get("market_summary", "No summary provided"))

        # Extract recommendations
        recommendations: list[TradeRecommendation] = []
        raw_recommendations = data.get("recommendations", [])

        if isinstance(raw_recommendations, list):
            for rec_data in raw_recommendations:
                if isinstance(rec_data, dict):
                    rec = self._validate_recommendation(rec_data, warnings)
                    if rec:
                        recommendations.append(rec)
        elif isinstance(raw_recommendations, dict):
            # Single recommendation as dict
            rec = self._validate_recommendation(raw_recommendations, warnings)
            if rec:
                recommendations.append(rec)

        # Extract overall confidence
        overall_confidence = self._normalize_confidence(
            data.get("overall_confidence", data.get("confidence", 0.5))
        )

        # If no recommendations but high confidence, warn
        if not recommendations and overall_confidence > 0.6:
            warnings.append("High confidence but no valid recommendations extracted")

        return AnalysisResult(
            market_summary=market_summary,
            recommendations=recommendations,
            overall_confidence=overall_confidence,
            raw_response=response,
            extraction_warnings=warnings,
        )

    def extract_simple_answer(self, response: str) -> str:
        """
        Extract a simple text answer from response.

        Strips markdown formatting and code blocks.
        """
        # Remove code blocks
        text = self.JSON_BLOCK_PATTERN.sub("", response)

        # Remove markdown formatting
        text = re.sub(r"\*\*([^*]+)\*\*", r"\1", text)  # Bold
        text = re.sub(r"\*([^*]+)\*", r"\1", text)  # Italic
        text = re.sub(r"#+\s*", "", text)  # Headers

        return text.strip()

    def extract_yes_no(self, response: str) -> bool | None:
        """
        Extract a yes/no answer from response.

        Returns:
            True for yes, False for no, None if unclear.
        """
        lower = response.lower().strip()

        yes_patterns = ["yes", "affirmative", "correct", "true", "confirm", "proceed"]
        no_patterns = ["no", "negative", "incorrect", "false", "deny", "reject"]

        for pattern in yes_patterns:
            if pattern in lower:
                return True

        for pattern in no_patterns:
            if pattern in lower:
                return False

        return None

    def extract_number(self, response: str) -> float | None:
        """
        Extract a numeric value from response.

        Handles percentages, currency, and plain numbers.
        """
        # Try to find a number
        patterns = [
            r"(\d+\.?\d*)\s*%",  # Percentage
            r"\$\s*(\d+\.?\d*)",  # Currency
            r"(\d+\.?\d*)",  # Plain number
        ]

        for pattern in patterns:
            match = re.search(pattern, response)
            if match:
                value = float(match.group(1))
                if "%" in response[:match.end()]:
                    value = value / 100
                return value

        return None


# Singleton instance
_extractor: ResponseExtractor | None = None


def get_extractor() -> ResponseExtractor:
    """Get or create the singleton extractor."""
    global _extractor
    if _extractor is None:
        _extractor = ResponseExtractor()
    return _extractor


def extract_analysis(response: str) -> AnalysisResult:
    """Convenience function to extract analysis."""
    return get_extractor().extract_analysis(response)
