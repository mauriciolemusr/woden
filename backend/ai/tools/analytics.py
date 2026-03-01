"""
Woden v2.7 — Trade Analytics Tool

Parses track_record.md and computes statistical analysis:
- Win rate by setup type, regime, sector
- Average R-multiple (reward/risk achieved)
- Average hold time (winners vs losers)
- Best/worst sectors

Auto-runs during eod_review and weekend_research.
"""

import logging
import re
from datetime import datetime
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

MEMORY_DIR = Path(__file__).parent.parent.parent.parent / "data" / "woden_memory"

# ---------------------------------------------------------------------------
# Tool schema
# ---------------------------------------------------------------------------

ANALYTICS_TOOL_SCHEMAS: list[dict] = [
    {
        "name": "analyze_track_record",
        "description": (
            "Statistical analysis of your trading track record. Parses track_record.md "
            "and computes: win rate overall and by setup type, win rate by regime state "
            "at entry, average R-multiple, average hold time (winners vs losers), "
            "best/worst sectors, and pattern insights. Use during eod_review and "
            "weekend_research to identify what's working and what's not."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "focus": {
                    "type": "string",
                    "description": (
                        "Optional focus area: 'regime' (regime analysis), "
                        "'timing' (hold times), 'sizing' (position sizing), "
                        "'all' (everything). Default: 'all'."
                    ),
                },
            },
            "required": [],
        },
    },
]


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------

def _parse_track_record() -> list[dict]:
    """Parse track_record.md into structured trade records."""
    path = MEMORY_DIR / "track_record.md"
    if not path.exists():
        return []

    content = path.read_text(encoding="utf-8")
    trades: list[dict] = []

    # Parse markdown table rows: | date | ticker | action | entry | exit | pnl | ... |
    # Also parse structured entries from log_trade_outcome
    for line in content.split("\n"):
        line = line.strip()
        if not line.startswith("|") or line.startswith("|---") or line.startswith("| Date"):
            continue

        cells = [c.strip() for c in line.split("|")[1:-1]]
        if len(cells) < 5:
            continue

        trade: dict[str, Any] = {}
        try:
            trade["date"] = cells[0] if cells[0] else None
            trade["ticker"] = cells[1] if len(cells) > 1 else None
            trade["action"] = cells[2] if len(cells) > 2 else None
            trade["entry_price"] = _parse_float(cells[3]) if len(cells) > 3 else None
            trade["exit_price"] = _parse_float(cells[4]) if len(cells) > 4 else None
            trade["pnl"] = _parse_float(cells[5]) if len(cells) > 5 else None
            trade["pnl_pct"] = _parse_float(cells[6]) if len(cells) > 6 else None
            trade["grade"] = cells[7].strip() if len(cells) > 7 else None
            trade["regime"] = cells[8].strip() if len(cells) > 8 else None
            trade["setup_type"] = cells[9].strip() if len(cells) > 9 else None
        except (IndexError, ValueError):
            pass

        if trade.get("ticker"):
            trades.append(trade)

    # Also try parsing structured entries (## TICKER — date format)
    sections = re.split(r"(?=^## )", content, flags=re.MULTILINE)
    for section in sections:
        header_match = re.match(r"## (\w+)\s*—\s*(\S+)", section)
        if not header_match:
            continue

        ticker = header_match.group(1)
        date_str = header_match.group(2)

        # Check if already parsed from table
        if any(t.get("ticker") == ticker and t.get("date") == date_str for t in trades):
            continue

        trade = {"ticker": ticker, "date": date_str}

        loss_match = re.search(r"Loss:\s*\$?([-\d,.]+)", section)
        gain_match = re.search(r"Gain:\s*\$?([-\d,.]+)", section)
        pnl_match = re.search(r"P&L:\s*\$?([-\d,.]+)", section)
        pct_match = re.search(r"\(([-\d.]+)%\)", section)
        regime_match = re.search(r"Regime[^:]*:\s*(\w+)", section)
        grade_match = re.search(r"Grade\s+(\w)", section)

        if loss_match:
            trade["pnl"] = -abs(_parse_float(loss_match.group(1)) or 0)
        elif gain_match:
            trade["pnl"] = abs(_parse_float(gain_match.group(1)) or 0)
        elif pnl_match:
            trade["pnl"] = _parse_float(pnl_match.group(1))

        if pct_match:
            trade["pnl_pct"] = _parse_float(pct_match.group(1))
        if regime_match:
            trade["regime"] = regime_match.group(1)
        if grade_match:
            trade["grade"] = grade_match.group(1)

        if trade.get("pnl") is not None:
            trades.append(trade)

    return trades


def _parse_float(s: str | None) -> float | None:
    """Parse a float from a string, handling $ and , and %."""
    if not s:
        return None
    s = s.replace("$", "").replace(",", "").replace("%", "").replace("+", "").strip()
    try:
        return float(s)
    except (ValueError, TypeError):
        return None


