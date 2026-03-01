"""
Woden v2 — Dynamic Context Builder

Assembles the context section injected into the system prompt on every call.
Keeps output concise so the system prompt stays lean.
"""

from __future__ import annotations

import json as _json
import os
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
    goal_progress: dict[str, Any] | None = None,
    broker_auth_status: str | None = None,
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

    # -- Goal progress (SECOND — always visible, drives urgency) --
    if goal_progress:
        goal_section = _build_goal_section(goal_progress)
        if goal_section:
            sections.append(goal_section)

    # -- Timestamp & market state --
    sections.append(_build_time_section(market_state))

    # -- Heartbeat schedule --
    schedule_section = _build_schedule_section()
    if schedule_section:
        sections.append(schedule_section)

    # -- Broker status --
    if broker_auth_status:
        sections.append(f"**{broker_auth_status}**")
    elif not broker_connected:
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

    # -- Staleness warnings (A4) --
    staleness = _build_staleness_warnings(memory_files)
    if staleness:
        sections.append(staleness)

    # -- Intel thread (cross-cycle intelligence) --
    intel_section = _build_intel_thread_section()
    if intel_section:
        sections.append(intel_section)

    # -- Conviction pipeline summary --
    pipeline_section = _build_pipeline_section()
    if pipeline_section:
        sections.append(pipeline_section)

    # -- Sentinel alerts (B2) --
    sentinel_section = _build_sentinel_section()
    if sentinel_section:
        sections.append(sentinel_section)

    # -- Confidence stats (B5) — morning_scan + weekend_research only --
    # (heartbeat_type check done inside builder)
    confidence_section = _build_confidence_section()
    if confidence_section:
        sections.append(confidence_section)

    # -- Lessons from losses (B8) — morning_scan + weekend_research only --
    lessons_section = _build_lessons_section()
    if lessons_section:
        sections.append(lessons_section)

    # -- Delta since last cycle (B6) --
    delta_section = _build_delta_section()
    if delta_section:
        sections.append(delta_section)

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
    now_user = datetime.now(user_tz)

    # "Sunday, Feb 9, 10:42 PM CST"
    time_str = now_user.strftime('%A, %b %-d, %-I:%M %p %Z')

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


def _build_schedule_section() -> str | None:
    """Build the heartbeat schedule section for context."""
    try:
        from backend.heartbeat.scheduler import get_heartbeat_scheduler
        from backend.heartbeat.custom_jobs import get_custom_job_store
    except ImportError:
        return None

    scheduler = get_heartbeat_scheduler()
    if scheduler is None or not scheduler.is_running:
        return None

    user_tz = ZoneInfo(config.get("user.timezone", "America/Chicago"))
    ct_tz = ZoneInfo("America/Chicago")
    now_user = datetime.now(user_tz)

    lines = ["**Heartbeat Schedule**"]

    # Fixed jobs — show next run time + frequency in user's local timezone
    # Skip token_keepalive and custom_ prefixed jobs (handled separately)
    SKIP_JOBS = {"token_keepalive"}
    # Human-readable frequency for each known job (shown after next run time)
    JOB_FREQ = {
        "position_check": "every 15min during market hours",
        "watchlist_scan": "3x/day at 10:00, 13:00, 15:00 ET",
        "morning_scan": "daily at 9:30 ET",
        "eod_review": "daily at 16:15 ET",
        "weekend_research_sat": "once, Sat 10:00 ET",
        "weekend_research_sun": "once, Sun 16:00 ET",
        "memory_tidy": "once, Sun 18:00 ET",
    }
    fixed_jobs = []
    for job in scheduler._scheduler.get_jobs():
        if job.id.startswith("custom_") or job.id in SKIP_JOBS:
            continue
        freq = JOB_FREQ.get(job.id, "")
        freq_str = f" ({freq})" if freq else ""
        if job.next_run_time:
            next_local = job.next_run_time.astimezone(user_tz)
            if next_local.date() == now_user.date():
                day_str = f"today {next_local.strftime('%-I:%M %p %Z')}"
            else:
                day_str = next_local.strftime("%a %-I:%M %p %Z")
            fixed_jobs.append(f"  - {job.name}{freq_str}: next {day_str}")
        else:
            fixed_jobs.append(f"  - {job.name}{freq_str}: not scheduled")

    if fixed_jobs:
        lines.extend(fixed_jobs)
    else:
        lines.append("  (no fixed jobs scheduled)")

    # Custom jobs — pending approval + active
    try:
        store = get_custom_job_store()
        custom_jobs = store.list_pending() + store.list_active()
        if custom_jobs:
            lines.append("Custom jobs:")
            for job in custom_jobs:
                label = job.label or job.schedule_type
                status = job.status
                if job.trigger == "once" and job.run_at:
                    try:
                        dt = datetime.fromisoformat(job.run_at)
                        if dt.tzinfo is None:
                            dt = dt.replace(tzinfo=et_tz)
                        dt_local = dt.astimezone(user_tz)
                        when = dt_local.strftime("%-I:%M %p %Z %a %b %-d")
                    except Exception:
                        when = job.run_at
                    lines.append(f"  - [{status}] {label}: once at {when}")
                elif job.trigger == "interval":
                    runs_note = (
                        f" x{job.max_runs - job.runs_completed} remaining"
                        if job.max_runs
                        else ""
                    )
                    lines.append(
                        f"  - [{status}] {label}: every {job.interval_minutes}min{runs_note}"
                    )
        else:
            lines.append("Custom jobs: none")
    except Exception:
        lines.append("Custom jobs: unavailable")

    return "\n".join(lines)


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

        inst_type = p.get("instrument_type", "EQ")
        unit = "contracts" if inst_type == "OPTN" else "shares"
        line = f"- {sym}: {qty} {unit} @ ${avg:.2f}"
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


