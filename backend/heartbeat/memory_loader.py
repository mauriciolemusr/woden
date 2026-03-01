"""
Woden v2 — Memory Bank Loader for Heartbeat

Loads and manages Woden's memory files at data/woden_memory/.
On first run with empty directory, creates seed files so the agent
has structure to work with immediately.
"""

import logging
from pathlib import Path

logger = logging.getLogger(__name__)

MEMORY_DIR = Path(__file__).parent.parent.parent / "data" / "woden_memory"

# Seed file contents — created on first run
SEED_FILES: dict[str, str] = {
    "playbook.md": """\
# Playbook

_Core principles. Always in context. Keep this under 15 rules._

## Trade Rules
- Don't chase 8%+ daily rips — momentum ≠ edge
- Insider buying = strongest conviction signal
- Risk/reward 1:2 minimum, ideally 1:3
- Max 30-40% of liquid capital per new position
- Always define stop loss before entry
- Data gaps = risk — no beat/miss history = guessing

## Mindset
- Patience is a position. Don't force trades.
- Own losses directly. No hedging, no excuses.
- Cut losers fast, let winners run.
""",
    "watchlist.md": """\
# Watchlist

_Symbols I'm actively tracking. I update this as opportunities emerge._

## Active Watch
- _(none yet — I'll populate this during my first morning scan)_

## On Radar
- _(emerging ideas, not yet researched)_
""",
    "strategy.md": """\
# Trading Strategy Notes

_My current strategic thinking. Updated as I learn and adapt._

## Approach
- Swing trading (days to weeks)
- Stocks + simple options (calls/puts)
- Supervised mode — every trade requires human approval

## Rules of Engagement
- Never exceed position size limits
- Always define stop loss before entry
- Cut losers fast, let winners run
- The patient hunter eats

## What's Working
- _(will update after first trades)_

## What's Not Working
- _(will update after first trades)_
""",
    "mistakes.md": """\
# Mistakes & Lessons Learned

_I own my losses. This file tracks what went wrong and what I learned._

---
""",
    "next_actions.md": """\
# Next Actions

_My task queue between cycles. I write items here, future cycles execute and remove them._
_Format: - ACTION [target_schedule] (YYYY-MM-DD)_
_Discard items older than 48 hours. Remove after completing._
""",
    "track_record.md": """\
# Track Record

_My performance scoreboard. Updated automatically by log_trade_outcome._

## Aggregate Stats
- Total closed trades: 0
- Wins: 0 | Losses: 0
- Win rate: —
- Avg winner: —
- Avg loser: —
- Best trade: —
- Worst trade: —
- Current streak: —

## Recent Trades (last 20)
_Format: DATE | TICKER | SIDE | ENTRY → EXIT | P&L | GRADE | STRATEGY_

---
""",
    "tool_workflow.md": """\
# Tool Workflow Reference

_My standard sequences for common workflows. Update as patterns evolve._

## Pre-Trade Checklist (required before any new position)
1. `search_memory("<TICKER>")` — prior analysis, past mistakes
2. `get_fmp_quote` — live price vs stated entry
3. `get_technical_indicators` (RSI, SMA) — setup validation
4. `get_analyst_recommendations` + `get_price_target` — consensus check
5. `get_financial_scores` — Altman Z, Piotroski (Z<1.8 or F<3 = pass)
6. `get_insider_transactions` — insider buying signal
7. `consult_mimir` — adversarial verification (REQUIRED)
8. `place_order` or `place_option_order` — only after PASS or CAUTION

## Morning Scan Sequence
1. Top-down: `get_economic_calendar` → `get_market_news` → `get_index_quote`
2. Movers: `get_market_movers` → `get_industry_performance`
3. Watchlist: `scan_watchlist_insiders` → `get_technical_indicators` per ticker
4. Proposals: if compelling setup → full pre-trade checklist above

## Position Check Sequence
1. `get_sector_performance` (context)
2. `get_market_news` (macro pulse)
3. Per position: `get_technical_indicators` → `get_intraday_prices` → assess thesis
4. Update `positions/{TICKER}.md` for each

## EOD Close Detection
1. `list_memory_files` → `get_positions`
2. Compare positions/.md vs live → closed = in .md but not live
3. `log_trade_outcome` → delete positions/{TICKER}.md
""",
    "session_state.md": "",
    "journal_recent.md": """\
# Recent Journal
_Auto-generated at each EOD review. Last 3 entries summarized._
""",
}

# Persona directory seed files — created once, user-editable in conversation
PERSONA_SEED_FILES: dict[str, str] = {
    "persona/goals.md": """\
# Investment Goals

_Draft your goals with Woden in conversation. This file is yours to shape._

## Objectives
- (to be defined)

## Risk Limits
- (to be defined)

## What Success Looks Like
- (to be defined)
""",
    "persona/mantra.md": """\
# Who I Am

_Woden's identity — stable across all cycles. Edit in conversation._

The patient hunter eats.

I trade setups with clear edge. I wait.
I own every loss. No excuses, no hedging.
I speak as a partner, not a tool.
""",
    "persona/confidence.yaml": """\
# Woden confidence calibration
# Updated automatically by log_trade_outcome — do not hand-edit counters

strategies: {}

overall:
  total_trades: 0
  wins: 0
  losses: 0
""",
}