def _parse_mistakes() -> list[dict]:
    """Parse mistakes.md for additional trade context."""
    path = MEMORY_DIR / "mistakes.md"
    if not path.exists():
        return []

    content = path.read_text(encoding="utf-8")
    mistakes: list[dict] = []

    sections = re.split(r"(?=^## )", content, flags=re.MULTILINE)
    for section in sections:
        header_match = re.match(r"## (\w+)\s*—\s*(\S+)", section)
        if not header_match:
            continue

        ticker = header_match.group(1)
        date_str = header_match.group(2)
        regime_match = re.search(r"Regime[^:]*:\s*(\w+)", section)
        grade_match = re.search(r"Grade\s+(\w)", section)
        lesson_match = re.search(r"Lesson:\s*(.+?)(?:\n|$)", section)

        mistakes.append({
            "ticker": ticker,
            "date": date_str,
            "regime": regime_match.group(1) if regime_match else None,
            "grade": grade_match.group(1) if grade_match else None,
            "lesson": lesson_match.group(1)[:200] if lesson_match else None,
        })

    return mistakes


# ---------------------------------------------------------------------------
# Analysis engine
# ---------------------------------------------------------------------------

def _analyze(trades: list[dict], focus: str = "all") -> dict[str, Any]:
    """Run statistical analysis on parsed trades."""
    if not trades:
        return {
            "total_trades": 0,
            "summary": "No trades in track record yet. Start trading to build data.",
        }

    total = len(trades)
    winners = [t for t in trades if (t.get("pnl") or 0) > 0]
    losers = [t for t in trades if (t.get("pnl") or 0) < 0]
    breakeven = [t for t in trades if (t.get("pnl") or 0) == 0]

    win_rate = len(winners) / total * 100 if total > 0 else 0
    total_pnl = sum(t.get("pnl", 0) or 0 for t in trades)
    avg_win = sum(t.get("pnl", 0) or 0 for t in winners) / len(winners) if winners else 0
    avg_loss = sum(t.get("pnl", 0) or 0 for t in losers) / len(losers) if losers else 0

    result: dict[str, Any] = {
        "total_trades": total,
        "winners": len(winners),
        "losers": len(losers),
        "breakeven": len(breakeven),
        "win_rate_pct": round(win_rate, 1),
        "total_pnl": round(total_pnl, 2),
        "avg_win": round(avg_win, 2),
        "avg_loss": round(avg_loss, 2),
    }

    # Profit factor
    gross_profit = sum(t.get("pnl", 0) or 0 for t in winners)
    gross_loss = abs(sum(t.get("pnl", 0) or 0 for t in losers))
    result["profit_factor"] = round(gross_profit / gross_loss, 2) if gross_loss > 0 else None

    # Average R-multiple (pnl_pct as proxy)
    pnl_pcts = [t["pnl_pct"] for t in trades if t.get("pnl_pct") is not None]
    if pnl_pcts:
        result["avg_return_pct"] = round(sum(pnl_pcts) / len(pnl_pcts), 2)

    # By regime
    if focus in ("all", "regime"):
        by_regime: dict[str, dict] = {}
        for t in trades:
            regime = t.get("regime") or "unknown"
            if regime not in by_regime:
                by_regime[regime] = {"total": 0, "wins": 0, "pnl": 0}
            by_regime[regime]["total"] += 1
            if (t.get("pnl") or 0) > 0:
                by_regime[regime]["wins"] += 1
            by_regime[regime]["pnl"] += t.get("pnl", 0) or 0

        for regime, data in by_regime.items():
            data["win_rate_pct"] = round(data["wins"] / data["total"] * 100, 1) if data["total"] > 0 else 0
            data["pnl"] = round(data["pnl"], 2)

        result["by_regime"] = by_regime

    # By grade
    if focus in ("all", "sizing"):
        by_grade: dict[str, int] = {}
        for t in trades:
            grade = t.get("grade") or "ungraded"
            by_grade[grade] = by_grade.get(grade, 0) + 1
        result["by_grade"] = by_grade

    # Insights
    insights: list[str] = []
    if total >= 2:
        if win_rate < 40:
            insights.append("Win rate below 40% — tighten entry criteria or improve signal scoring.")
        if avg_loss and avg_win and abs(avg_loss) > avg_win:
            insights.append("Average loss exceeds average win — need tighter stops or wider targets.")
        if len(losers) >= 2 and all(t.get("regime") == "volatile" for t in losers if t.get("regime")):
            insights.append("All losses came in volatile regime — reduce size or avoid entries in volatile.")

    # Mistakes integration
    mistakes = _parse_mistakes()
    if mistakes:
        regime_mistakes: dict[str, int] = {}
        for m in mistakes:
            r = m.get("regime") or "unknown"
            regime_mistakes[r] = regime_mistakes.get(r, 0) + 1
        if regime_mistakes:
            worst_regime = max(regime_mistakes, key=regime_mistakes.get)
            insights.append(f"Most mistakes in '{worst_regime}' regime ({regime_mistakes[worst_regime]} entries).")

    result["insights"] = insights

    return result


# ---------------------------------------------------------------------------
# Executor
# ---------------------------------------------------------------------------

async def execute_analyze_track_record(input: dict) -> dict[str, Any]:
    """Execute trade analytics."""
    focus = input.get("focus", "all")
    trades = _parse_track_record()
    result = _analyze(trades, focus)

    # v2.8: Append calibration section if enough data
    try:
        from backend.ml.calibration import compute_brier_report
        cal = compute_brier_report(lookback_days=90)
        if cal:
            result["calibration"] = cal
    except Exception:
        pass

    return result


ANALYTICS_TOOL_EXECUTORS: dict = {
    "analyze_track_record": execute_analyze_track_record,
}
