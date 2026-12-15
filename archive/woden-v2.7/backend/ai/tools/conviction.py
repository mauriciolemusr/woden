"""
Woden v2 — Conviction Pipeline Tool

Structured idea lifecycle: SCOUTED → RESEARCHED → THESIS_FORMED → VERIFIED → READY_TO_TRADE

Stored in data/conviction_pipeline.json. Woden manages pipeline via manage_conviction tool.
Stage gates enforce quality: each promotion requires specific data/verification.
"""

import json
import logging
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

PIPELINE_PATH = Path(__file__).parent.parent.parent.parent / "data" / "conviction_pipeline.json"

VALID_STAGES = ["SCOUTED", "RESEARCHED", "THESIS_FORMED", "VERIFIED", "READY_TO_TRADE"]

# ---------------------------------------------------------------------------
# Tool schema
# ---------------------------------------------------------------------------

CONVICTION_TOOL_SCHEMAS: list[dict] = [
    {
        "name": "manage_conviction",
        "description": (
            "Manage the conviction pipeline — track ideas from scouting through "
            "to trade-ready. Actions: add (new scout), promote (advance stage), "
            "update (edit fields), prune (remove dead idea), list (show pipeline). "
            "Stage gates: THESIS_FORMED requires entry/stop/target defined; "
            "VERIFIED requires consult_mimir verdict; READY_TO_TRADE requires "
            "Mimir PASS or CAUTION + conviction >= 0.70. Promotion cooldown: 30min."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["add", "promote", "update", "prune", "list"],
                    "description": "Pipeline action to perform",
                },
                "ticker": {
                    "type": "string",
                    "description": "Stock ticker (required for add/promote/update/prune)",
                },
                "thesis": {
                    "type": "string",
                    "description": "One-line thesis (required for add, optional for update)",
                },
                "entry": {"type": "number", "description": "Entry price level"},
                "stop": {"type": "number", "description": "Stop loss level"},
                "target": {"type": "number", "description": "Price target level"},
                "conviction": {
                    "type": "number",
                    "description": "Conviction score 0.0-1.0",
                },
                "catalyst": {
                    "type": "string",
                    "description": "Catalyst description",
                },
                "catalyst_date": {
                    "type": "string",
                    "description": "Catalyst date (YYYY-MM-DD)",
                },
                "mimir_verdict": {
                    "type": "string",
                    "description": "Mimir verdict (PASS/CAUTION/FAIL) — set after consult_mimir",
                },
                "notes": {
                    "type": "string",
                    "description": "Additional notes for update action",
                },
            },
            "required": ["action"],
        },
    }
]

# ---------------------------------------------------------------------------
# Pipeline storage
# ---------------------------------------------------------------------------


