"""
Woden v2 — Heartbeat Engine

Background autonomous agent loop: scheduled scans, position checks,
daily suggestions, and end-of-day reviews.

The heartbeat scheduler uses APScheduler to run alongside FastAPI:
  - Position checks every 60s (market hours only)
  - Watchlist scans every 30min (trading days)
  - Morning scan at 09:30 ET (must produce >= 1 trade suggestion)
  - EOD review at 16:15 ET
  - Weekend research every 3h (Sat/Sun)

All schedules are configurable via env vars. Each cycle checks
E*Trade auth and market calendar before running.
"""

from backend.heartbeat.scheduler import (
    HeartbeatScheduler,
    get_heartbeat_scheduler,
    set_heartbeat_scheduler,
)

__all__ = [
    "HeartbeatScheduler",
    "get_heartbeat_scheduler",
    "set_heartbeat_scheduler",
]
