"""
Woden Raven Network — Report Parser

Parses the final JSON report from a Raven agent's response.
Includes normalization layer to handle Qwen's creative key naming.
"""

import json
import logging
import re
from typing import Any

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Raven report schema defaults
# ---------------------------------------------------------------------------

_REPORT_DEFAULTS: dict[str, Any] = {
    "raven": "unknown",
    "mandate": "",
    "flagged": [],
    "screened_count": 0,
    "top_ideas": [],
    "macro_notes": "",
    "risk_flags": [],
    "summary": "",
    "parse_failed": False,
}

# Keys that indicate this is an echoed tool response, not a real report
_ECHOED_TOOL_KEYS = {"articles", "content", "historicalPriceFull", "profile"}
# Keys that indicate an actual report
_REPORT_KEYS = {"flagged", "mandate", "summary", "top_ideas", "macro_notes",
                "risk_flags", "raven", "screened_count"}


def parse_raven_report(response_text: str, raven_name: str = "") -> dict[str, Any]:
    """
    Parse a Raven agent's final JSON report.

    Returns:
        Parsed dict with defaults filled in for missing fields.
    """
    text = response_text.strip()

    # Strip markdown code fences
    if text.startswith("```"):
        lines = text.split("\n")
        lines = [line for line in lines if not line.strip().startswith("```")]
        text = "\n".join(lines).strip()

    # Attempt 1: direct JSON parse
    parsed = _try_parse(text)

    # Attempt 2: find JSON object in text
    if parsed is None:
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end > start:
            parsed = _try_parse(text[start:end + 1])

    # Attempt 3: regex extraction of key fields
    if parsed is None:
        parsed = _regex_fallback(text)

    # Detect echoed tool output before normalization
    if isinstance(parsed, dict) and _is_echoed_tool_output(parsed):
        logger.warning(f"Raven {raven_name}: detected echoed tool output, extracting what we can")
        parsed = _salvage_echoed_output(parsed)

    # Normalize Qwen's creative keys to standard schema
    if isinstance(parsed, dict) and not parsed.get("parse_failed"):
        parsed = _normalize_qwen_json(parsed, raven_name)

    # Merge with defaults
    result = dict(_REPORT_DEFAULTS)
    result.update(parsed)

    # Always set raven name from caller
    if raven_name:
        result["raven"] = raven_name

    # Normalize flagged list entries
    result["flagged"] = _normalize_flagged_list(result.get("flagged", []))

    # Ensure screened_count is int
    try:
        result["screened_count"] = int(result.get("screened_count", 0))
    except (ValueError, TypeError):
        result["screened_count"] = 0

    # If we have flagged items but no screened_count, infer it
    if result["screened_count"] == 0 and result["flagged"]:
        result["screened_count"] = len(result["flagged"])

    return result


# ---------------------------------------------------------------------------
# Normalization — maps Qwen's creative keys to standard schema
# ---------------------------------------------------------------------------

def _normalize_qwen_json(parsed: dict[str, Any], raven_name: str) -> dict[str, Any]:
    """Map Qwen's varied key names to the standard report schema."""
    result = dict(parsed)

    # --- flagged (most critical — aggregator reads this) ---
    if not result.get("flagged"):
        result["flagged"] = _extract_flagged(parsed)

    # --- mandate ---
    if not result.get("mandate"):
        result["mandate"] = _extract_string(parsed, [
            "mandate",
            ("report_metadata", "scan_type"),
            "scan_type",
            "scan_mandate",
        ])

    # --- risk_flags ---
    if not result.get("risk_flags"):
        for key in ("risk_flags", "risk_factors", "risk_warnings", "risks",
                     "key_risks", "risk_considerations"):
            val = parsed.get(key)
            if val:
                result["risk_flags"] = _ensure_string_list(val)
                break

    # --- macro_notes ---
    if not result.get("macro_notes"):
        for key in ("macro_notes", "market_context", "sector_positioning_analysis",
                     "macro_context", "market_overview", "market_environment"):
            val = parsed.get(key)
            if val:
                result["macro_notes"] = _stringify(val)
                break

    # --- summary ---
    if not result.get("summary"):
        for key in ("summary", "actionable_summary", "executive_summary",
                     "scan_summary", "overview", "conclusion"):
            val = parsed.get(key)
            if val:
                result["summary"] = _stringify(val)
                break

    # --- screened_count ---
    if not result.get("screened_count"):
        for key in ("screened_count", "tickers_screened", "total_screened",
                     "stocks_screened", "symbols_analyzed"):
            val = parsed.get(key)
            if val:
                try:
                    result["screened_count"] = int(val)
                except (ValueError, TypeError):
                    pass
                break

    # --- top_ideas ---
    if not result.get("top_ideas"):
        for key in ("top_ideas", "top_convergence_picks", "top_picks",
                     "highest_conviction_ideas", "best_setups"):
            val = parsed.get(key)
            if isinstance(val, list) and val:
                result["top_ideas"] = _normalize_top_ideas(val)
                break

    return result