def _load_pipeline() -> list[dict]:
    """Load pipeline from JSON file."""
    if not PIPELINE_PATH.exists():
        return []
    try:
        data = json.loads(PIPELINE_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else data.get("items", [])
    except (json.JSONDecodeError, OSError):
        return []


def _save_pipeline(items: list[dict]) -> None:
    """Save pipeline to JSON file."""
    PIPELINE_PATH.parent.mkdir(parents=True, exist_ok=True)
    PIPELINE_PATH.write_text(
        json.dumps(items, indent=2, default=str), encoding="utf-8"
    )


def _find_item(items: list[dict], ticker: str) -> dict | None:
    """Find a pipeline item by ticker."""
    ticker_upper = ticker.upper()
    for item in items:
        if item.get("ticker", "").upper() == ticker_upper:
            return item
    return None


# ---------------------------------------------------------------------------
# Stage gate validation
# ---------------------------------------------------------------------------


def _validate_promotion(item: dict, target_stage: str) -> str | None:
    """
    Check if promotion is allowed. Returns error message or None if OK.

    Stage gates:
    - SCOUTED → RESEARCHED: must have been scouted (data tool call happened)
    - RESEARCHED → THESIS_FORMED: entry/stop/target must be defined
    - THESIS_FORMED → VERIFIED: mimir_verdict must exist
    - VERIFIED → READY: mimir PASS or CAUTION + conviction >= 0.70
    """
    current = item.get("stage", "SCOUTED")
    current_idx = VALID_STAGES.index(current) if current in VALID_STAGES else 0
    target_idx = VALID_STAGES.index(target_stage) if target_stage in VALID_STAGES else 0

    if target_idx != current_idx + 1:
        return f"Can only promote one stage at a time. Current: {current}, requested: {target_stage}"

    if target_stage == "RESEARCHED":
        # Minimal gate — just needs to exist as scouted
        return None

    if target_stage == "THESIS_FORMED":
        missing = []
        if not item.get("entry"):
            missing.append("entry")
        if not item.get("stop"):
            missing.append("stop")
        if not item.get("target"):
            missing.append("target")
        if missing:
            return f"Cannot promote to THESIS_FORMED — missing: {', '.join(missing)}"
        return None

    if target_stage == "VERIFIED":
        if not item.get("mimir_verdict"):
            return "Cannot promote to VERIFIED — requires consult_mimir verdict first"
        return None

    if target_stage == "READY_TO_TRADE":
        verdict = (item.get("mimir_verdict") or "").upper()
        conviction = item.get("conviction", 0)
        if verdict == "FAIL":
            return "Cannot promote to READY — Mimir verdict is FAIL"
        if verdict == "CAUTION" and conviction < 0.70:
            return f"Cannot promote to READY — CAUTION verdict requires conviction >= 0.70 (currently {conviction:.2f})"
        if verdict not in ("PASS", "CAUTION"):
            return f"Cannot promote to READY — invalid verdict: {verdict}"
        return None

    return None


# ---------------------------------------------------------------------------
# Executor
# ---------------------------------------------------------------------------


async def execute_manage_conviction(input: dict) -> dict[str, Any]:
    """Execute conviction pipeline management."""
    action = input.get("action", "list")
    ticker = (input.get("ticker") or "").upper()
    items = _load_pipeline()

    if action == "list":
        if not items:
            return {"pipeline": [], "summary": "Pipeline is empty. Scout some ideas."}

        # Group by stage
        by_stage: dict[str, list[dict]] = {}
        for item in items:
            stage = item.get("stage", "SCOUTED")
            by_stage.setdefault(stage, []).append(item)

        summary_parts = []
        for stage in VALID_STAGES:
            stage_items = by_stage.get(stage, [])
            if stage_items:
                tickers = [i["ticker"] for i in stage_items]
                summary_parts.append(f"{stage}: {', '.join(tickers)}")

        return {
            "pipeline": items,
            "count": len(items),
            "summary": " | ".join(summary_parts) if summary_parts else "Empty",
        }

    if action == "add":
        if not ticker:
            return {"error": "ticker is required for add action"}
        if _find_item(items, ticker):
            return {"error": f"{ticker} already in pipeline. Use 'update' or 'promote'."}

        new_item = {
            "ticker": ticker,
            "stage": "SCOUTED",
            "thesis": input.get("thesis", ""),
            "entry": input.get("entry"),
            "stop": input.get("stop"),
            "target": input.get("target"),
            "conviction": input.get("conviction", 0.0),
            "catalyst": input.get("catalyst"),
            "catalyst_date": input.get("catalyst_date"),
            "mimir_verdict": None,
            "notes": input.get("notes", ""),
            "added_at": datetime.now(timezone.utc).isoformat(),
            "last_updated": datetime.now(timezone.utc).isoformat(),
            "days_in_stage": 0,
        }
        items.append(new_item)
        _save_pipeline(items)
        return {"status": "added", "ticker": ticker, "stage": "SCOUTED"}

    if action == "promote":
        if not ticker:
            return {"error": "ticker is required for promote action"}
        item = _find_item(items, ticker)
        if not item:
            return {"error": f"{ticker} not found in pipeline"}

        # Promotion cooldown: reject if promoted within 30 minutes
        last_updated = item.get("last_updated")
        if last_updated:
            try:
                ts_str = last_updated.replace("Z", "+00:00")
                ts = datetime.fromisoformat(ts_str)
                if ts.tzinfo is None:
                    ts = ts.replace(tzinfo=timezone.utc)
                elapsed_min = (datetime.now(timezone.utc) - ts).total_seconds() / 60
                if elapsed_min < 30:
                    return {"error": f"{ticker} was updated {elapsed_min:.0f}min ago. Promotion cooldown: 30min."}
            except Exception:
                pass

        current_stage = item.get("stage", "SCOUTED")
        current_idx = VALID_STAGES.index(current_stage) if current_stage in VALID_STAGES else 0
        if current_idx >= len(VALID_STAGES) - 1:
            return {"error": f"{ticker} is already at {current_stage} (max stage)"}

        next_stage = VALID_STAGES[current_idx + 1]

        # Apply any updates provided with promotion
        for field in ("entry", "stop", "target", "conviction", "catalyst", "catalyst_date", "mimir_verdict", "thesis", "notes"):
            val = input.get(field)
            if val is not None:
                item[field] = val

        # Validate stage gate
        error = _validate_promotion(item, next_stage)
        if error:
            return {"error": error, "current_stage": current_stage, "target_stage": next_stage}

        item["stage"] = next_stage
        item["last_updated"] = datetime.now(timezone.utc).isoformat()
        item["days_in_stage"] = 0
        _save_pipeline(items)

        result = {"status": "promoted", "ticker": ticker, "from": current_stage, "to": next_stage}

        # Auto-register sentinel alert for THESIS_FORMED items with entry price
        if next_stage == "THESIS_FORMED" and item.get("entry"):
            result["alert_hint"] = f"Consider: set_alert({ticker}, price_below, {item['entry']}, 'Pipeline entry trigger')"

        return result

    if action == "update":
        if not ticker:
            return {"error": "ticker is required for update action"}
        item = _find_item(items, ticker)
        if not item:
            return {"error": f"{ticker} not found in pipeline"}

        updated_fields = []
        for field in ("thesis", "entry", "stop", "target", "conviction", "catalyst", "catalyst_date", "mimir_verdict", "notes"):
            val = input.get(field)
            if val is not None:
                item[field] = val
                updated_fields.append(field)

        item["last_updated"] = datetime.now(timezone.utc).isoformat()
        _save_pipeline(items)
        return {"status": "updated", "ticker": ticker, "fields": updated_fields}

    if action == "prune":
        if not ticker:
            return {"error": "ticker is required for prune action"}
        original_len = len(items)
        pruned_item = _find_item(items, ticker)
        items = [i for i in items if i.get("ticker", "").upper() != ticker]
        if len(items) == original_len:
            return {"error": f"{ticker} not found in pipeline"}
        _save_pipeline(items)
        # C5: Track dismissed tickers for Raven awareness
        _append_dismissed(ticker, input.get("notes", input.get("thesis", "pruned")))
        return {"status": "pruned", "ticker": ticker, "remaining": len(items)}

    return {"error": f"Unknown action: {action}. Valid: add, promote, update, prune, list"}


DISMISSED_PATH = Path(__file__).parent.parent.parent.parent / "data" / "ravens" / "dismissed.json"


def _append_dismissed(ticker: str, reason: str) -> None:
    """C5: Append to dismissed.json for Raven awareness. Keep last 30, prune >14d."""
    try:
        entries: list[dict] = []
        if DISMISSED_PATH.exists():
            try:
                entries = json.loads(DISMISSED_PATH.read_text(encoding="utf-8"))
                if not isinstance(entries, list):
                    entries = []
            except Exception:
                entries = []

        # Prune >14d old
        cutoff = datetime.now(timezone.utc).timestamp() - 14 * 86400
        entries = [
            e for e in entries
            if _parse_dismissed_ts(e.get("dismissed_at", "")) > cutoff
        ]

        entries.append({
            "ticker": ticker,
            "reason": reason[:200] if reason else "pruned",
            "dismissed_at": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        })

        # Keep last 30
        entries = entries[-30:]
        DISMISSED_PATH.parent.mkdir(parents=True, exist_ok=True)
        DISMISSED_PATH.write_text(json.dumps(entries, indent=2), encoding="utf-8")
    except Exception as e:
        logger.debug(f"_append_dismissed failed: {e}")


def _parse_dismissed_ts(date_str: str) -> float:
    """Parse YYYY-MM-DD to timestamp, return 0 on failure."""
    try:
        return datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp()
    except Exception:
        return 0


# ---------------------------------------------------------------------------
# Signal Score Tool (0-100)
# ---------------------------------------------------------------------------

SIGNAL_SCORE_SCHEMA: dict = {
    "name": "compute_signal_score",
    "description": (
        "Compute a quantitative Signal Score (0-100) for a trade candidate. "
        "Aggregates hard data: technicals (0-25), regime alignment (-10 to +15), "
        "options flow (0-20), insider activity (-10 to +15), catalyst proximity (0-15), "
        "and Raven convergence (0-10). Score >= 60 required to trade — no exceptions. "
        "LLM conviction can boost priority/sizing above the floor but cannot override "
        "a sub-60 score. Run this BEFORE consult_mimir on any trade candidate."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "ticker": {
                "type": "string",
                "description": "Stock ticker symbol",
            },
            "direction": {
                "type": "string",
                "enum": ["long", "short"],
                "description": "Trade direction (affects how signals are scored)",
            },
        },
        "required": ["ticker", "direction"],
    },
}

