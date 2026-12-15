"""
Woden Trading Assistant - Trading Session ORM Model

SQLAlchemy model for tracking trading session lifecycle and statistics.
"""

from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, Index, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from backend.db.base import Base, UUIDMixin, TimestampMixin


class TradingSessionModel(Base, UUIDMixin, TimestampMixin):
    """
    Trading session tracking.

    Records session start/end times, trading mode, execution statistics,
    and scheduler task execution history. Used for daily/weekly analysis
    and persona evolution.
    """

    __tablename__ = "trading_sessions"

    # Session timing
    start_time: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
        comment="Session start timestamp",
    )

    end_time: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        comment="Session end timestamp (null if still active)",
    )

    # Trading mode during session
    mode: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="supervised",
        comment="Trading mode: supervised, paper, or live",
    )

    # Session statistics (updated during session)
    # Expected structure:
    # {
    #   "proposals_generated": 0,
    #   "proposals_confirmed": 0,
    #   "proposals_rejected": 0,
    #   "proposals_expired": 0,
    #   "trades_executed": 0,
    #   "total_pnl": 0.0,
    #   "win_count": 0,
    #   "loss_count": 0,
    #   "max_drawdown": 0.0,
    #   "starting_portfolio_value": 0.0,
    #   "ending_portfolio_value": 0.0
    # }
    stats: Mapped[dict] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        comment="Session trading statistics",
    )

    # Scheduler task execution log
    # Expected structure:
    # [
    #   {
    #     "task": "market_prep",
    #     "executed_at": "2026-02-01T09:25:00-05:00",
    #     "result": "success",
    #     "duration_ms": 1234
    #   },
    #   {
    #     "task": "daily_summary",
    #     "executed_at": "2026-02-01T16:00:00-05:00",
    #     "result": "success",
    #     "duration_ms": 2345
    #   }
    # ]
    tasks_executed: Mapped[list] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        comment="Log of scheduler tasks executed during session",
    )

    # Notes for weekly reflection and persona evolution
    notes: Mapped[Optional[str]] = mapped_column(
        Text,
        nullable=True,
        comment="Session notes for reflection and evolution",
    )

    # Table indexes
    __table_args__ = (
        Index("ix_trading_sessions_start_time", "start_time"),
        Index("ix_trading_sessions_mode", "mode"),
        Index("ix_trading_sessions_end_time", "end_time"),
    )

    def __repr__(self) -> str:
        status = "active" if self.end_time is None else "ended"
        return (
            f"<TradingSessionModel(id={self.id}, mode={self.mode}, "
            f"status={status}, start={self.start_time})>"
        )

    @property
    def is_active(self) -> bool:
        """Check if the session is still active."""
        return self.end_time is None

    @property
    def duration_seconds(self) -> Optional[float]:
        """Get session duration in seconds."""
        if self.end_time is None:
            return None
        delta = self.end_time - self.start_time
        return delta.total_seconds()

    def get_stat(self, key: str, default: any = 0) -> any:
        """Get a specific statistic value."""
        return self.stats.get(key, default)

    def update_stat(self, key: str, value: any) -> None:
        """Update a specific statistic value."""
        if self.stats is None:
            self.stats = {}
        self.stats[key] = value

    def increment_stat(self, key: str, amount: int = 1) -> None:
        """Increment a numeric statistic."""
        if self.stats is None:
            self.stats = {}
        current = self.stats.get(key, 0)
        self.stats[key] = current + amount

    def add_task_execution(
        self,
        task_name: str,
        result: str,
        duration_ms: Optional[int] = None,
    ) -> None:
        """Add a task execution record to the log."""
        if self.tasks_executed is None:
            self.tasks_executed = []

        entry = {
            "task": task_name,
            "executed_at": datetime.now().isoformat(),
            "result": result,
        }
        if duration_ms is not None:
            entry["duration_ms"] = duration_ms

        self.tasks_executed.append(entry)

    def get_win_rate(self) -> Optional[float]:
        """Calculate win rate as a percentage."""
        wins = self.get_stat("win_count", 0)
        losses = self.get_stat("loss_count", 0)
        total = wins + losses
        if total == 0:
            return None
        return (wins / total) * 100

    def get_proposal_confirmation_rate(self) -> Optional[float]:
        """Calculate proposal confirmation rate as a percentage."""
        generated = self.get_stat("proposals_generated", 0)
        confirmed = self.get_stat("proposals_confirmed", 0)
        if generated == 0:
            return None
        return (confirmed / generated) * 100
