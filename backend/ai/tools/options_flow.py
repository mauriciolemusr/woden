"""
Woden v2 — Options Flow Scanner

Full-chain scan via E*Trade API across ALL expiries and ALL strikes.
Detects unusual activity, builds expiry-level heatmaps, and surfaces
the complete options landscape for each symbol.

Uses the existing broker client — no extra API costs.
Rate-limited to 2 req/sec by the broker client's built-in throttle.
"""

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

PIPELINE_PATH = Path(__file__).parent.parent.parent.parent / "data" / "conviction_pipeline.json"
MEMORY_DIR = Path(__file__).parent.parent.parent.parent / "data" / "woden_memory"

# Thresholds
VOL_OI_THRESHOLD = 3.0       # volume / open_interest ratio to flag
MIN_VOLUME = 50               # ignore very low-volume noise
MIN_OI = 10                   # ignore strikes with trivial OI for ratio calc
MAX_SYMBOLS_PER_SCAN = 8      # each symbol fetches ALL expiries — keep this sane


# ---------------------------------------------------------------------------
# Tool schema
# ---------------------------------------------------------------------------

OPTIONS_FLOW_TOOL_SCHEMAS: list[dict] = [
    {
        "name": "scan_options_flow",
        "description": (
            "Full options flow scan across ALL expiries and ALL strikes for given symbols. "
            "Fetches every available contract from E*Trade, computes unusual activity flags, "
            "builds per-expiry heatmaps (volume, OI, IV, put/call skew), and surfaces "
            "the highest-conviction flow signals. Defaults to positions + pipeline tickers. "
            "Slow (~15s per symbol, max 8 symbols per scan, ~2min total batch time) "
            "but gives the complete picture."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "symbols": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": (
                        "Tickers to scan. If empty, auto-collects from positions "
                        "and conviction pipeline. Max 8."
                    ),
                },
                "vol_oi_threshold": {
                    "type": "number",
                    "description": (
                        "Minimum volume/OI ratio to flag as unusual (default: 3.0)"
                    ),
                },
                "min_volume": {
                    "type": "integer",
                    "description": "Minimum absolute volume to consider (default: 50)",
                },
            },
            "required": [],
        },
    },
]


# ---------------------------------------------------------------------------
# Helpers: auto-collect scan targets
# ---------------------------------------------------------------------------

def _get_position_tickers() -> list[str]:
    """Extract tickers from position memory cards."""
    positions_dir = MEMORY_DIR / "positions"
    if not positions_dir.exists():
        return []
    tickers = []
    for card in positions_dir.glob("*.md"):
        ticker = card.stem.upper()
        if ticker and not ticker.startswith("_"):
            tickers.append(ticker)
    return tickers


def _get_pipeline_tickers() -> list[str]:
    """Extract tickers from conviction pipeline (RESEARCHED and above)."""
    if not PIPELINE_PATH.exists():
        return []
    try:
        data = json.loads(PIPELINE_PATH.read_text(encoding="utf-8"))
        items = data if isinstance(data, list) else data.get("items", [])
        return [
            item["ticker"].upper()
            for item in items
            if item.get("ticker")
            and item.get("stage", "") in (
                "RESEARCHED", "THESIS_FORMED", "VERIFIED", "READY_TO_TRADE"
            )
        ]
    except (json.JSONDecodeError, OSError):
        return []


def _auto_collect_symbols() -> list[str]:
    """Build scan list from positions + pipeline, deduplicated."""
    seen = set()
    symbols = []
    for ticker in _get_position_tickers() + _get_pipeline_tickers():
        if ticker not in seen:
            seen.add(ticker)
            symbols.append(ticker)
    return symbols[:MAX_SYMBOLS_PER_SCAN]


# ---------------------------------------------------------------------------
# Core: full chain scan for a single symbol
# ---------------------------------------------------------------------------

def _classify_expiry(expiry_str: str) -> str:
    """Classify expiry as weekly/monthly/quarterly/leap."""
    try:
        exp_date = datetime.strptime(expiry_str, "%Y-%m-%d")
        days_out = (exp_date - datetime.now()).days
        if days_out <= 7:
            return "weekly"
        elif days_out <= 45:
            return "monthly"
        elif days_out <= 180:
            return "quarterly"
        else:
            return "leap"
    except ValueError:
        return "unknown"


