"""
Woden v2 — Memory Bank Loader for Heartbeat

Loads and manages Woden's memory files at data/woden_memory/.
On first run with empty directory, creates seed files so the agent
has structure to work with immediately.
"""

import logging
from pathlib import Path

logger = logging.getLogger(__name__)

MEMORY_DIR = Path("data/woden_memory")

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
    "journal.md": """\
# Woden's Trading Journal

_This is my trading journal. I'll record daily observations, \
trade rationales, and lessons learned here._

---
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

_My performance scoreboard. I update this after every closed trade._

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
_Format: DATE | TICKER | SIDE | ENTRY → EXIT | P&L | THESIS GRADE (A/B/C/F)_

---
""",
}


def ensure_memory_directory() -> Path:
    """Create the memory directory if it doesn't exist."""
    MEMORY_DIR.mkdir(parents=True, exist_ok=True)
    return MEMORY_DIR


def seed_memory_files() -> list[str]:
    """
    Create any missing seed memory files.

    Only creates files that don't already exist, so new seed files
    (e.g. next_actions.md, track_record.md) appear on existing installs
    without wiping user-modified files.

    Returns:
        List of file names that were created.
    """
    ensure_memory_directory()

    created: list[str] = []
    for filename, content in SEED_FILES.items():
        path = MEMORY_DIR / filename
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


# Memory file subsets relevant to each heartbeat schedule type
# next_actions.md and last_cycle.md are in every schedule for cross-cycle continuity.
# track_record.md only in eod_review and weekend_research (reflection time).
MEMORY_SUBSETS: dict[str, list[str]] = {
    "position_check": ["playbook.md", "watchlist.md", "next_actions.md", "last_cycle.md"],
    "morning_scan": ["playbook.md", "watchlist.md", "next_actions.md", "last_cycle.md", "regime_analysis.md"],
    "eod_review": ["playbook.md", "watchlist.md", "next_actions.md", "last_cycle.md", "track_record.md", "regime_analysis.md"],
    "watchlist_scan": ["playbook.md", "watchlist.md", "next_actions.md", "last_cycle.md"],
    "weekend_research": ["playbook.md", "watchlist.md", "next_actions.md", "last_cycle.md", "track_record.md", "regime_analysis.md"],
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
