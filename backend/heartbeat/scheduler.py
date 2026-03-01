"""
Woden v2 — Heartbeat Scheduler

APScheduler-based background process that runs alongside FastAPI.
Manages all scheduled wake-ups with market calendar awareness.

Weekday (market hours):
  - position_check: every HEARTBEAT_POSITION_CHECK_INTERVAL seconds (default 900 / 15min)
  - watchlist_scan: fixed times HEARTBEAT_WATCHLIST_SCAN_TIMES (default "09,12,14" CT)
  - morning_scan: at HEARTBEAT_MORNING_SCAN time (default "08:30" CT)
  - eod_review: at HEARTBEAT_EOD_REVIEW time (default "15:15" CT)

Weekend:
  - weekend_research: Sat 09:00 ET + Sun 15:00 CT (2 sessions total)
    Agent explores new opportunities, reviews past week, updates strategy.
    No trade proposals on weekends.

Features:
  - APScheduler with AsyncIOScheduler
  - Market calendar awareness (skips weekends/holidays for market jobs)
  - E*Trade auth token check before each cycle
  - Configurable via environment variables
  - Publishes results to the living feed via feed_publisher
  - Tracks health metrics for /api/health
"""

import logging
import os
from datetime import datetime, time
from typing import Any
from zoneinfo import ZoneInfo

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.date import DateTrigger
from apscheduler.triggers.interval import IntervalTrigger
from apscheduler.jobstores.base import JobLookupError
from apscheduler.events import EVENT_JOB_ERROR, EVENT_JOB_EXECUTED, SchedulerEvent

from backend.heartbeat.daily_tracker import DailyTracker
from backend.heartbeat.feed_publisher import (
    HEARTBEAT_SOURCES,
    publish_heartbeat_message,
)
from backend.heartbeat.memory_loader import seed_memory_files
from backend.heartbeat.runner import HeartbeatRunner
from backend.market.calendar import get_market_calendar

logger = logging.getLogger("woden.heartbeat")

CT = ZoneInfo("America/Chicago")


# ---------------------------------------------------------------------------
# Configuration from environment
# ---------------------------------------------------------------------------

def _get_interval(env_var: str, default: int) -> int:
    return int(os.getenv(env_var, str(default)))


def _get_time(env_var: str, default: str) -> time:
    raw = os.getenv(env_var, default)
    parts = raw.split(":")
    return time(int(parts[0]), int(parts[1]))