def _build_goal_section(goal_progress: dict[str, Any]) -> str | None:
    """Build compact goal scoreboard for context injection."""
    if not goal_progress:
        return None

    lines = ["**Goal Progress**"]

    realized = goal_progress.get("realized_pnl", 0)
    trade_count = goal_progress.get("trade_count", 0)
    win_rate = goal_progress.get("win_rate", 0)

    target = goal_progress.get("target")
    if target:
        progress_pct = goal_progress.get("progress_pct", 0)
        remaining = goal_progress.get("remaining", target)
        # Progress bar (10 chars)
        filled = int(min(progress_pct, 100) / 10)
        bar = "█" * filled + "░" * (10 - filled)
        lines.append(f"[{bar}] ${realized:+,.0f} / ${target:,.0f} ({progress_pct:.0f}%)")

        challenge = goal_progress.get("challenge")
        if challenge:
            lines.append(f"Challenge: {challenge}")

        days_left = goal_progress.get("days_left")
        if days_left is not None:
            pace = goal_progress.get("daily_pace_needed", 0)
            if remaining > 0:
                status = "behind" if pace > (realized / max(1, trade_count)) else "on track"
                lines.append(f"{days_left}d left | Need ${pace:,.0f}/day | {status}")
            else:
                lines.append(f"{days_left}d left | TARGET HIT")
    else:
        lines.append(f"Realized: ${realized:+,.0f} | {trade_count} trades | {win_rate:.0f}% win rate")

    return "\n".join(lines)


def _build_intel_thread_section() -> str | None:
    """Load intel_thread.md and format for context injection."""
    intel_path = MEMORY_DIR / "intel_thread.md"
    if not intel_path.exists():
        return None
    try:
        content = intel_path.read_text(encoding="utf-8").strip()
        if not content:
            return None
        return f"**Intel Thread** (recent signals from prior cycles)\n{content}"
    except OSError:
        return None


def _build_pipeline_section() -> str | None:
    """Load conviction pipeline and build compact summary for context (B1: includes Mimir verdicts)."""
    pipeline_path = Path(__file__).parent.parent.parent / "data" / "conviction_pipeline.json"
    if not pipeline_path.exists():
        return None
    try:
        data = _json.loads(pipeline_path.read_text(encoding="utf-8"))
        items = data if isinstance(data, list) else data.get("items", [])
        if not items:
            return None

        # Stage distribution with detail
        stages: dict[str, list[dict]] = {}
        for item in items:
            stage = item.get("stage", "UNKNOWN")
            stages.setdefault(stage, []).append(item)

        lines = [f"**Conviction Pipeline** ({len(items)} ideas)"]
        stage_order = ["READY_TO_TRADE", "VERIFIED", "THESIS_FORMED", "RESEARCHED", "SCOUTED"]
        for stage in stage_order:
            stage_items = stages.get(stage, [])
            if stage_items:
                parts = []
                for it in stage_items[:5]:
                    t = it.get("ticker", "?")
                    conv = it.get("conviction", 0)
                    verdict = it.get("mimir_verdict")
                    detail = f"{t} ({conv:.2f}"
                    if verdict:
                        detail += f", Mimir: {verdict}"
                    detail += ")"
                    parts.append(detail)
                lines.append(f"  {stage}: {' | '.join(parts)}")

        # Highlight closest to action
        ready = [i for i in items if i.get("stage") == "READY_TO_TRADE"]
        if ready:
            top = ready[0]
            lines.append(f"  → READY: {top.get('ticker')} — {top.get('thesis', '')[:60]}")

        return "\n".join(lines)
    except Exception:
        return None