async def _scan_symbol(
    client,
    symbol: str,
    vol_oi_thresh: float,
    min_vol: int,
) -> dict[str, Any]:
    """
    Full chain scan for one symbol: ALL expiries, ALL strikes.

    Returns:
    - Per-expiry breakdown (volume, OI, IV, put/call)
    - Top unusual flags across entire chain
    - Heaviest volume contracts
    - Aggregate flow summary
    """
    # Step 1: fetch all expiry dates
    try:
        expiry_resp = await client.get_option_expiry_dates(symbol)
    except Exception as e:
        return {"symbol": symbol, "error": f"Failed to get expiries: {e}"}

    expiry_data = expiry_resp.get("OptionExpireDateResponse", {})
    expiries = expiry_data.get("ExpirationDate", [])
    if isinstance(expiries, dict):
        expiries = [expiries]

    if not expiries:
        return {"symbol": symbol, "error": "No expiry dates found"}

    # Step 2: fetch chain for EVERY expiry
    expiry_summaries: list[dict] = []
    all_unusual: list[dict] = []
    all_heavy_volume: list[dict] = []
    total_call_vol = 0
    total_put_vol = 0
    total_call_oi = 0
    total_put_oi = 0
    total_contracts_scanned = 0
    errors = 0

    for exp in expiries:
        year = exp.get("year")
        month = exp.get("month")
        day = exp.get("day")
        if not (year and month and day):
            continue

        expiry_str = f"{year}-{int(month):02d}-{int(day):02d}"
        expiry_type = _classify_expiry(expiry_str)

        try:
            chain_resp = await client.get_option_chains(
                symbol=symbol,
                expiry_year=int(year),
                expiry_month=int(month),
                expiry_day=int(day),
                no_of_strikes=None,  # omit param — E*Trade returns all strikes
                chain_type="CALLPUT",
            )
        except Exception as e:
            logger.debug(f"Options flow: chain failed {symbol} {expiry_str}: {e}")
            errors += 1
            continue

        chain_data = chain_resp.get("OptionChainResponse", {})
        pairs = chain_data.get("OptionPair", [])
        if isinstance(pairs, dict):
            pairs = [pairs]

        # Per-expiry accumulators
        exp_call_vol = 0
        exp_put_vol = 0
        exp_call_oi = 0
        exp_put_oi = 0
        exp_iv_sum = 0.0
        exp_iv_count = 0
        exp_contracts = 0

        for pair in pairs:
            for side in ("Call", "Put"):
                opt = pair.get(side)
                if not opt:
                    continue

                volume = opt.get("volume", 0) or 0
                oi = opt.get("openInterest", 0) or 0
                strike = opt.get("strikePrice", 0)
                bid = opt.get("bid", 0) or 0
                ask = opt.get("ask", 0) or 0
                last = opt.get("lastPrice", 0) or 0
                greeks = opt.get("OptionGreeks", {})
                iv = greeks.get("iv", 0) or 0
                delta = greeks.get("delta", 0) or 0

                exp_contracts += 1
                total_contracts_scanned += 1

                if side == "Call":
                    exp_call_vol += volume
                    exp_call_oi += oi
                else:
                    exp_put_vol += volume
                    exp_put_oi += oi

                if iv and iv > 0:
                    exp_iv_sum += iv
                    exp_iv_count += 1

                # Flag unusual: vol/OI spike with meaningful volume
                if volume >= min_vol and oi >= MIN_OI:
                    vol_oi_ratio = volume / oi
                    if vol_oi_ratio >= vol_oi_thresh:
                        mid = (bid + ask) / 2 if (bid and ask) else last
                        notional = volume * mid * 100
                        all_unusual.append({
                            "type": side.lower(),
                            "strike": strike,
                            "expiry": expiry_str,
                            "expiry_type": expiry_type,
                            "volume": volume,
                            "open_interest": oi,
                            "vol_oi_ratio": round(vol_oi_ratio, 1),
                            "iv": round(iv * 100, 1) if iv else None,
                            "delta": round(delta, 3),
                            "bid": bid,
                            "ask": ask,
                            "last": last,
                            "est_notional": round(notional, 0),
                        })

                # Track heavy volume contracts (top flow regardless of OI)
                if volume >= min_vol * 2:
                    mid = (bid + ask) / 2 if (bid and ask) else last
                    all_heavy_volume.append({
                        "type": side.lower(),
                        "strike": strike,
                        "expiry": expiry_str,
                        "expiry_type": expiry_type,
                        "volume": volume,
                        "open_interest": oi,
                        "iv": round(iv * 100, 1) if iv else None,
                        "delta": round(delta, 3),
                        "last": last,
                        "est_notional": round(volume * mid * 100, 0),
                    })

        # Accumulate totals
        total_call_vol += exp_call_vol
        total_put_vol += exp_put_vol
        total_call_oi += exp_call_oi
        total_put_oi += exp_put_oi

        # Only include expiry in summary if it had any activity
        if exp_call_vol + exp_put_vol > 0 or exp_call_oi + exp_put_oi > 0:
            avg_iv = round((exp_iv_sum / exp_iv_count) * 100, 1) if exp_iv_count > 0 else None
            exp_pc = round(exp_put_vol / exp_call_vol, 2) if exp_call_vol > 0 else None
            expiry_summaries.append({
                "expiry": expiry_str,
                "type": expiry_type,
                "call_volume": exp_call_vol,
                "put_volume": exp_put_vol,
                "call_oi": exp_call_oi,
                "put_oi": exp_put_oi,
                "put_call_ratio": exp_pc,
                "avg_iv": avg_iv,
                "contracts": exp_contracts,
            })

    # Sort unusual by vol/OI ratio descending, take top 20
    all_unusual.sort(key=lambda x: x["vol_oi_ratio"], reverse=True)
    top_unusual = all_unusual[:20]

    # Sort heavy volume by volume descending, take top 15
    all_heavy_volume.sort(key=lambda x: x["volume"], reverse=True)
    top_heavy = all_heavy_volume[:15]

    # Aggregate
    overall_pc = round(total_put_vol / total_call_vol, 2) if total_call_vol > 0 else None
    overall_oi_pc = round(total_put_oi / total_call_oi, 2) if total_call_oi > 0 else None

    return {
        "symbol": symbol,
        "total_expiries_scanned": len(expiry_summaries),
        "total_contracts_scanned": total_contracts_scanned,
        "fetch_errors": errors,
        "aggregate": {
            "total_call_volume": total_call_vol,
            "total_put_volume": total_put_vol,
            "total_call_oi": total_call_oi,
            "total_put_oi": total_put_oi,
            "volume_put_call_ratio": overall_pc,
            "oi_put_call_ratio": overall_oi_pc,
        },
        "expiry_heatmap": expiry_summaries,
        "unusual_activity": top_unusual,
        "unusual_count": len(all_unusual),
        "heaviest_volume": top_heavy,
    }


