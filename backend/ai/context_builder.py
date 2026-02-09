"""
Woden v2 — Dynamic Context Builder

Assembles the context section injected into the system prompt on every call.
Keeps output concise (~1500 tokens max) so the full prompt stays under 4000.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from backend.config import config


# Where Woden's memory files live
MEMORY_DIR = Path(__file__).parent.parent.parent / "data" / "woden_memory"


async def build_agent_context(
    positions: list[dict[str, Any]] | None = None,
    account: dict[str, Any] | None = None,
    market_state: dict[str, Any] | None = None,
    memory_files: dict[str, str] | None = None,
    recent_pnl: float | None = None,
    sizing: dict[str, Any] | None = None,
    broker_connected: bool = False,
    conversation_summary: str | None = None,
) -> str:
    """
    Build the dynamic context string for the system prompt.

    All parameters are optional — the builder includes only sections that
    have data, keeping the prompt lean.

    Args:
        positions: List of open position dicts, each with keys like
                   symbol, quantity, avg_cost, current_price, unrealized_pnl.
        account: Account summary dict with keys like
                 buying_power, total_value, cash, max_position_dollars.
        market_state: Dict with keys like is_open, next_open, next_close.
        memory_files: Dict of file_path -> content from data/woden_memory/.
                      Typically includes watchlist, journal entries, etc.
        recent_pnl: Recent realized P&L in dollars. Used for tone calibration.
        sizing: Position sizing context from position_sizer.build_sizing_context().
                Dict with max_position_usd, available_balance, current_exposure.

    Returns:
        Formatted context string ready for injection into the system prompt.
    """
    sections: list[str] = []

    # -- Timestamp & market state --
    sections.append(_build_time_section(market_state))

    # -- Broker status --
    if not broker_connected:
        sections.append(
            "**Broker:** NOT CONNECTED — E*Trade authentication required. "
            "Broker tools unavailable. FMP research tools (news, financials, "
            "technicals, quotes, screener) are active."
        )

    # -- Account & sizing --
    if account:
        sections.append(_build_account_section(account))

    # -- Position sizing constraints --
    if sizing:
        sections.append(_build_sizing_section(sizing))

    # -- Open positions --
    if positions:
        sections.append(_build_positions_section(positions))

    # -- Recent P&L (tone calibration) --
    if recent_pnl is not None:
        sections.append(_build_pnl_section(recent_pnl))

    # -- Earlier conversation summary (bridging dropped messages) --
    if conversation_summary:
        # Cap at ~300 tokens to stay within system prompt budget
        if len(conversation_summary) > 1200:
            conversation_summary = conversation_summary[:1200] + "..."
        sections.append(
            f"**Earlier conversation (summary)**\n{conversation_summary}"
        )

    # -- Memory: watchlist, strategy, journal --
    if memory_files:
        watchlist = _extract_memory(memory_files, "watchlist")
        if watchlist:
            sections.append(f"**Watchlist**\n{watchlist}")

        strategy = _extract_memory(memory_files, "strategy")
        if strategy:
            # Truncate to ~400 chars to save tokens
            if len(strategy) > 400:
                strategy = strategy[:400] + "\n..."
            sections.append(f"**Strategy**\n{strategy}")

        journal = _extract_memory(memory_files, "journal")
        if journal:
            # Truncate journal to last ~500 chars to save tokens
            if len(journal) > 500:
                journal = "...\n" + journal[-500:]
            sections.append(f"**Recent journal**\n{journal}")

    return "\n\n".join(sections)


# ---------------------------------------------------------------------------
# Internal section builders
# ---------------------------------------------------------------------------


def _build_time_section(market_state: dict[str, Any] | None) -> str:
    user_tz = ZoneInfo(config.get("user.timezone", "America/Chicago"))
    et_tz = ZoneInfo("America/New_York")
    now_user = datetime.now(user_tz)
    now_et = now_user.astimezone(et_tz)

    # "Sunday, Feb 9, 10:42 PM CST (11:42 PM ET)"
    time_str = (
        f"{now_user.strftime('%A, %b %-d, %-I:%M %p %Z')}"
        f" ({now_et.strftime('%-I:%M %p ET')})"
    )

    if market_state:
        status = "OPEN" if market_state.get("is_open") else "CLOSED"
        line = f"**Time:** {time_str} | Market: {status}"

        # Show session detail if not regular hours
        session = market_state.get("session")
        if session and session not in ("regular", "closed"):
            line += f" ({session.replace('_', '-')})"

        # Show next open in user's local time when market is closed
        if not market_state.get("is_open") and market_state.get("next_open"):
            next_open = market_state["next_open"]
            if isinstance(next_open, datetime):
                next_local = next_open.astimezone(user_tz)
                line += f" | Opens: {next_local.strftime('%a %-I:%M %p %Z')}"
            else:
                line += f" | Opens: {next_open}"

        # Note holidays
        if market_state.get("is_holiday") and market_state.get("holiday_name"):
            line += f" ({market_state['holiday_name']})"

        return line

    return f"**Time:** {time_str}"


def _build_account_section(account: dict[str, Any]) -> str:
    lines = ["**Account**"]

    if "buying_power" in account:
        lines.append(f"- Buying power: ${account['buying_power']:,.2f}")
    if "total_value" in account:
        lines.append(f"- Portfolio value: ${account['total_value']:,.2f}")
    if "cash" in account:
        lines.append(f"- Cash: ${account['cash']:,.2f}")
    if "max_position_dollars" in account:
        lines.append(f"- Max position size: ${account['max_position_dollars']:,.2f}")

    return "\n".join(lines)


def _build_sizing_section(sizing: dict[str, Any]) -> str:
    max_pos = sizing.get("max_position_usd", 0)
    balance = sizing.get("available_balance", 0)
    exposure = sizing.get("current_exposure", 0)

    lines = ["**Position Sizing**"]
    lines.append(f"- Max per position: ${max_pos:,.2f}")
    lines.append(f"- Available balance: ${balance:,.2f}")
    lines.append(f"- Current total exposure: ${exposure:,.2f}")

    by_ticker = sizing.get("exposure_by_ticker", {})
    if by_ticker:
        top = sorted(by_ticker.items(), key=lambda x: x[1], reverse=True)[:5]
        for sym, val in top:
            remaining = max(0, max_pos - val)
            lines.append(f"  - {sym}: ${val:,.2f} (room: ${remaining:,.2f})")

    return "\n".join(lines)


def _build_positions_section(positions: list[dict[str, Any]]) -> str:
    if not positions:
        return "**Positions:** None"

    lines = [f"**Positions** ({len(positions)} open)"]
    for p in positions[:10]:  # Cap at 10 to save tokens
        sym = p.get("symbol", "???")
        qty = p.get("quantity", 0)
        avg = p.get("avg_cost", 0)
        cur = p.get("current_price")
        pnl = p.get("unrealized_pnl")

        line = f"- {sym}: {qty} shares @ ${avg:.2f}"
        if cur is not None:
            line += f" (now ${cur:.2f})"
        if pnl is not None:
            line += f" | P&L: ${pnl:+,.2f}"
        lines.append(line)

    return "\n".join(lines)


def _build_pnl_section(recent_pnl: float) -> str:
    if recent_pnl >= 0:
        tone = "Results are positive — you may be more decisive."
    else:
        tone = "Results are negative — lean analytical, question assumptions, size down."
    return f"**Recent P&L:** ${recent_pnl:+,.2f}\n_{tone}_"


def _extract_memory(memory_files: dict[str, str], keyword: str) -> str | None:
    """Find the first memory file whose path contains the keyword."""
    for path, content in memory_files.items():
        if keyword.lower() in path.lower() and content.strip():
            return content.strip()
    return None


# ---------------------------------------------------------------------------
# Convenience: load memory files from disk
# ---------------------------------------------------------------------------


def load_memory_files(directory: Path | None = None) -> dict[str, str]:
    """
    Read all .md files from Woden's memory directory.

    Returns:
        Dict of relative_path -> file content.
    """
    memory_dir = directory or MEMORY_DIR
    if not memory_dir.exists():
        return {}

    files: dict[str, str] = {}
    for md_file in sorted(memory_dir.glob("*.md")):
        try:
            files[md_file.name] = md_file.read_text()
        except OSError:
            continue

    return files