def _extract_flagged(parsed: dict[str, Any]) -> list[dict[str, Any]]:
    """
    Extract flagged tickers from Qwen's varied structures.
    Scans all top-level values for arrays of dicts with ticker/symbol keys,
    and nested objects with conviction-like structures.
    """
    candidates: list[dict[str, Any]] = []
    seen_tickers: set[str] = set()

    for key, val in parsed.items():
        # Skip non-data keys
        if key in ("raven", "mandate", "summary", "macro_notes", "parse_failed",
                    "screened_count", "timestamp"):
            continue

        # Array of dicts with ticker/symbol
        if isinstance(val, list):
            for item in val:
                if isinstance(item, dict):
                    ticker = (item.get("ticker") or item.get("symbol") or
                              item.get("stock") or item.get("name", "")).upper().strip()
                    if ticker and len(ticker) <= 6 and ticker not in seen_tickers:
                        seen_tickers.add(ticker)
                        candidates.append({
                            "ticker": ticker,
                            "reason": (item.get("reason") or item.get("thesis") or
                                       item.get("rationale") or item.get("signal") or
                                       item.get("catalyst") or item.get("note") or ""),
                            "conviction": _parse_conviction(
                                item.get("conviction") or item.get("confidence") or
                                item.get("score") or item.get("signal_count") or 0.6
                            ),
                        })

        # Nested object with sub-categories (e.g., heimdall's highest_conviction / secondary_plays)
        elif isinstance(val, dict):
            for _subkey, subval in val.items():
                if isinstance(subval, list):
                    for item in subval:
                        if isinstance(item, dict):
                            ticker = (item.get("ticker") or item.get("symbol") or
                                      item.get("stock") or "").upper().strip()
                            if ticker and len(ticker) <= 6 and ticker not in seen_tickers:
                                seen_tickers.add(ticker)
                                candidates.append({
                                    "ticker": ticker,
                                    "reason": (item.get("reason") or item.get("thesis") or
                                               item.get("rationale") or ""),
                                    "conviction": _parse_conviction(
                                        item.get("conviction") or item.get("confidence") or
                                        item.get("score") or 0.6
                                    ),
                                })

    return candidates


def _parse_conviction(value: Any) -> float:
    """Normalize conviction to 0.0-1.0 float from various formats."""
    if value is None:
        return 0.6

    # String labels
    if isinstance(value, str):
        mapping = {
            "strong": 0.85, "high": 0.85,
            "moderate-strong": 0.75, "medium-high": 0.75,
            "moderate": 0.65, "medium": 0.65,
            "weak": 0.50, "low": 0.50,
            "very strong": 0.90, "very high": 0.90,
        }
        lower = value.strip().lower()
        if lower in mapping:
            return mapping[lower]
        # Try parsing as number
        try:
            value = float(lower)
        except ValueError:
            return 0.6

    try:
        num = float(value)
    except (ValueError, TypeError):
        return 0.6

    if num > 1.0:
        # Scale 1-10 range to 0-1
        return min(1.0, max(0.0, num / 10.0))
    return min(1.0, max(0.0, num))


# ---------------------------------------------------------------------------
# Echoed tool output detection
# ---------------------------------------------------------------------------

def _is_echoed_tool_output(parsed: dict[str, Any]) -> bool:
    """Detect if Qwen just echoed its last tool call result.

    Heuristic: if the parsed dict has NO keys from _REPORT_KEYS,
    it's echoed output regardless of which tool produced it.
    """
    keys = set(parsed.keys())
    return not bool(keys & _REPORT_KEYS)