class HeartbeatScheduler:
    """
    Manages all heartbeat schedules using APScheduler.

    Runs as a background process alongside the FastAPI app.
    Each job wrapper checks market calendar and auth before executing.
    """

    # VIX-based adaptive scheduling tiers (Phase 3d — safety-net intervals)
    VIX_TIERS = {
        "calm":     {"max_vix": 18,  "interval_min": 120, "thinking": 0},
        "normal":   {"max_vix": 25,  "interval_min": 90,  "thinking": 0},
        "elevated": {"max_vix": 30,  "interval_min": 60,  "thinking": 3000},
        "crisis":   {"max_vix": 999, "interval_min": 30,  "thinking": 6000},
    }

    def __init__(self) -> None:
        self._scheduler = AsyncIOScheduler(timezone=CT)
        self._calendar = get_market_calendar()
        self._tracker = DailyTracker()
        self._runner = HeartbeatRunner(daily_tracker=self._tracker)
        self._started = False

        # Configurable intervals and times from env vars
        self._position_check_interval = _get_interval(
            "HEARTBEAT_POSITION_CHECK_INTERVAL", 900  # 15 minutes (was 60s)
        )
        self._morning_scan_time = _get_time("HEARTBEAT_MORNING_SCAN", "09:30")
        self._eod_review_time = _get_time("HEARTBEAT_EOD_REVIEW", "16:15")
        # Watchlist scan times (fixed schedule, not interval-based)
        self._watchlist_scan_times = os.getenv(
            "HEARTBEAT_WATCHLIST_SCAN_TIMES", "10,13,15"
        )

        # Health tracking
        self._last_heartbeat_run: datetime | None = None

        # Adaptive scheduling state
        self._current_vix_tier: str = "normal"

        # APScheduler event listeners
        self._scheduler.add_listener(self._on_job_executed, EVENT_JOB_EXECUTED)
        self._scheduler.add_listener(self._on_job_error, EVENT_JOB_ERROR)

    # ------------------------------------------------------------------
    # Auth guard
    # ------------------------------------------------------------------

    async def _check_auth(self) -> bool:
        """
        Check if E*Trade auth token is valid before a heartbeat cycle.

        Returns True if auth is valid or broker is not configured
        (heartbeat can still run for analysis-only mode).
        """
        try:
            from backend.main import app_state

            if app_state.broker_client is None:
                return True

            if app_state.token_store is not None:
                token_info = await app_state.token_store.get_token_info()
                if token_info and token_info.get("is_expired"):
                    logger.warning(
                        "E*Trade auth token expired — skipping heartbeat. "
                        "Re-authenticate via /api/auth/start"
                    )
                    # Don't call get_request_token() here — it overwrites
                    # _request_token on the shared singleton, breaking any
                    # in-progress user auth flow. The formatter handles
                    # authorize_url=None by telling the user to reply "reauth".
                    await self._notify_broker_disconnected(
                        "Token expired", authorize_url=None
                    )
                    return False

            return True
        except Exception as e:
            logger.debug(f"Auth check error (non-critical): {e}")
            return True

    # ------------------------------------------------------------------
    # Telegram broker-down notification
    # ------------------------------------------------------------------

    async def _notify_broker_disconnected(
        self, reason: str, authorize_url: str | None = None
    ) -> None:
        """Send a Telegram alert that the broker is unreachable."""
        try:
            from backend.main import app_state

            if app_state.alert_service is not None:
                await app_state.alert_service.alert_broker_disconnected(
                    reason=reason,
                    authorize_url=authorize_url,
                )
        except Exception as e:
            logger.debug(f"Could not send broker-down Telegram alert: {e}")

    # ------------------------------------------------------------------
    # Job wrappers (market-aware + auth-guarded)
    # ------------------------------------------------------------------

    async def _run_position_check(self) -> None:
        """Position check — only during regular market hours on trading days."""
        now = datetime.now(CT)
        if not self._calendar.is_trading_day(now.date()):
            return
        if not self._calendar.is_market_open(now):
            return
        if not await self._check_auth():
            return

        # Phase 3e: Defer if agent is handling interactive chat
        try:
            from backend.main import app_state
            if hasattr(app_state, 'agent_busy') and app_state.agent_busy:
                logger.info("Position check deferred — agent handling chat")
                return
        except Exception:
            pass

        self._last_heartbeat_run = now
        result = await self._runner.run_cycle("position_check")
        if result and result.response:
            source = HEARTBEAT_SOURCES.get("position_check", "heartbeat_position_check")
            await publish_heartbeat_message(
                content=result.response,
                source=source,
                metadata={"tools_called": list(dict.fromkeys(result.tools_called)), "usage": result.usage},
            )

    async def _run_watchlist_scan(self) -> None:
        """Watchlist scan — only during trading days (any session)."""
        now = datetime.now(CT)
        if not self._calendar.is_trading_day(now.date()):
            return
        if not await self._check_auth():
            return

        self._last_heartbeat_run = now
        result = await self._runner.run_cycle("watchlist_scan")
        if result and result.response:
            source = HEARTBEAT_SOURCES.get("watchlist_scan", "heartbeat_watchlist_scan")
            await publish_heartbeat_message(
                content=result.response,
                source=source,
                metadata={"tools_called": list(dict.fromkeys(result.tools_called)), "usage": result.usage},
            )

    async def _run_morning_scan(self) -> None:
        """Morning scan — only on trading days. Must produce at least one suggestion."""
        now = datetime.now(CT)
        if not self._calendar.is_trading_day(now.date()):
            logger.info("Skipping morning scan — not a trading day")
            return
        if not await self._check_auth():
            return

        self._last_heartbeat_run = now
        result = await self._runner.run_cycle("morning_scan")
        if result and result.response:
            source = HEARTBEAT_SOURCES.get("morning_scan", "heartbeat_morning_scan")
            await publish_heartbeat_message(
                content=result.response,
                source=source,
                metadata={"tools_called": list(dict.fromkeys(result.tools_called)), "usage": result.usage},
            )
            # Forward to Telegram
            try:
                from backend.main import app_state
                if app_state.alert_service and result.response:
                    await app_state.alert_service.alert_heartbeat_summary(
                        schedule_type="morning_scan",
                        content=result.response,
                    )
            except Exception as e:
                logger.debug(f"Telegram forward failed (non-critical): {e}")

    async def _run_eod_review(self) -> None:
        """EOD review — only on trading days."""
        now = datetime.now(CT)
        if not self._calendar.is_trading_day(now.date()):
            logger.info("Skipping EOD review — not a trading day")
            return
        if not await self._check_auth():
            return

        self._last_heartbeat_run = now
        result = await self._runner.run_cycle("eod_review")
        if result and result.response:
            source = HEARTBEAT_SOURCES.get("eod_review", "heartbeat_eod_review")
            await publish_heartbeat_message(
                content=result.response,
                source=source,
                metadata={"tools_called": list(dict.fromkeys(result.tools_called)), "usage": result.usage},
            )
            # Forward to Telegram
            try:
                from backend.main import app_state
                if app_state.alert_service and result.response:
                    await app_state.alert_service.alert_heartbeat_summary(
                        schedule_type="eod_review",
                        content=result.response,
                    )
            except Exception as e:
                logger.debug(f"Telegram forward failed (non-critical): {e}")

    async def _run_memory_tidy(self) -> None:
        """Memory tidy — runs Sunday evening after weekend research."""
        now = datetime.now(CT)
        if now.weekday() != 6:  # Sunday only
            return

        self._last_heartbeat_run = now
        result = await self._runner.run_cycle("memory_tidy")
        if result and result.response:
            source = HEARTBEAT_SOURCES.get("research", "heartbeat_research")
            await publish_heartbeat_message(
                content=result.response,
                source=source,
                metadata={
                    "memory_tidy": True,
                    "tools_called": list(dict.fromkeys(result.tools_called)),
                    "usage": result.usage,
                },
            )

    async def _run_weekend_research(self) -> None:
        """Weekend research — only on weekends (Sat/Sun). No trade proposals."""
        now = datetime.now(CT)
        if now.weekday() < 5:  # Monday=0 through Friday=4
            return
        if not await self._check_auth():
            return

        self._last_heartbeat_run = now
        result = await self._runner.run_cycle("weekend_research")
        if result and result.response:
            source = HEARTBEAT_SOURCES.get("research", "heartbeat_research")
            await publish_heartbeat_message(
                content=result.response,
                source=source,
                metadata={
                    "weekend": True,
                    "tools_called": list(dict.fromkeys(result.tools_called)),
                    "usage": result.usage,
                },
            )
            # Forward to Telegram
            try:
                from backend.main import app_state
                if app_state.alert_service and result.response:
                    await app_state.alert_service.alert_heartbeat_summary(
                        schedule_type="weekend_research",
                        content=result.response,
                    )
            except Exception as e:
                logger.debug(f"Telegram forward failed (non-critical): {e}")

    # ------------------------------------------------------------------
    # Sentinel
    # ------------------------------------------------------------------

    async def _run_sentinel(self) -> None:
        """Sentinel alert check — every 2 min during market hours."""
        now = datetime.now(CT)
        if not self._calendar.is_trading_day(now.date()):
            return
        if not self._calendar.is_market_open(now):
            return

        try:
            from backend.heartbeat.sentinel import sentinel_job
            await sentinel_job()
        except Exception as e:
            logger.debug(f"Sentinel check error: {e}")

        # Adaptive scheduling: check VIX from runner and adapt
        self._adapt_schedule()

    # ------------------------------------------------------------------
    # Adaptive scheduling (VIX-based)
    # ------------------------------------------------------------------

    def _adapt_schedule(self) -> None:
        """
        Adjust position_check frequency based on current VIX level.
        VIX tiers: calm (<18, 30min), normal (18-22, 15min),
        elevated (22-28, 10min), crisis (>28, 5min).
        """
        vix = self._runner.current_vix
        if vix is None:
            return

        # Determine tier
        new_tier = "crisis"
        for tier_name, tier_config in self.VIX_TIERS.items():
            if vix < tier_config["max_vix"]:
                new_tier = tier_name
                break

        if new_tier == self._current_vix_tier:
            return  # No change needed

        old_tier = self._current_vix_tier
        self._current_vix_tier = new_tier
        new_interval = self.VIX_TIERS[new_tier]["interval_min"]

        logger.info(
            f"Adaptive schedule: VIX {vix:.1f} → tier '{new_tier}' "
            f"(was '{old_tier}'), position_check every {new_interval}min"
        )

        # Reschedule position_check with new interval
        try:
            if new_interval > 59:
                # IntervalTrigger for intervals > 59 min (CronTrigger minute field max is 59)
                self._scheduler.reschedule_job(
                    "position_check",
                    trigger=IntervalTrigger(minutes=new_interval),
                )
            else:
                self._scheduler.reschedule_job(
                    "position_check",
                    trigger=CronTrigger(
                        day_of_week="mon-fri",
                        hour="8-14",
                        minute=f"*/{max(1, new_interval)}",
                        timezone=CT,
                    ),
                )
        except Exception as e:
            logger.warning(f"Failed to reschedule position_check: {e}")

        # Update thinking budget for position checks
        from backend.heartbeat.runner import THINKING_BUDGET
        new_thinking = self.VIX_TIERS[new_tier]["thinking"]
        THINKING_BUDGET["position_check"] = new_thinking
        if new_thinking > 0:
            logger.info(f"Position check thinking budget: {new_thinking} tokens")

        # Telegram notification on tier transition
        try:
            import asyncio as _asyncio
            from backend.ai.tools.messaging import execute_send_telegram
            emoji = {"calm": "🟢", "normal": "🔵", "elevated": "🟠", "crisis": "🔴"}.get(new_tier, "❓")
            _asyncio.get_event_loop().create_task(execute_send_telegram({
                "message": (
                    f"{emoji} VIX tier: {old_tier} → {new_tier} (VIX {vix:.1f})\n"
                    f"Position checks: every {new_interval}min"
                )
            }))
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Token keep-alive
    # ------------------------------------------------------------------

    async def _run_token_keepalive(self) -> None:
        """Proactively renew E*Trade token to prevent 2-hour inactivity expiry."""
        try:
            from backend.main import app_state

            if not app_state.broker_client or not app_state.broker_client.oauth_manager:
                return  # No broker configured

            token_info = await app_state.token_store.get_token_info()
            if not token_info or not token_info.get("exists"):
                return  # No tokens stored

            stored_tokens = await app_state.token_store.load_tokens()
            if not stored_tokens:
                return

            app_state.broker_client.oauth_manager.set_tokens(stored_tokens)
            renewed = await app_state.broker_client.oauth_manager.renew_access_token()
            await app_state.token_store.save_tokens(renewed)

            # Broadcast success
            if app_state.websocket_manager:
                await app_state.websocket_manager.broadcast_event("auth_status", {
                    "status": "connected",
                    "expires_at": renewed.expires_at.isoformat() if renewed.expires_at else None,
                })
            logger.info(f"Token keep-alive: renewed, expires {renewed.expires_at}")

        except Exception as e:
            logger.warning(f"Token keep-alive failed (likely midnight expiry): {e}")
            # Token is dead — broadcast expiry so frontend shows auth banner
            # Don't call get_request_token() here — it overwrites the shared
            # singleton's _request_token, breaking any in-progress user auth.
            try:
                from backend.main import app_state
                if app_state.websocket_manager:
                    await app_state.websocket_manager.broadcast_event("auth_status", {
                        "status": "expired",
                        "needs_reauth": True,
                        "authorize_url": None,
                    })
            except Exception:
                pass

            await self._notify_broker_disconnected(
                f"Token renewal failed: {e}",
                authorize_url=None,
            )

    # ------------------------------------------------------------------
    # Schedule setup
    # ------------------------------------------------------------------

    def _setup_jobs(self) -> None:
        """Register all heartbeat jobs with APScheduler."""
        # --- Weekday jobs ---

        # Position check: Mon-Fri 9:00-15:59 ET (guards still catch holidays/pre-open)
        self._scheduler.add_job(
            self._run_position_check,
            CronTrigger(
                day_of_week="mon-fri",
                hour="8-14",
                minute=f"*/{max(1, self._position_check_interval // 60)}",
                timezone=CT,
            ),
            id="position_check",
            name="Position check (market hours)",
            replace_existing=True,
            max_instances=1,
        )

        # Watchlist scan: Mon-Fri at fixed times (default 10:00, 13:00, 15:00 ET)
        self._scheduler.add_job(
            self._run_watchlist_scan,
            CronTrigger(
                day_of_week="mon-fri",
                hour=self._watchlist_scan_times,
                minute="0",
                timezone=CT,
            ),
            id="watchlist_scan",
            name="Watchlist scan",
            replace_existing=True,
            max_instances=1,
        )

        # Morning scan: cron at specific time, Mon-Fri
        self._scheduler.add_job(
            self._run_morning_scan,
            CronTrigger(
                hour=self._morning_scan_time.hour,
                minute=self._morning_scan_time.minute,
                day_of_week="mon-fri",
                timezone=CT,
            ),
            id="morning_scan",
            name="Morning market scan",
            replace_existing=True,
            max_instances=1,
        )

        # EOD review: cron at specific time, Mon-Fri
        self._scheduler.add_job(
            self._run_eod_review,
            CronTrigger(
                hour=self._eod_review_time.hour,
                minute=self._eod_review_time.minute,
                day_of_week="mon-fri",
                timezone=CT,
            ),
            id="eod_review",
            name="End of day review",
            replace_existing=True,
            max_instances=1,
        )

        # --- Token keep-alive: every 90 min, all days ---
        self._scheduler.add_job(
            self._run_token_keepalive,
            "interval",
            minutes=90,
            id="token_keepalive",
            name="Token keep-alive",
            replace_existing=True,
            max_instances=1,
        )

        # --- Weekend jobs ---

        # Saturday morning research
        self._scheduler.add_job(
            self._run_weekend_research,
            CronTrigger(
                day_of_week="sat",
                hour="10",
                minute="0",
                timezone=CT,
            ),
            id="weekend_research_sat",
            name="Weekend research (Saturday)",
            replace_existing=True,
            max_instances=1,
        )

        # Sunday evening research (prep for the week)
        self._scheduler.add_job(
            self._run_weekend_research,
            CronTrigger(
                day_of_week="sun",
                hour="16",
                minute="0",
                timezone=CT,
            ),
            id="weekend_research_sun",
            name="Weekend research (Sunday)",
            replace_existing=True,
            max_instances=1,
        )

        # Memory tidy: Sunday 17:00 CT (after weekend research)
        self._scheduler.add_job(
            self._run_memory_tidy,
            CronTrigger(
                day_of_week="sun",
                hour="18",
                minute="0",
                timezone=CT,
            ),
            id="memory_tidy",
            name="Weekly memory tidy",
            replace_existing=True,
            max_instances=1,
        )

        # --- Sentinel: every 2 min Mon-Fri 8:30-15:00 CT ---
        self._scheduler.add_job(
            self._run_sentinel,
            CronTrigger(
                day_of_week="mon-fri",
                hour="8-14",
                minute="*/2",
                timezone=CT,
            ),
            id="sentinel",
            name="Sentinel alert check",
            replace_existing=True,
            max_instances=1,
        )

    # ------------------------------------------------------------------
    # Raven job wrappers
    # ------------------------------------------------------------------

    def _make_raven_runner(self, name: str) -> Any:
        """Create a job wrapper for a single Raven."""
        async def _run() -> None:
            now = datetime.now(CT)
            if not self._calendar.is_trading_day(now.date()):
                return
            if not self._calendar.is_market_open(now):
                return
            try:
                from backend.ravens.dispatcher import dispatch_raven
                await dispatch_raven(name)
            except Exception as e:
                logger.debug(f"Raven {name} job error: {e}")
        _run.__name__ = f"_run_raven_{name}"
        return _run

    async def _run_raven_aggregator(self) -> None:
        """Aggregator — runs every 30min during market hours."""
        now = datetime.now(CT)
        if not self._calendar.is_trading_day(now.date()):
            return
        if not self._calendar.is_market_open(now):
            return
        try:
            from backend.ravens.aggregator import run_aggregation
            await run_aggregation()
        except Exception as e:
            logger.debug(f"Raven aggregator job error: {e}")

    async def _run_raven_morning_digest(self) -> None:
        """Morning digest — 09:45 CT Mon-Fri."""
        now = datetime.now(CT)
        if not self._calendar.is_trading_day(now.date()):
            return
        try:
            await self._push_raven_digest("morning")
        except Exception as e:
            logger.debug(f"Raven morning digest error: {e}")

    async def _run_raven_eod_digest(self) -> None:
        """EOD digest — 16:05 CT Mon-Fri."""
        now = datetime.now(CT)
        if not self._calendar.is_trading_day(now.date()):
            return
        try:
            await self._push_raven_digest("eod")
        except Exception as e:
            logger.debug(f"Raven EOD digest error: {e}")

    async def _push_raven_digest(self, period: str) -> None:
        """Format and push a structured Raven intel digest to Telegram (Phase 9a)."""
        try:
            from backend.ravens.aggregator import load_aggregated
            from backend.ai.tools.messaging import execute_send_telegram

            data = load_aggregated(max_age_hours=8)
            if not data:
                return

            convergences = data.get("convergences", [])
            all_flags = data.get("all_flags", {})
            total_reports = data.get("total_reports", 0)

            label = "🌅 Morning" if period == "morning" else "🌆 EOD"
            sections = [f"🦅 {label} Raven Digest ({total_reports} ravens)"]

            # Section 1: Convergences (3+ ravens)
            if convergences:
                sections.append("\n📍 CONVERGENCES")
                for c in convergences[:5]:
                    ravens_str = ", ".join(c["ravens"][:4])
                    sections.append(f"  {c['ticker']}: {c['raven_count']}🦅 ({c['avg_conviction']:.2f}) — {ravens_str}")
            else:
                sections.append("\n📍 CONVERGENCES: none")

            # Section 2: High conviction (0.70+ single-raven flags)
            high_conv = []
            for ticker, info in all_flags.items():
                if info["count"] < 3 and info["avg_conviction"] >= 0.70:
                    high_conv.append((ticker, info))
            high_conv.sort(key=lambda x: -x[1]["avg_conviction"])

            if high_conv:
                sections.append("\n🔥 HIGH CONVICTION")
                for ticker, info in high_conv[:5]:
                    ravens_str = ", ".join(r["raven"] for r in info["ravens"][:3])
                    sections.append(f"  {ticker}: {info['avg_conviction']:.2f} — {ravens_str}")

            # Section 3: Loki flags (short/avoid) — if loki reported
            loki_flags = []
            for ticker, info in all_flags.items():
                for r in info["ravens"]:
                    if r["raven"] == "loki":
                        loki_flags.append((ticker, r.get("reason", "")))
            if loki_flags:
                sections.append("\n⚠️ LOKI FLAGS (short/avoid)")
                for ticker, reason in loki_flags[:5]:
                    sections.append(f"  {ticker}: {reason[:60]}")

            await execute_send_telegram({"message": "\n".join(sections)})

            # Phase 9b: Write raven_intel_summary.md at EOD
            if period == "eod":
                await self._write_raven_intel_summary(data)

        except Exception as e:
            logger.debug(f"Raven digest push failed: {e}")

    async def _write_raven_intel_summary(self, data: dict[str, Any]) -> None:
        """Write raven_intel_summary.md from aggregated data (Phase 9b)."""
        try:
            from pathlib import Path
            summary_path = Path(__file__).parent.parent.parent / "data" / "woden_memory" / "raven_intel_summary.md"

            convergences = data.get("convergences", [])
            all_flags = data.get("all_flags", {})

            lines = [f"# Raven Intel Summary", f"Updated: {data.get('updated_at', 'unknown')}", ""]

            if convergences:
                lines.append("## Convergences (3+ ravens)")
                for c in convergences[:5]:
                    reasons = "; ".join(c.get("reasons", [])[:3])
                    lines.append(f"- **{c['ticker']}**: {c['raven_count']} ravens, {c['avg_conviction']:.2f} avg — {reasons}")
                lines.append("")

            high_conv = [(t, d) for t, d in all_flags.items() if d["count"] < 3 and d["avg_conviction"] >= 0.70]
            high_conv.sort(key=lambda x: -x[1]["avg_conviction"])
            if high_conv:
                lines.append("## High Conviction")
                for ticker, info in high_conv[:5]:
                    reason = info["ravens"][0].get("reason", "") if info["ravens"] else ""
                    lines.append(f"- **{ticker}**: {info['avg_conviction']:.2f} — {reason[:80]}")
                lines.append("")

            summary_path.parent.mkdir(parents=True, exist_ok=True)
            summary_path.write_text("\n".join(lines), encoding="utf-8")
        except Exception as e:
            logger.debug(f"Raven intel summary write failed: {e}")

    async def _run_rapid_raven_wave(self) -> None:
        """C4: Rapid wave — every 15min, dispatch 3 ravens focused on positions + pipeline."""
        now = datetime.now(CT)
        if not self._calendar.is_trading_day(now.date()):
            return
        if not self._calendar.is_market_open(now):
            return
        try:
            import json as _json
            from pathlib import Path
            from backend.ravens.dispatcher import dispatch_targeted
            from backend.ravens.manager import load_config

            data_dir = Path(__file__).parent.parent.parent / "data"

            # Gather tickers from positions + pipeline
            focus_tickers: list[str] = []

            # Positions from last_snapshot.json
            snap_path = data_dir / "last_snapshot.json"
            if snap_path.exists():
                try:
                    snap = _json.loads(snap_path.read_text(encoding="utf-8"))
                    focus_tickers.extend(snap.get("prices", {}).keys())
                except Exception:
                    pass

            # Top pipeline tickers
            pipe_path = data_dir / "conviction_pipeline.json"
            if pipe_path.exists():
                try:
                    items = _json.loads(pipe_path.read_text(encoding="utf-8"))
                    if isinstance(items, dict):
                        items = items.get("items", [])
                    # Top 3 by stage priority
                    stage_priority = {"READY_TO_TRADE": 0, "VERIFIED": 1, "THESIS_FORMED": 2, "RESEARCHED": 3}
                    items.sort(key=lambda x: stage_priority.get(x.get("stage", ""), 99))
                    for it in items[:3]:
                        t = it.get("ticker")
                        if t and t not in focus_tickers:
                            focus_tickers.append(t)
                except Exception:
                    pass

            if not focus_tickers:
                return

            # Pick 3 ravens from sentinel_raven_responders config
            cfg = load_config()
            responders = cfg.get("sentinel_raven_responders", ["heimdall", "huginn", "muninn"])
            ravens_to_dispatch = responders[:3]

            task = (
                f"Rapid intraday check. Analyze these specific tickers: {', '.join(focus_tickers[:6])}. "
                f"Check for intraday price moves, volume spikes, news, technical level breaks."
            )
            await dispatch_targeted(ravens_to_dispatch, task=task, timeout_s=120)
            logger.info(f"Rapid raven wave: {len(ravens_to_dispatch)} ravens → {', '.join(focus_tickers[:6])}")
        except Exception as e:
            logger.debug(f"Rapid raven wave error: {e}")

    async def _run_universe_refresh(self) -> None:
        """Refresh the Raven ticker universe daily at 07:00 CT."""
        try:
            from backend.ravens.universe import refresh_universe
            result = await refresh_universe()
            logger.info(f"Universe refresh: {result.get('total_tickers', 0)} tickers")
        except Exception as e:
            logger.debug(f"Universe refresh error: {e}")

    async def _run_earnings_raven_dispatch(self) -> None:
        """Pre-dispatch frigg for today's earnings at 08:25 CT (Phase 6a)."""
        now = datetime.now(CT)
        if not self._calendar.is_trading_day(now.date()):
            return
        try:
            from backend.ai.tools.fmp import execute_get_earnings_calendar
            from backend.ravens.dispatcher import dispatch_raven

            result = await execute_get_earnings_calendar({})
            earnings_today = []
            if isinstance(result, list):
                earnings_today = result
            elif isinstance(result, dict):
                earnings_today = result.get("earnings", result.get("results", []))

            if not earnings_today:
                return

            symbols = [e.get("symbol", "") for e in earnings_today[:10] if e.get("symbol")]
            if symbols:
                task = (
                    f"Pre-earnings analysis. Companies reporting today: {', '.join(symbols)}. "
                    "Focus on expected moves, IV levels, key levels, and thesis for each."
                )
                await dispatch_raven("frigg", task=task, urgent=True)
                logger.info(f"Earnings pre-dispatch: frigg dispatched for {len(symbols)} names")
        except Exception as e:
            logger.debug(f"Earnings raven dispatch error: {e}")

    # ------------------------------------------------------------------
    # Raven schedule setup
    # ------------------------------------------------------------------

    def _setup_raven_jobs(self) -> None:
        """Register all Raven heartbeat jobs with APScheduler (config-driven)."""
        from backend.ravens.manager import get_active_ravens, get_raven_metadata

        active = get_active_ravens()
        metadata = get_raven_metadata()

        for name in active:
            meta = metadata.get(name, {})
            interval = meta.get("interval_minutes", 60)
            self.register_raven_job(name, interval)

        # Aggregator: every 30min during market hours
        self._scheduler.add_job(
            self._run_raven_aggregator,
            CronTrigger(
                day_of_week="mon-fri",
                hour="8-14",
                minute="*/30",
                timezone=CT,
            ),
            id="raven_aggregator",
            name="Raven aggregator",
            replace_existing=True,
            max_instances=1,
        )

        # Morning digest: 08:45 CT Mon-Fri
        self._scheduler.add_job(
            self._run_raven_morning_digest,
            CronTrigger(
                day_of_week="mon-fri",
                hour="8",
                minute="45",
                timezone=CT,
            ),
            id="raven_digest_morning",
            name="Raven morning digest",
            replace_existing=True,
            max_instances=1,
        )

        # EOD digest: 15:05 CT Mon-Fri
        self._scheduler.add_job(
            self._run_raven_eod_digest,
            CronTrigger(
                day_of_week="mon-fri",
                hour="15",
                minute="5",
                timezone=CT,
            ),
            id="raven_digest_eod",
            name="Raven EOD digest",
            replace_existing=True,
            max_instances=1,
        )

        # Universe refresh: 07:00 CT daily (before ravens start)
        self._scheduler.add_job(
            self._run_universe_refresh,
            CronTrigger(
                day_of_week="mon-fri",
                hour="7",
                minute="0",
                timezone=CT,
            ),
            id="universe_refresh",
            name="Universe refresh",
            replace_existing=True,
            max_instances=1,
        )

        # Earnings pre-dispatch: 08:25 CT Mon-Fri (Phase 6a)
        self._scheduler.add_job(
            self._run_earnings_raven_dispatch,
            CronTrigger(
                day_of_week="mon-fri",
                hour="8",
                minute="25",
                timezone=CT,
            ),
            id="earnings_raven_dispatch",
            name="Earnings raven pre-dispatch",
            replace_existing=True,
            max_instances=1,
        )

        # C4: Rapid raven wave — every 15min during market hours
        self._scheduler.add_job(
            self._run_rapid_raven_wave,
            CronTrigger(
                day_of_week="mon-fri",
                hour="8-14",
                minute="*/15",
                timezone=CT,
            ),
            id="raven_rapid_wave",
            name="Raven rapid wave (positions)",
            replace_existing=True,
            max_instances=1,
        )

        logger.info(f"Raven jobs: {len(active)} ravens + rapid wave registered from config")

    def _setup_regime_retrain_job(self) -> None:
        """v2.7: Register weekly regime model retrain job (Sunday 10:00 CT)."""
        self._scheduler.add_job(
            self._run_regime_retrain,
            CronTrigger(
                day_of_week="sun",
                hour="10",
                minute="0",
                timezone=CT,
            ),
            id="regime_retrain_weekly",
            name="Regime model weekly retrain",
            replace_existing=True,
            max_instances=1,
        )
        logger.info("Regime retrain job: Sun 10:00 CT")

    async def _run_regime_retrain(self) -> None:
        """Retrain regime model if stale. Runs Sunday 10:00 CT after weekend_research."""
        try:
            from backend.ml.regime_model import RegimeModel
            model = RegimeModel()

            if not model.is_stale():
                logger.info("Regime model is fresh — skipping retrain")
                return

            logger.info("Regime model is stale — retraining...")

            # Load data for training
            from backend.ai.tools.regime import _parse_watchlist
            from backend.ml.data_loader import load_ticker_data
            from backend.ml.features import extract_features

            tickers = _parse_watchlist()
            if not tickers:
                tickers = ["SPY", "QQQ", "AAPL", "MSFT", "NVDA", "AMZN", "META", "GOOGL"]

            spy_df = await load_ticker_data("SPY", 180)
            vix_df = await load_ticker_data("^VIX", 180)

            ticker_features = {}
            for ticker in tickers[:15]:
                try:
                    df = await load_ticker_data(ticker, 180)
                    if df is not None:
                        features = extract_features(df, spy_df, vix_df)
                        if features is not None and len(features) > 30:
                            ticker_features[ticker] = features
                except Exception:
                    continue

            if len(ticker_features) < 3:
                logger.warning("Not enough data for regime retrain")
                return

            result = model.train(ticker_features)
            logger.info(f"Regime model retrained: {result.get('status', 'unknown')}")

            # Notify via Telegram
            try:
                from backend.ai.tools.messaging import execute_send_telegram
                msg = (
                    f"🔄 Regime model retrained\n"
                    f"Tickers: {len(ticker_features)} | "
                    f"Samples: {result.get('n_training_samples', '?')} | "
                    f"Stability: {result.get('validation_stability', '?')}"
                )
                await execute_send_telegram({"message": msg})
            except Exception:
                pass

        except Exception as e:
            logger.error(f"Regime retrain job failed: {e}")

    def register_raven_job(self, name: str, interval_minutes: int = 60) -> None:
        """Register or re-register a single raven's APScheduler job. Idempotent."""
        if interval_minutes <= 30:
            trigger = CronTrigger(
                day_of_week="mon-fri",
                hour="8-14",
                minute=f"*/{interval_minutes}",
                timezone=CT,
            )
        else:
            trigger = IntervalTrigger(minutes=interval_minutes, timezone=CT)

        self._scheduler.add_job(
            self._make_raven_runner(name),
            trigger,
            id=f"raven_{name}",
            name=f"Raven: {name} ({interval_minutes}min)",
            replace_existing=True,
            max_instances=1,
        )

    def reschedule_raven_job(self, name: str, interval_minutes: int) -> None:
        """Reschedule a running raven job with a new interval."""
        job_id = f"raven_{name}"
        try:
            self._scheduler.remove_job(job_id)
        except JobLookupError:
            pass
        self.register_raven_job(name, interval_minutes)

    # ------------------------------------------------------------------
    # APScheduler event listeners
    # ------------------------------------------------------------------

    def _on_job_executed(self, event: SchedulerEvent) -> None:
        logger.debug(f"Heartbeat job '{event.job_id}' completed")

    def _on_job_error(self, event: SchedulerEvent) -> None:
        logger.error(f"Heartbeat job '{event.job_id}' error: {event.exception}")

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def start(self) -> None:
        """Start the heartbeat scheduler."""
        if self._started:
            logger.warning("Heartbeat scheduler already started")
            return

        # Seed memory files on first run
        created = seed_memory_files()
        if created:
            logger.info(f"Seeded {len(created)} memory files: {created}")

        # Register all jobs
        self._setup_jobs()
        self._setup_raven_jobs()
        self._setup_regime_retrain_job()

        # Start APScheduler
        self._scheduler.start()
        self._started = True

        logger.info("Heartbeat scheduler started with APScheduler")
        logger.info(f"  Position check: every {self._position_check_interval // 60}min Mon-Fri 9-16 CT (adaptive)")
        logger.info(f"  Watchlist scan: {self._watchlist_scan_times}:00 CT Mon-Fri")
        logger.info(f"  Morning scan: {self._morning_scan_time.strftime('%H:%M')} CT (Mon-Fri)")
        logger.info(f"  EOD review: {self._eod_review_time.strftime('%H:%M')} CT (Mon-Fri)")
        logger.info(f"  Weekend research: Sat 09:00 + Sun 15:00 CT")
        logger.info(f"  Memory tidy: Sun 17:00 CT")
        logger.info(f"  Sentinel: every 2min Mon-Fri 8:30-15:00 CT")
        logger.info(f"  Token keep-alive: every 90min (all days)")

        # Reload custom jobs persisted before this restart
        try:
            self.load_custom_jobs_on_startup()
        except Exception as e:
            logger.warning(f"Custom jobs reload failed (non-critical): {e}")

        # Log next run times
        for job in self._scheduler.get_jobs():
            if job.next_run_time:
                logger.info(f"  {job.id}: next run {job.next_run_time}")

        # Telegram: notify that the engine is online
        try:
            import asyncio as _asyncio
            from backend.ai.tools.messaging import execute_send_telegram
            jobs = self._scheduler.get_jobs()
            next_runs = []
            for job in jobs:
                if job.next_run_time and not job.id.startswith("custom_") and job.id != "token_keepalive":
                    next_runs.append(
                        f"  • {job.name}: {job.next_run_time.astimezone(CT).strftime('%-I:%M %p CT')}"
                    )
            summary = "\n".join(next_runs[:6]) if next_runs else "  (no jobs scheduled)"
            msg = f"🟢 Woden heartbeat engine online\n{summary}"
            _asyncio.get_event_loop().create_task(execute_send_telegram({"message": msg}))
        except Exception:
            pass  # Non-critical

    async def stop(self) -> None:
        """Stop the heartbeat scheduler gracefully."""
        if not self._started:
            return

        logger.info("Stopping heartbeat scheduler...")
        self._scheduler.shutdown(wait=True)
        self._started = False
        logger.info("Heartbeat scheduler stopped")

    # ------------------------------------------------------------------
    # Manual triggers
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # Custom job management
    # ------------------------------------------------------------------

    def add_custom_job(self, job: Any) -> None:
        """Register an approved custom job with APScheduler."""
        from backend.heartbeat.custom_jobs import get_custom_job_store

        async def _run_custom() -> None:
            if not await self._check_auth():
                return
            result = await self._runner.run_cycle(
                job.schedule_type,
                bypass_position_guard=True,
                label=job.label or "",
                custom_task=job.task,
            )
            if result and result.response:
                source = HEARTBEAT_SOURCES.get(job.schedule_type, f"heartbeat_{job.schedule_type}")
                await publish_heartbeat_message(
                    content=result.response,
                    source=source,
                    metadata={
                        "tools_called": list(dict.fromkeys(result.tools_called)),
                        "usage": result.usage,
                        "custom_job_id": job.id,
                        "custom_job_label": job.label,
                    },
                )
            # Increment runs; auto-remove if max_runs reached or trigger=once
            store = get_custom_job_store()
            runs = store.increment_runs(job.id)
            if job.trigger == "once" or (job.max_runs and runs >= job.max_runs):
                self.remove_custom_job(job.id)

        # Build trigger
        run_at_dt = job.run_at_datetime() if hasattr(job, "run_at_datetime") else None

        if job.trigger == "once" and run_at_dt:
            trigger = DateTrigger(run_date=run_at_dt, timezone=CT)
        elif job.trigger == "interval" and job.interval_minutes:
            trigger = IntervalTrigger(minutes=job.interval_minutes, timezone=CT)
        else:
            logger.error(f"Cannot build trigger for custom job {job.id[:8]}: trigger={job.trigger}")
            return

        apscheduler_id = f"custom_{job.id}"
        self._scheduler.add_job(
            _run_custom,
            trigger,
            id=apscheduler_id,
            name=f"Custom: {job.label or job.schedule_type}",
            replace_existing=True,
            max_instances=1,
        )
        get_custom_job_store().mark_active(job.id)
        logger.info(
            f"Custom job registered: {apscheduler_id[:16]} "
            f"({job.schedule_type} / {job.trigger})"
        )

    def remove_custom_job(self, job_id: str) -> bool:
        """Remove a custom job from APScheduler."""
        apscheduler_id = f"custom_{job_id}"
        try:
            self._scheduler.remove_job(apscheduler_id)
            logger.info(f"Custom job removed from scheduler: {apscheduler_id[:20]}")
            return True
        except JobLookupError:
            logger.debug(f"Custom job not found in scheduler: {apscheduler_id[:20]}")
            return False

    def load_custom_jobs_on_startup(self) -> None:
        """Reload approved/active custom jobs from CustomJobStore on restart."""
        from backend.heartbeat.custom_jobs import get_custom_job_store

        store = get_custom_job_store()
        loaded = 0
        expired = 0

        for job in store.list_active():
            now = datetime.now(CT)
            if job.trigger == "once":
                run_at_dt = job.run_at_datetime()
                if run_at_dt and run_at_dt > now:
                    self.add_custom_job(job)
                    loaded += 1
                else:
                    store.cancel(job.id)
                    expired += 1
            elif job.trigger == "interval":
                if job.max_runs is None or job.runs_completed < job.max_runs:
                    self.add_custom_job(job)
                    loaded += 1
                else:
                    store.cancel(job.id)
                    expired += 1

        if loaded or expired:
            logger.info(
                f"Custom jobs on startup: {loaded} reloaded, {expired} expired/cancelled"
            )

    # ------------------------------------------------------------------
    # Manual triggers
    # ------------------------------------------------------------------

    async def trigger_manual(self, schedule_type: str) -> bool:
        """Manually trigger a heartbeat cycle (for testing or ad-hoc)."""
        logger.info(f"Manual heartbeat trigger: {schedule_type}")
        try:
            result = await self._runner.run_cycle(schedule_type, bypass_position_guard=True)
            if result and result.response:
                source = HEARTBEAT_SOURCES.get(schedule_type, f"heartbeat_{schedule_type}")
                await publish_heartbeat_message(
                    content=result.response,
                    source=source,
                    metadata={
                        "tools_called": list(dict.fromkeys(result.tools_called)),
                        "usage": result.usage,
                    },
                )
            return result is not None
        except Exception as e:
            logger.error(f"Manual trigger failed: {e}")
            return False

    def reset_circuit_breaker(self) -> None:
        """Manually reset the runner's circuit breaker."""
        self._runner.reset_circuit_breaker()

    # ------------------------------------------------------------------
    # Status / Health
    # ------------------------------------------------------------------

    @property
    def is_running(self) -> bool:
        return self._started

    def get_health(self) -> dict[str, Any]:
        """Return health data for /api/health and the status UI."""
        jobs_status = {}
        if self._started:
            for job in self._scheduler.get_jobs():
                jobs_status[job.id] = {
                    "name": job.name,
                    "next_run": (
                        job.next_run_time.isoformat() if job.next_run_time else None
                    ),
                }

        runner_status = self._runner.get_status()

        return {
            "is_running": self._started,
            "last_heartbeat_run": (
                self._last_heartbeat_run.isoformat()
                if self._last_heartbeat_run
                else None
            ),
            "circuit_breaker_status": (
                "open" if runner_status.get("circuit_breaker_open") else "closed"
            ),
            "consecutive_errors": runner_status.get("consecutive_failures", 0),
            "daily_api_spend": runner_status.get("daily_usage", {}).get(
                "estimated_cost_usd", 0
            ),
            "daily_suggestions": runner_status.get("daily_usage", {}).get(
                "suggestions_count", 0
            ),
            "jobs": jobs_status,
            "config": {
                "position_check_interval_s": self._position_check_interval,
                "watchlist_scan_times": self._watchlist_scan_times,
                "morning_scan_time": self._morning_scan_time.strftime("%H:%M"),
                "eod_review_time": self._eod_review_time.strftime("%H:%M"),
                "weekend_research": "Sat 09:00, Sun 16:00",
                "memory_tidy": "Sun 18:00",
            },
        }


# ---------------------------------------------------------------------------
# Global singleton
# ---------------------------------------------------------------------------

_scheduler: HeartbeatScheduler | None = None


def get_heartbeat_scheduler() -> HeartbeatScheduler | None:
    """Get the global heartbeat scheduler instance."""
    return _scheduler


def set_heartbeat_scheduler(scheduler: HeartbeatScheduler | None) -> None:
    """Set the global heartbeat scheduler instance."""
    global _scheduler
    _scheduler = scheduler