# ---------------------------------------------------------------------------
# Executor
# ---------------------------------------------------------------------------

async def execute_scan_options_flow(input: dict) -> dict:
    """Full options flow scan across all expiries and strikes."""
    from backend.ai.tools.broker import _require_client

    client = _require_client()

    symbols = input.get("symbols") or []
    if not symbols:
        symbols = _auto_collect_symbols()

    if not symbols:
        return {
            "error": "No symbols to scan. Provide symbols or add tickers to positions/pipeline.",
        }

    symbols = [s.upper().strip() for s in symbols][:MAX_SYMBOLS_PER_SCAN]
    vol_oi_thresh = input.get("vol_oi_threshold", VOL_OI_THRESHOLD)
    min_vol = input.get("min_volume", MIN_VOLUME)

    results = []
    for symbol in symbols:
        result = await _scan_symbol(client, symbol, vol_oi_thresh, min_vol)
        results.append(result)

    # Sort by unusual activity count
    results.sort(key=lambda r: r.get("unusual_count", 0), reverse=True)

    total_unusual = sum(r.get("unusual_count", 0) for r in results)
    total_contracts = sum(r.get("total_contracts_scanned", 0) for r in results)

    return {
        "scanned_symbols": len(symbols),
        "total_contracts_scanned": total_contracts,
        "total_unusual_strikes": total_unusual,
        "results": results,
        "thresholds": {
            "vol_oi_ratio": vol_oi_thresh,
            "min_volume": min_vol,
        },
        "reading_guide": (
            "vol_oi_ratio = today's volume / open interest. "
            ">3x = likely new positioning (not rolling). "
            "volume_put_call_ratio >1.0 = bearish flow, <0.7 = bullish flow. "
            "oi_put_call_ratio = structural positioning (longer-term sentiment). "
            "expiry_heatmap shows where flow concentrates across the term structure. "
            "heaviest_volume = largest absolute bets regardless of OI. "
            "Check delta for directional conviction. LEAPs with unusual flow = big thesis bets."
        ),
    }


OPTIONS_FLOW_TOOL_EXECUTORS: dict[str, Any] = {
    "scan_options_flow": execute_scan_options_flow,
}