def _build_memory_manifest(memory_dir: Path) -> str | None:
    """Build the Memory Bank section for context.

    Prefers Woden's own _registry.md (rich descriptions + fetch guidance).
    Falls back to auto-scan if registry doesn't exist (bootstrapping).
    """
    if not memory_dir.exists():
        return None

    # Prefer Woden's own registry — richer than auto-scan
    registry_path = memory_dir / "_registry.md"
    if registry_path.exists():
        try:
            content = registry_path.read_text(encoding="utf-8").strip()
            if content:
                return f"**Memory Bank** — use read_memory('filename') to fetch\n\n{content}"
        except OSError:
            pass

    # Fallback: auto-scan (bootstrapping, before registry is created)
    entries: list[str] = []
    total_size = 0
    now_ts = datetime.now(timezone.utc).timestamp()
    for md_file in sorted(memory_dir.rglob("*.md")):
        rel = md_file.relative_to(memory_dir).as_posix()
        stat = md_file.stat()
        size = stat.st_size
        total_size += size

        # A6: file age
        age_str = _format_age(now_ts - stat.st_mtime)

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
            entries.append(f"  {rel} ({size_str}, {age_str}) — \"{heading}\"")
        else:
            entries.append(f"  {rel} ({size_str}, {age_str})")

    if not entries:
        return None

    total_str = _format_size(total_size)
    header = f"**Memory Bank** ({len(entries)} files, {total_str}) — use read_memory('filename') to fetch"
    return header + "\n" + "\n".join(entries)


def _format_size(size_bytes: int) -> str:
    """Format byte count as human-readable string."""
    if size_bytes < 1024:
        return f"{size_bytes}B"
    return f"{size_bytes / 1024:.1f}KB"


def _format_age(seconds: float) -> str:
    """Format age in seconds as human-readable string."""
    if seconds < 3600:
        return f"{int(seconds / 60)}m old"
    if seconds < 86400:
        return f"{seconds / 3600:.1f}h old"
    return f"{seconds / 86400:.1f}d old"


def _truncate_position_card(content: str, limit: int) -> str:
    """B3: Truncate position card preserving Triggers/Levels section."""
    import re
    # Find Triggers or Levels section
    match = re.search(r'(##\s*(?:Triggers|Levels).*)', content, re.DOTALL | re.IGNORECASE)
    if match:
        triggers = match.group(1).strip()
        header_budget = limit - len(triggers) - 20  # 20 for separator
        if header_budget > 300:
            return content[:header_budget] + "\n...\n" + triggers
    return content[:limit] + "\n..."


def _build_staleness_warnings(memory_files: dict[str, str] | None) -> str | None:
    """A4: Check mtime of key files and warn if stale."""
    now_ts = datetime.now(timezone.utc).timestamp()
    warnings: list[str] = []

    thresholds = {
        "watchlist.md": 86400,            # 24h
        "strategy.md": 604800,            # 7d
        "raven_intel_summary.md": 86400,  # 24h on trading days
        "next_actions.md": 172800,        # 48h
    }

    for fname, max_age in thresholds.items():
        fpath = MEMORY_DIR / fname
        if not fpath.exists():
            if fname in ("watchlist.md", "strategy.md"):
                warnings.append(f"{fname} (MISSING)")
            continue
        age = now_ts - fpath.stat().st_mtime
        if age > max_age:
            warnings.append(f"{fname} ({_format_age(age)})")

    if not warnings:
        return None
    return f"⚠️ **STALE:** {' | '.join(warnings)}"


