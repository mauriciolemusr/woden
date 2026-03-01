"""
Woden Raven Network — Aggregator

Convergence detection across Raven reports.
≥3 Ravens flagging the same ticker → immediate Telegram push.
Writes _aggregated.json for context injection.
"""

import json
import logging
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.ravens.manager import RAVENS_DIR, load_report, get_all_ravens, load_config

logger = logging.getLogger(__name__)

AGGREGATED_PATH = RAVENS_DIR / "_aggregated.json"


# ---------------------------------------------------------------------------
# Aggregation
# ---------------------------------------------------------------------------

async def run_aggregation() -> dict[str, Any]:
    """
    Aggregate all Raven reports and detect convergence.

    1. Load all {name}_report.json files
    2. Build ticker → [flagging_ravens] map
    3. Find convergence ≥ threshold (from config.json, default 3)
    4. Write _aggregated.json
    5. Telegram push if convergence ≥ threshold (immediate)

    Returns:
        Aggregated dict with convergences, all_flags, top_ravens, updated_at.
    """
    cfg = load_config()
    threshold = cfg.get("convergence_threshold", 3)

    # Load all reports
    all_ravens = get_all_ravens()
    reports: list[dict[str, Any]] = []
    for raven_info in all_ravens:
        name = raven_info["name"]
        report = load_report(name)
        if report and not report.get("error"):
            reports.append(report)

    # Build raven score lookup for quality weighting
    raven_score_map: dict[str, float] = {}
    for raven_info in all_ravens:
        raven_score_map[raven_info["name"]] = raven_info.get("score", 5.0)

    # Track parse failure rates per raven
    raven_parse_stats: dict[str, dict[str, int]] = {}
    for report in reports:
        rname = report.get("raven", "unknown")
        stats = raven_parse_stats.setdefault(rname, {"total": 0, "failures": 0})
        stats["total"] += 1
        if report.get("parse_failed") or report.get("error"):
            stats["failures"] += 1

    # Auto-flag ravens with >50% parse failure rate
    for rname, stats in raven_parse_stats.items():
        if stats["total"] > 0 and stats["failures"] / stats["total"] > 0.5:
            logger.warning(
                f"Raven {rname}: {stats['failures']}/{stats['total']} parse failures (>50%) — review persona"
            )

    # Build ticker → {raven_name: conviction, reason} map
    ticker_map: dict[str, list[dict[str, Any]]] = defaultdict(list)
    all_flags: dict[str, Any] = {}

    for report in reports:
        raven_name = report.get("raven", "unknown")
        flagged = report.get("flagged", [])
        for flag in flagged:
            ticker = flag.get("ticker", "").upper()
            if not ticker:
                continue
            ticker_map[ticker].append({
                "raven": raven_name,
                "conviction": flag.get("conviction", 0.5),
                "reason": flag.get("reason", ""),
                "quality_score": raven_score_map.get(raven_name, 5.0),
            })

    # Build all_flags structure (quality-weighted average conviction)
    for ticker, ravens_list in ticker_map.items():
        total_weight = sum(r["quality_score"] for r in ravens_list)
        if total_weight > 0:
            weighted_conv = sum(r["conviction"] * r["quality_score"] for r in ravens_list) / total_weight
        else:
            weighted_conv = sum(r["conviction"] for r in ravens_list) / len(ravens_list)
        all_flags[ticker] = {
            "ravens": ravens_list,
            "count": len(ravens_list),
            "avg_conviction": round(weighted_conv, 2),
        }

    # Detect convergences (≥ threshold)
    convergences = []
    for ticker, data in all_flags.items():
        if data["count"] >= threshold:
            convergences.append({
                "ticker": ticker,
                "raven_count": data["count"],
                "avg_conviction": data["avg_conviction"],
                "ravens": [r["raven"] for r in data["ravens"]],
                "reasons": [r["reason"] for r in data["ravens"]],
            })

    # Sort by raven count DESC, then conviction DESC
    convergences.sort(key=lambda x: (-x["raven_count"], -x["avg_conviction"]))

    # Phase 7b: Enrich convergences with top_ideas from flagging ravens' reports
    for conv in convergences:
        ideas = []
        for raven_name in conv["ravens"]:
            report = load_report(raven_name)
            if report:
                for idea in report.get("top_ideas", []):
                    if idea.get("ticker", "").upper() == conv["ticker"]:
                        ideas.append({**idea, "source_raven": raven_name})
        conv["top_ideas"] = ideas[:5]

    # Top Ravens by number of flags + quality
    raven_scores: dict[str, float] = {}
    for report in reports:
        name = report.get("raven", "")
        flagged = report.get("flagged", [])
        score = sum(f.get("conviction", 0.5) for f in flagged)
        raven_scores[name] = score

    top_ravens = sorted(raven_scores.keys(), key=lambda n: -raven_scores[n])[:5]

    # Build output
    now = datetime.now(timezone.utc).isoformat()
    aggregated = {
        "convergences": convergences,
        "all_flags": all_flags,
        "top_ravens": top_ravens,
        "total_reports": len(reports),
        "threshold": threshold,
        "updated_at": now,
    }

    # Write to disk
    _write_aggregated(aggregated)

    # Telegram push for convergences
    if convergences:
        await _push_convergence_telegram(convergences, threshold)

    # Auto-scout convergences into conviction pipeline (A1)
    for conv in convergences:
        try:
            from backend.ai.tools.conviction import _load_pipeline, execute_manage_conviction
            pipeline = _load_pipeline()
            ticker = conv["ticker"]
            if not any(p["ticker"] == ticker for p in pipeline):
                await execute_manage_conviction({
                    "action": "add",
                    "ticker": ticker,
                    "thesis": f"Raven convergence: {conv['raven_count']} ravens, avg conviction {conv['avg_conviction']:.2f}. {conv['reasons'][0][:200]}",
                    "conviction": conv["avg_conviction"],
                    "catalyst": f"{conv['raven_count']}-Raven convergence detected",
                })
                logger.info(f"Auto-scouted {ticker} into conviction pipeline from raven convergence")
        except Exception as e:
            logger.debug(f"Auto-scout failed for {conv.get('ticker', '?')}: {e}")

    # Phase 6c: Cross-validation dispatch for near-convergences
    await _cross_validate_near_convergences(all_flags, threshold)

    logger.info(
        f"Raven aggregation: {len(reports)} reports, "
        f"{len(all_flags)} tickers flagged, {len(convergences)} convergences"
    )

    return aggregated