def _salvage_echoed_output(parsed: dict[str, Any]) -> dict[str, Any]:
    """Extract what we can from an echoed tool response."""
    result: dict[str, Any] = {"parse_failed": True}

    # Try to extract a symbol
    symbol = parsed.get("symbol", "")
    if symbol:
        result["flagged"] = [{"ticker": symbol.upper(), "reason": "echoed tool output", "conviction": 0.5}]
        result["screened_count"] = 1

    return result


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _normalize_flagged_list(flagged: Any) -> list[dict[str, Any]]:
    """Normalize flagged list entries to standard format."""
    if not isinstance(flagged, list):
        return []

    normalized = []
    seen = set()
    for item in flagged:
        if isinstance(item, str):
            ticker = item.upper().strip()
            if ticker and ticker not in seen:
                seen.add(ticker)
                normalized.append({"ticker": ticker, "reason": "", "conviction": 0.5})
        elif isinstance(item, dict):
            ticker = (item.get("ticker") or item.get("symbol") or "").upper().strip()
            if ticker and ticker not in seen:
                seen.add(ticker)
                normalized.append({
                    "ticker": ticker,
                    "reason": item.get("reason", item.get("thesis", "")),
                    "conviction": _parse_conviction(item.get("conviction", 0.5)),
                })
    return normalized


def _normalize_top_ideas(items: list) -> list[dict[str, Any]]:
    """Normalize top_ideas entries."""
    result = []
    for item in items:
        if isinstance(item, dict):
            ticker = (item.get("ticker") or item.get("symbol") or "").upper().strip()
            if ticker:
                result.append({
                    "ticker": ticker,
                    "thesis": item.get("thesis", item.get("reason", "")),
                    "entry": item.get("entry"),
                    "stop": item.get("stop"),
                    "target": item.get("target"),
                })
    return result


def _extract_string(parsed: dict, keys: list) -> str:
    """Extract a string value trying multiple key paths."""
    for key in keys:
        if isinstance(key, tuple):
            # Nested path: ("report_metadata", "scan_type")
            val = parsed
            for part in key:
                if isinstance(val, dict):
                    val = val.get(part)
                else:
                    val = None
                    break
            if val:
                return _stringify(val)
        else:
            val = parsed.get(key)
            if val:
                return _stringify(val)
    return ""


def _stringify(val: Any) -> str:
    """Convert a value to string — handles dicts/lists by serializing."""
    if isinstance(val, str):
        return val
    if isinstance(val, (dict, list)):
        return json.dumps(val, indent=None, default=str)
    return str(val) if val else ""


def _ensure_string_list(val: Any) -> list[str]:
    """Ensure value is a list of strings."""
    if isinstance(val, list):
        return [str(v) for v in val]
    if isinstance(val, str):
        return [val]
    return [str(val)]


def _try_parse(text: str) -> dict[str, Any] | None:
    """Attempt direct JSON parse. Returns None on failure."""
    try:
        result = json.loads(text)
        return result if isinstance(result, dict) else None
    except (json.JSONDecodeError, ValueError):
        return None


def _regex_fallback(text: str) -> dict[str, Any]:
    """
    Heuristic extraction when JSON parse fails.
    Attempts to extract ticker mentions and key fields from prose.
    """
    result: dict[str, Any] = {"parse_failed": True}

    # Extract tickers mentioned (uppercase 1-5 char words)
    ticker_matches = re.findall(r'\b([A-Z]{1,5})\b', text)
    # Filter out common non-ticker uppercase words
    _NOT_TICKERS = {"I", "A", "THE", "AND", "OR", "IN", "ON", "AT", "TO", "OF",
                    "IS", "IT", "AS", "BY", "UP", "AI", "NO", "DO", "SO", "BE",
                    "US", "IV", "VIX", "RSI", "SMA", "EMA", "IPO", "ETF", "CEO",
                    "CFO", "SEC", "FDA", "EUR", "USD", "YOY", "QOQ", "FY", "TTM",
                    "PE", "EV", "PB", "ROE", "ROA", "FCF", "EPS", "HOLD", "BUY",
                    "SELL", "PASS", "FAIL", "NA", "N/A", "NOTE", "NOW", "NEW",
                    "JSON", "HTTP", "API", "URL", "GET", "POST"}
    tickers = [t for t in dict.fromkeys(ticker_matches) if t not in _NOT_TICKERS and len(t) >= 2]

    if tickers:
        result["flagged"] = [{"ticker": t, "reason": "extracted from prose", "conviction": 0.5}
                              for t in tickers[:10]]
        result["screened_count"] = len(tickers)

    # Extract summary from first few sentences
    sentences = re.split(r'(?<=[.!?])\s+', text)
    result["summary"] = " ".join(sentences[:3])[:500] if sentences else text[:300]

    return result