def _build_sentinel_section() -> str | None:
    """B2: Load armed sentinel alerts for context."""
    alerts_path = Path(__file__).parent.parent.parent / "data" / "sentinel_alerts.json"
    if not alerts_path.exists():
        return None
    try:
        data = _json.loads(alerts_path.read_text(encoding="utf-8"))
        alerts = data if isinstance(data, list) else data.get("alerts", [])
        armed = [a for a in alerts if a.get("status", "armed") == "armed"]
        if not armed:
            return None
        lines = ["**Sentinel Alerts**"]
        for a in armed[:8]:
            ticker = a.get("ticker", "?")
            condition = a.get("condition", "?")
            threshold = a.get("threshold", "?")
            label = a.get("label", "")
            lines.append(f"  ARMED: {ticker} {condition} {threshold}" + (f" ({label})" if label else ""))
        return "\n".join(lines)
    except Exception:
        return None


def _build_confidence_section() -> str | None:
    """B5: Strategy confidence from confidence.yaml — morning_scan + weekend_research."""
    conf_path = MEMORY_DIR / "persona" / "confidence.yaml"
    if not conf_path.exists():
        return None
    try:
        import yaml
        data = yaml.safe_load(conf_path.read_text(encoding="utf-8"))
        strategies = data.get("strategies", {})
        if not strategies:
            return None
        # Sort by trade count descending
        ranked = sorted(
            strategies.items(),
            key=lambda x: x[1].get("wins", 0) + x[1].get("losses", 0),
            reverse=True,
        )[:3]
        parts = []
        for name, stats in ranked:
            w = stats.get("wins", 0)
            l = stats.get("losses", 0)
            total = w + l
            if total == 0:
                continue
            pct = w / total * 100
            parts.append(f"{name} {w}W/{l}L ({pct:.0f}%)")
        if not parts:
            return None
        return f"**Strategy Confidence:** {' | '.join(parts)}"
    except Exception:
        return None


def _build_lessons_section() -> str | None:
    """B8: Extract last 5 rules from mistakes.md."""
    mistakes_path = MEMORY_DIR / "mistakes.md"
    if not mistakes_path.exists():
        return None
    try:
        content = mistakes_path.read_text(encoding="utf-8")
        # Extract lines that look like rules/lessons (bullet points)
        import re
        rules = re.findall(r'^[-*]\s+(.+)$', content, re.MULTILINE)
        if not rules:
            return None
        recent = rules[-5:]
        text = "\n".join(f"- {r}" for r in recent)
        if len(text) > 300:
            text = text[:300] + "..."
        return f"**Lessons (from mistakes.md)**\n{text}"
    except Exception:
        return None


def _build_delta_section() -> str | None:
    """B6: Delta since last cycle from last_snapshot.json."""
    snapshot_path = Path(__file__).parent.parent.parent / "data" / "last_snapshot.json"
    if not snapshot_path.exists():
        return None
    try:
        data = _json.loads(snapshot_path.read_text(encoding="utf-8"))
        deltas = data.get("deltas", {})
        if not deltas:
            return None
        parts = []
        for ticker, info in list(deltas.items())[:6]:
            pct = info.get("price_change_pct", 0)
            parts.append(f"{ticker} {pct:+.1f}%")
        vix_delta = data.get("vix_delta")
        if vix_delta is not None:
            parts.append(f"VIX {vix_delta:+.1f}pt")
        if not parts:
            return None
        return f"**Since Last Cycle:** {' | '.join(parts)}"
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Convenience: load memory files from disk
# ---------------------------------------------------------------------------


def load_memory_files(directory: Path | None = None) -> dict[str, str]:
    """Load the always-in-context memory files (playbook + session state + recent journal).

    watchlist.md, next_actions.md, and last_cycle.md are registry-only —
    Woden fetches them via read_memory() when relevant, not pre-loaded.
    All other memory access is via tools (search_memory, read_memory, etc.).
    """
    memory_dir = directory or MEMORY_DIR
    if not memory_dir.exists():
        return {}

    files: dict[str, str] = {}
    for name in ("playbook.md", "session_state.md", "journal_recent.md"):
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
    Each card is capped at 800 chars so Triggers section is visible.
    """
    positions_dir = (memory_dir or MEMORY_DIR) / "positions"
    if not positions_dir.exists():
        return None

    cards: list[str] = []
    for card_file in sorted(positions_dir.glob("*.md")):
        try:
            content = card_file.read_text(encoding="utf-8").strip()
            if content:
                if len(content) > 1200:
                    # B3: preserve Triggers/Levels section
                    content = _truncate_position_card(content, 1200)
                cards.append(content)
        except OSError:
            continue

    if not cards:
        return None

    return "**Open Trade Theses**\n\n" + "\n\n---\n\n".join(cards)