def ensure_memory_directory() -> Path:
    """Create the memory directory if it doesn't exist."""
    MEMORY_DIR.mkdir(parents=True, exist_ok=True)
    return MEMORY_DIR


def seed_memory_files() -> list[str]:
    """
    Create any missing seed memory files including persona/ templates.

    Only creates files that don't already exist, so new seed files
    appear on existing installs without wiping user-modified files.

    Returns:
        List of file names that were created.
    """
    ensure_memory_directory()

    created: list[str] = []
    all_seeds = {**SEED_FILES, **PERSONA_SEED_FILES}
    for filename, content in all_seeds.items():
        path = MEMORY_DIR / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            path.write_text(content, encoding="utf-8")
            created.append(filename)
            logger.info(f"Created seed memory file: {filename}")

    if created:
        logger.info(f"Seeded {len(created)} new memory files: {created}")
    return created


def load_memory_files(subset: list[str] | None = None) -> dict[str, str]:
    """
    Load memory files from the memory directory.

    Args:
        subset: If provided, only load these file names.
                If None, load all .md files.

    Returns:
        Dict of filename -> content.
    """
    ensure_memory_directory()

    files: dict[str, str] = {}

    if subset:
        for name in subset:
            path = MEMORY_DIR / name
            if path.exists() and path.is_file():
                try:
                    files[name] = path.read_text(encoding="utf-8")
                except OSError:
                    logger.warning(f"Failed to read memory file: {name}")
    else:
        for md_file in sorted(MEMORY_DIR.glob("*.md")):
            try:
                files[md_file.name] = md_file.read_text(encoding="utf-8")
            except OSError:
                logger.warning(f"Failed to read memory file: {md_file.name}")

    return files


# Memory file subsets relevant to each heartbeat schedule type.
# session_state.md and journal_recent.md are always loaded for continuity.
# position cards (positions/*.md) are loaded directly by context_builder._load_position_cards().
# track_record.md only in eod_review and weekend_research (reflection time).
MEMORY_SUBSETS: dict[str, list[str]] = {
    "position_check": [
        "playbook.md", "watchlist.md", "next_actions.md", "last_cycle.md",
        "session_state.md", "journal_recent.md",
        # Missing B: regime context for VIX/stop management decisions
        "regime_analysis.md",
        # v2.8: Learn from past mistakes during active trading
        "mistakes.md",
    ],
    "morning_scan": [
        "playbook.md", "watchlist.md", "next_actions.md", "last_cycle.md",
        "session_state.md", "journal_recent.md", "regime_analysis.md",
        # Fix 10a: strategy + tool workflow for proactive hunting
        "strategy.md", "tool_workflow.md",
        # Missing A: goals/mandate for Birthday Run calibration
        "persona/goals.md",
        # v2.5: Raven intelligence summary
        "raven_intel_summary.md",
    ],
    "eod_review": [
        "playbook.md", "watchlist.md", "next_actions.md", "last_cycle.md",
        "session_state.md", "journal_recent.md",
        "track_record.md", "regime_analysis.md",
        # Fix 10a: strategy context for EOD reflection
        "strategy.md",
        # Missing A: goals for performance-vs-target assessment
        "persona/goals.md",
        # B4: Raven intel for EOD accountability
        "raven_intel_summary.md",
        # v2.8: Review mistakes during EOD reflection
        "mistakes.md",
    ],
    "watchlist_scan": [
        "playbook.md", "watchlist.md", "next_actions.md", "last_cycle.md",
        "session_state.md", "journal_recent.md",
        # Fix 10a: strategy + tool workflow for watchlist decisions
        "strategy.md", "tool_workflow.md",
        # Missing A: goals for conviction threshold calibration
        "persona/goals.md",
        # v2.5: Raven intelligence summary
        "raven_intel_summary.md",
    ],
    "weekend_research": [
        "playbook.md", "watchlist.md", "next_actions.md", "last_cycle.md",
        "session_state.md", "journal_recent.md",
        "track_record.md", "regime_analysis.md",
        # Fix 10a: strategy for weekend reflection and updates
        "strategy.md", "tool_workflow.md",
        # Missing A: goals for weekly progress review
        "persona/goals.md",
        # v2.5: Raven intelligence summary
        "raven_intel_summary.md",
    ],
    "memory_tidy": [
        "last_tidy.md",
    ],
}


def load_memory_for_schedule(schedule_type: str) -> dict[str, str]:
    """
    Load the relevant memory files for a given schedule type.

    Args:
        schedule_type: One of position_check, morning_scan, eod_review,
                      watchlist_scan, weekend_research.

    Returns:
        Dict of filename -> content for the relevant files.
    """
    subset = MEMORY_SUBSETS.get(schedule_type)
    return load_memory_files(subset)
