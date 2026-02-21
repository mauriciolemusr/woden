"""
Woden v2 — Dynamic Context Builder

Assembles the context section injected into the system prompt on every call.
Keeps output concise so the system prompt stays lean.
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

    # -- Session state (FIRST — pending task anchor, must not be missed) --
    if memory_files:
        session_state = memory_files.get("session_state.md", "").strip()
        if session_state:
            sections.append(f"**⚡ PENDING TASK**\n{session_state}")

    # -- Timestamp & market state --
    sections.append(_build_time_section(market_state))

    # -- Broker status --
    if not broker_connected:
        sections.append(
            "**Broker:** NOT CONNECTED — E*Trade authentication required. "
            "Broker tools are unavailable until authenticated. FMP research tools are active. "
            "If the user sends a short alphanumeric code (e.g. \"ISYME\"), it is likely "
            "an E*Trade verification code — call `reauthenticate_etrade(verifier_code=...)` to complete auth."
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

    # -- Memory: manifest + playbook + watchlist --
    manifest = _build_memory_manifest(MEMORY_DIR)
    if manifest:
        sections.append(manifest)

    if memory_files:
        playbook = memory_files.get("playbook.md", "").strip()
        if playbook:
            if len(playbook) > 800:
                playbook = playbook[:800] + "\n..."
            sections.append(f"**Playbook**\n{playbook}")

        watchlist = memory_files.get("watchlist.md", "").strip()
        if watchlist:
            if len(watchlist) > 300:
                watchlist = watchlist[:300] + "\n..."
            sections.append(f"**Watchlist**\n{watchlist}")

        next_actions = memory_files.get("next_actions.md", "").strip()
        if next_actions and len(next_actions) > 30:  # skip if just the header
            if len(next_actions) > 500:
                next_actions = next_actions[:500] + "\n..."
            sections.append(f"**Next Actions**\n{next_actions}")

        last_cycle = memory_files.get("last_cycle.md", "").strip()
        if last_cycle and len(last_cycle) > 30:
            if len(last_cycle) > 500:
                last_cycle = last_cycle[:500] + "\n..."
            sections.append(f"**Previous Cycle**\n{last_cycle}")

        journal_recent = memory_files.get("journal_recent.md", "").strip()
        if journal_recent and len(journal_recent) > 30:
            if len(journal_recent) > 600:
                journal_recent = journal_recent[:600] + "\n..."
            sections.append(f"**Recent Journal**\n{journal_recent}")

    # -- Open position thesis cards (always fresh from disk) --
    position_cards = _load_position_cards()
    if position_cards:
        sections.append(position_cards)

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
        days = p.get("days_held")
        if days is not None:
            line += f" | held {days}d"
        lines.append(line)

    return "\n".join(lines)


def _build_pnl_section(recent_pnl: float) -> str:
    if recent_pnl >= 0:
        tone = "Results are positive — you may be more decisive."
    else:
        tone = "Results are negative — lean analytical, question assumptions, size down."
    return f"**Recent P&L:** ${recent_pnl:+,.2f}\n_{tone}_"


def _build_memory_manifest(memory_dir: Path) -> str | None:
    """Build a lightweight manifest of all memory files (name + first heading + size).

    This is always included in context so Woden knows what's on disk
    without reading every file.
    """
    if not memory_dir.exists():
        return None

    entries: list[str] = []
    total_size = 0
    for md_file in sorted(memory_dir.rglob("*.md")):
        rel = md_file.relative_to(memory_dir).as_posix()
        size = md_file.stat().st_size
        total_size += size

        # Extract first heading as description
        heading = ""
        try:
            for line in md_file.read_text(encoding="utf-8").splitlines():
                stripped = line.strip()
                if stripped.startswith("#"):
                    heading = stripped.lstrip("#").strip()
                    break
        except OSError:
            pass

        size_str = _format_size(size)
        if heading:
            entries.append(f"  {rel} ({size_str}) — \"{heading}\"")
        else:
            entries.append(f"  {rel} ({size_str})")

    if not entries:
        return None

    total_str = _format_size(total_size)
    header = f"**Memory Bank** ({len(entries)} files, {total_str})"
    return header + "\n" + "\n".join(entries)


def _format_size(size_bytes: int) -> str:
    """Format byte count as human-readable string."""
    if size_bytes < 1024:
        return f"{size_bytes}B"
    return f"{size_bytes / 1024:.1f}KB"


# ---------------------------------------------------------------------------
# Convenience: load memory files from disk
# ---------------------------------------------------------------------------


def load_memory_files(directory: Path | None = None) -> dict[str, str]:
    """Load the always-in-context memory files (playbook + watchlist + session state + recent journal).

    All other memory access is via tools (search_memory, read_memory, etc.).
    """
    memory_dir = directory or MEMORY_DIR
    if not memory_dir.exists():
        return {}

    files: dict[str, str] = {}
    for name in ("playbook.md", "watchlist.md", "session_state.md",
                 "journal_recent.md", "next_actions.md", "last_cycle.md"):
        path = memory_dir / name
        if path.exists():
            try:
                files[name] = path.read_text(encoding="utf-8")
            except OSError:
                continue

    return files


def _load_position_cards(memory_dir: Path | None = None) -> str | None:
    """Read all open position thesis cards from positions/*.md.

    Returns a formatted section string or None if no cards exist.
    Each card is capped at 300 chars to stay lean.
    """
    positions_dir = (memory_dir or MEMORY_DIR) / "positions"
    if not positions_dir.exists():
        return None

    cards: list[str] = []
    for card_file in sorted(positions_dir.glob("*.md")):
        try:
            content = card_file.read_text(encoding="utf-8").strip()
            if content:
                if len(content) > 300:
                    content = content[:300] + "\n..."
                cards.append(content)
        except OSError:
            continue

    if not cards:
        return None

    return "**Open Trade Theses**\n\n" + "\n\n---\n\n".join(cards)