def load_aggregated(max_age_hours: float = 2.0) -> dict[str, Any]:
    """
    Load aggregated Raven intel from disk.

    Returns empty dict if file doesn't exist or is too old.

    Args:
        max_age_hours: Maximum age of the file to consider fresh.
    """
    if not AGGREGATED_PATH.exists():
        return {}

    try:
        data = json.loads(AGGREGATED_PATH.read_text(encoding="utf-8"))
        updated_at = data.get("updated_at")
        if updated_at:
            # Check age using stdlib fromisoformat (Python 3.11+ handles Z suffix)
            try:
                ts_str = updated_at.replace("Z", "+00:00")
                ts = datetime.fromisoformat(ts_str)
                if ts.tzinfo is None:
                    ts = ts.replace(tzinfo=timezone.utc)
                age_hours = (datetime.now(timezone.utc) - ts).total_seconds() / 3600
                if age_hours > max_age_hours:
                    return {}  # Too stale
            except Exception:
                pass  # If we can't parse, return the data anyway
        return data
    except (json.JSONDecodeError, OSError):
        return {}


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _write_aggregated(data: dict[str, Any]) -> None:
    """Write _aggregated.json to disk."""
    RAVENS_DIR.mkdir(parents=True, exist_ok=True)
    try:
        AGGREGATED_PATH.write_text(
            json.dumps(data, indent=2, default=str),
            encoding="utf-8",
        )
    except OSError as e:
        logger.error(f"Failed to write _aggregated.json: {e}")


_validated_tickers: set[str] = set()


async def _cross_validate_near_convergences(
    all_flags: dict[str, Any], threshold: int
) -> None:
    """Phase 6c: Dispatch validator raven for near-convergences (count==2, conviction>=0.70)."""
    try:
        from backend.ravens.dispatcher import dispatch_raven

        for ticker, data in all_flags.items():
            if data["count"] == threshold - 1 and data["avg_conviction"] >= 0.70:
                if ticker in _validated_tickers:
                    continue
                _validated_tickers.add(ticker)
                # Pick a validator raven not already flagging this ticker
                flagging_ravens = {r["raven"] for r in data["ravens"]}
                validators = ["heimdall", "odr", "freya", "geri"]
                chosen = next((v for v in validators if v not in flagging_ravens), "heimdall")
                task = (
                    f"Cross-validation: {ticker} flagged by {len(data['ravens'])} ravens "
                    f"(avg conviction {data['avg_conviction']:.2f}). "
                    f"Independently verify: technicals, fundamentals, news, risk. "
                    f"Confirm or deny the thesis."
                )
                await dispatch_raven(chosen, task=task, urgent=True)
                logger.info(f"Cross-validation: {chosen} → {ticker}")
    except Exception as e:
        logger.debug(f"Cross-validation dispatch failed: {e}")


async def _push_convergence_telegram(
    convergences: list[dict[str, Any]],
    threshold: int,
) -> None:
    """Push convergence alerts to Telegram immediately."""
    try:
        from backend.ai.tools.messaging import execute_send_telegram

        lines = []
        for conv in convergences[:5]:  # Top 5 only
            ticker = conv["ticker"]
            count = conv["raven_count"]
            conviction = conv["avg_conviction"]
            ravens = ", ".join(conv["ravens"])
            lines.append(
                f"  • {ticker}: {count} Ravens ({conviction:.2f} avg) — {ravens}"
            )

        message = (
            f"🦅 Raven Convergence ({len(convergences)} ticker{'s' if len(convergences) > 1 else ''})\n"
            f"≥{threshold} Ravens flagging the same name:\n\n"
            + "\n".join(lines)
        )

        await execute_send_telegram({"message": message})

    except Exception as e:
        logger.debug(f"Convergence Telegram push failed: {e}")