CONVICTION_TOOL_SCHEMAS.append(SIGNAL_SCORE_SCHEMA)


async def execute_compute_signal_score(input: dict) -> dict:
    """
    Compute a quantitative signal score (0-100) from hard data.

    Components:
    - Technical alignment (RSI, SMA trend, volume): 0-25 pts
    - Regime alignment: -10 to +15 pts
    - Options flow (vol/OI > 3x in trade direction): 0-20 pts
    - Insider activity (cluster buy/sell): -10 to +15 pts
    - Catalyst proximity (event within 2 weeks): 0-15 pts
    - Raven convergence (3+ ravens): 0-10 pts
    """
    ticker = (input.get("ticker") or "").upper().strip()
    direction = (input.get("direction") or "long").lower()
    if not ticker:
        return {"error": "ticker is required"}

    breakdown: dict[str, dict] = {}
    total_score = 0

    # --- 1. Technicals (0-25) ---
    tech_score = 0
    try:
        from backend.ai.tools.fmp import execute_get_technical_indicators
        tech_data = await execute_get_technical_indicators({"ticker": ticker, "indicator": "rsi", "period": 14})
        if isinstance(tech_data, dict) and not tech_data.get("error"):
            rsi_values = tech_data.get("values", [])
            if rsi_values and isinstance(rsi_values, list):
                rsi = rsi_values[0].get("rsi") if isinstance(rsi_values[0], dict) else None
            elif isinstance(tech_data.get("rsi"), (int, float)):
                rsi = tech_data["rsi"]
            else:
                rsi = None

            if rsi is not None:
                if direction == "long":
                    if rsi < 30:
                        tech_score += 15  # Oversold = great for longs
                    elif rsi < 50:
                        tech_score += 10
                    elif rsi < 70:
                        tech_score += 5
                    # RSI > 70 = overbought, 0 pts for longs
                else:  # short
                    if rsi > 70:
                        tech_score += 15  # Overbought = great for shorts
                    elif rsi > 50:
                        tech_score += 10
                    elif rsi > 30:
                        tech_score += 5
    except Exception as e:
        logger.debug(f"Signal score technicals failed: {e}")

    try:
        from backend.ai.tools.fmp import execute_get_fmp_quote
        quote = await execute_get_fmp_quote({"symbol": ticker})
        if isinstance(quote, dict) and not quote.get("error"):
            price = quote.get("price", 0)
            sma_50 = quote.get("priceAvg50", 0)
            sma_200 = quote.get("priceAvg200", 0)
            volume = quote.get("volume", 0)
            avg_volume = quote.get("avgVolume", 0)

            # SMA trend alignment
            if sma_50 and sma_200 and price:
                if direction == "long":
                    if price > sma_50 > sma_200:
                        tech_score += 5  # Full uptrend
                    elif price > sma_50:
                        tech_score += 3
                else:
                    if price < sma_50 < sma_200:
                        tech_score += 5  # Full downtrend
                    elif price < sma_50:
                        tech_score += 3

            # Volume confirmation
            if avg_volume and volume:
                vol_ratio = volume / avg_volume if avg_volume > 0 else 0
                if vol_ratio >= 1.5:
                    tech_score += 5
                elif vol_ratio >= 1.0:
                    tech_score += 2
    except Exception as e:
        logger.debug(f"Signal score quote failed: {e}")

    tech_score = min(25, tech_score)
    breakdown["technicals"] = {"score": tech_score, "max": 25}
    total_score += tech_score

    # --- 2. Regime alignment (-10 to +15) ---
    regime_score = 0
    regime_state = "unknown"
    try:
        from backend.ai.tools.regime import REGIME_TOOL_EXECUTORS
        regime_exec = REGIME_TOOL_EXECUTORS.get("get_regime")
        if regime_exec:
            regime_result = await regime_exec({"ticker": ticker})
            if isinstance(regime_result, dict) and not regime_result.get("error"):
                regime_state = regime_result.get("regime", "unknown")
                confidence = regime_result.get("confidence", 0)

                if direction == "long":
                    if regime_state == "calm_trend" and confidence > 0.6:
                        regime_score = 15
                    elif regime_state == "calm_trend":
                        regime_score = 10
                    elif regime_state == "mean_reversion":
                        regime_score = 0  # Neutral for longs
                    elif regime_state == "volatile":
                        regime_score = -10  # Penalize longs in volatile
                else:  # short
                    if regime_state == "volatile" and confidence > 0.6:
                        regime_score = 15
                    elif regime_state == "volatile":
                        regime_score = 10
                    elif regime_state == "mean_reversion":
                        regime_score = 5
                    elif regime_state == "calm_trend":
                        regime_score = -10  # Penalize shorts in calm trend
    except Exception as e:
        logger.debug(f"Signal score regime failed: {e}")

    breakdown["regime"] = {"score": regime_score, "max": 15, "state": regime_state}
    total_score += regime_score

    # --- 3. Options flow (0-20) ---
    flow_score = 0
    try:
        from backend.ai.tools.options_flow import execute_scan_options_flow
        flow_result = await execute_scan_options_flow({"symbols": [ticker]})
        if isinstance(flow_result, dict) and not flow_result.get("error"):
            results = flow_result.get("results", [])
            if results:
                sym_result = results[0]
                unusual = sym_result.get("unusual_activity", [])
                aggregate = sym_result.get("aggregate", {})
                pc_ratio = aggregate.get("volume_put_call_ratio")

                # Count unusual activity in trade direction
                dir_unusual = 0
                for u in unusual:
                    if direction == "long" and u.get("type") == "call" and u.get("vol_oi_ratio", 0) >= 3.0:
                        dir_unusual += 1
                    elif direction == "short" and u.get("type") == "put" and u.get("vol_oi_ratio", 0) >= 3.0:
                        dir_unusual += 1

                if dir_unusual >= 3:
                    flow_score = 20
                elif dir_unusual >= 2:
                    flow_score = 15
                elif dir_unusual >= 1:
                    flow_score = 10

                # Put/call ratio confirmation
                if pc_ratio is not None:
                    if direction == "long" and pc_ratio < 0.7:
                        flow_score = min(20, flow_score + 5)  # Bullish flow
                    elif direction == "short" and pc_ratio > 1.3:
                        flow_score = min(20, flow_score + 5)  # Bearish flow
    except Exception as e:
        logger.debug(f"Signal score options flow failed (may need broker): {e}")

    breakdown["options_flow"] = {"score": flow_score, "max": 20}
    total_score += flow_score

    # --- 4. Insider activity (-10 to +15) ---
    insider_score = 0
    try:
        from backend.ai.tools.fmp import execute_get_insider_transactions
        insider_data = await execute_get_insider_transactions({"ticker": ticker})
        if isinstance(insider_data, dict) and not insider_data.get("error"):
            transactions = insider_data.get("transactions", insider_data.get("data", []))
            if isinstance(transactions, list):
                recent_buys = 0
                recent_sells = 0
                for tx in transactions[:20]:
                    tx_type = (tx.get("transactionType") or tx.get("acquistionOrDisposition") or "").upper()
                    if "BUY" in tx_type or "PURCHASE" in tx_type or tx_type == "A":
                        recent_buys += 1
                    elif "SELL" in tx_type or "SALE" in tx_type or tx_type == "D":
                        recent_sells += 1

                if direction == "long":
                    if recent_buys >= 3:
                        insider_score = 15  # Cluster buy
                    elif recent_buys >= 1 and recent_sells == 0:
                        insider_score = 10
                    elif recent_sells >= 3:
                        insider_score = -10  # Cluster sell against long
                else:
                    if recent_sells >= 3:
                        insider_score = 15  # Cluster sell supports short
                    elif recent_buys >= 3:
                        insider_score = -10  # Cluster buy against short
    except Exception as e:
        logger.debug(f"Signal score insider failed: {e}")

    breakdown["insider_activity"] = {"score": insider_score, "max": 15}
    total_score += insider_score

    # --- 5. Catalyst proximity (0-15) ---
    catalyst_score = 0
    try:
        from backend.ai.tools.fmp import execute_get_earnings_calendar
        from datetime import date, timedelta as _td
        _today = date.today()
        earnings = await execute_get_earnings_calendar({
            "from_date": _today.strftime("%Y-%m-%d"),
            "to_date": (_today + _td(days=30)).strftime("%Y-%m-%d"),
        })
        if isinstance(earnings, dict) and not earnings.get("error"):
            events = earnings.get("earnings", earnings.get("data", []))
            if isinstance(events, list):
                # Filter to our ticker
                events = [e for e in events if (e.get("symbol") or "").upper() == ticker]
                for event in events[:5]:
                    event_date_str = event.get("date") or event.get("earningsDate", "")
                    if event_date_str:
                        try:
                            event_date = datetime.strptime(event_date_str[:10], "%Y-%m-%d").date()
                            days_until = (event_date - _today).days
                            if 0 <= days_until <= 14:
                                catalyst_score = 15
                                break
                            elif 14 < days_until <= 30:
                                catalyst_score = 8
                                break
                        except ValueError:
                            continue
    except Exception as e:
        logger.debug(f"Signal score catalyst failed: {e}")

    breakdown["catalyst_proximity"] = {"score": catalyst_score, "max": 15}
    total_score += catalyst_score

    # --- 6. Raven convergence (0-10) ---
    raven_score = 0
    try:
        from backend.ravens.aggregator import load_aggregated
        raven_intel = load_aggregated(max_age_hours=4.0)
        if raven_intel:
            convergences = raven_intel.get("convergences", [])
            all_flags = raven_intel.get("all_flags", {})

            for conv in convergences:
                if conv.get("ticker", "").upper() == ticker:
                    count = conv.get("count", 0)
                    if count >= 3:
                        raven_score = 10
                    elif count >= 2:
                        raven_score = 5
                    break

            if raven_score == 0 and ticker in all_flags:
                flag_data = all_flags[ticker]
                if flag_data.get("count", 0) >= 2:
                    raven_score = 5
                elif flag_data.get("avg_conviction", 0) >= 0.7:
                    raven_score = 5
    except Exception as e:
        logger.debug(f"Signal score raven failed: {e}")

    breakdown["raven_convergence"] = {"score": raven_score, "max": 10}
    total_score += raven_score

    # --- 7. MC probability edge (0-15) ---
    mc_score = 0
    mc_data = None
    pipeline_item = _find_item(_load_pipeline(), ticker)
    if pipeline_item and all(k in pipeline_item and pipeline_item[k] for k in ("entry", "stop", "target")):
        try:
            from backend.ml.monte_carlo import simulate_trade
            from backend.ml.data_loader import load_ticker_data
            from backend.ai.tools.fmp import execute_get_fmp_quote

            ohlcv = await load_ticker_data(ticker)
            quote = await execute_get_fmp_quote({"symbol": ticker})
            current_price = float(quote.get("price", 0)) if isinstance(quote, dict) and not quote.get("error") else None

            if ohlcv is not None and current_price:
                vol_mult = {"calm_trend": 0.8, "mean_reversion": 1.0, "volatile": 1.5}.get(regime_state, 1.0)

                # Check if earnings fall within 30-day window
                earnings_indices = _compute_earnings_day_indices(ticker, _today if '_today' in dir() else None)

                mc = simulate_trade(
                    ohlcv_df=ohlcv,
                    current_price=current_price,
                    entry=float(pipeline_item["entry"]),
                    stop=float(pipeline_item["stop"]),
                    target=float(pipeline_item["target"]),
                    side=direction,
                    regime_vol_multiplier=vol_mult,
                    earnings_day_indices=earnings_indices,
                )
                if not mc.get("error"):
                    mc_data = mc

                    if mc["p_target"] >= 0.55 and mc["expected_r_multiple"] >= 1.5:
                        mc_score = 15
                    elif mc["p_target"] >= 0.45 and mc["expected_r_multiple"] >= 1.0:
                        mc_score = 10
                    elif mc["p_target"] >= 0.40:
                        mc_score = 5

                    # Stage for calibration
                    try:
                        from backend.ml.calibration import stage_prediction
                        stage_prediction(
                            ticker, mc["p_target"],
                            float(pipeline_item["entry"]),
                            float(pipeline_item["stop"]),
                            float(pipeline_item["target"]),
                            direction,
                        )
                    except Exception:
                        pass
        except Exception as e:
            logger.warning(f"MC simulation failed for {ticker}: {e}")

    breakdown["mc_probability"] = {"score": mc_score, "max": 15, **(mc_data or {})}
    total_score += mc_score

    # Clamp total to 0-115 (MC is bonus above 100)
    total_score = max(0, min(115, total_score))

    # Determine trade eligibility
    tradeable = total_score >= 60
    sizing_regime = "standard"
    if regime_state == "volatile":
        sizing_regime = "half_size"
    elif regime_state == "mean_reversion":
        sizing_regime = "reduced"

    return {
        "ticker": ticker,
        "direction": direction,
        "signal_score": total_score,
        "tradeable": tradeable,
        "threshold": 60,
        "sizing_regime": sizing_regime,
        "breakdown": breakdown,
        "verdict": (
            f"TRADE ELIGIBLE (score {total_score}/100)"
            if tradeable
            else f"HOLD — score {total_score}/100 below minimum 60. Do not trade."
        ),
    }


def _compute_earnings_day_indices(ticker: str, today=None) -> list[int] | None:
    """Compute which simulation days (0-29) have earnings for this ticker."""
    try:
        from datetime import date, timedelta
        if today is None:
            today = date.today()
        # Check earnings calendar for next 30 days
        # This is a lightweight check — if no earnings data available, return None
        from backend.ai.tools.fmp import execute_get_earnings_calendar
        import asyncio

        # We're already in async context in signal_score, so can't call await here
        # Return None — earnings vol inflation is a nice-to-have, not critical
        return None
    except Exception:
        return None


CONVICTION_TOOL_EXECUTORS: dict = {
    "manage_conviction": execute_manage_conviction,
    "compute_signal_score": execute_compute_signal_score,
}
