"""
Session Management for Woden Messaging

Manages user sessions across messaging platforms, tracking
active conversations and user preferences.
"""

import logging
from datetime import datetime, timedelta
from enum import Enum
from typing import Optional
from dataclasses import dataclass, field
from threading import Lock

logger = logging.getLogger(__name__)


class Platform(str, Enum):
    """Supported messaging platforms."""
    WHATSAPP = "whatsapp"
    DISCORD = "discord"
    TELEGRAM = "telegram"
    WEB = "web"


@dataclass
class UserSession:
    """Represents an active user session."""
    user_id: str
    platform: Platform
    chat_id: str
    created_at: datetime = field(default_factory=datetime.now)
    last_active: datetime = field(default_factory=datetime.now)
    message_count: int = 0
    active_proposal_id: Optional[str] = None
    preferences: dict = field(default_factory=dict)

    def update_activity(self) -> None:
        """Update the last activity timestamp."""
        self.last_active = datetime.now()
        self.message_count += 1

    def is_expired(self, timeout_minutes: int = 60) -> bool:
        """Check if the session has expired."""
        expiry_time = self.last_active + timedelta(minutes=timeout_minutes)
        return datetime.now() > expiry_time

    def set_active_proposal(self, proposal_id: str) -> None:
        """Set the currently active proposal for this session."""
        self.active_proposal_id = proposal_id

    def clear_active_proposal(self) -> None:
        """Clear the active proposal."""
        self.active_proposal_id = None


@dataclass
class NotificationPreferences:
    """User notification preferences."""
    trade_proposals: bool = True
    trade_executions: bool = True
    position_alerts: bool = True
    system_notifications: bool = True
    daily_summary: bool = True
    quiet_hours_start: Optional[int] = None  # Hour (0-23)
    quiet_hours_end: Optional[int] = None


class SessionManager:
    """
    Manages user sessions across messaging platforms.

    Provides:
    - Session creation and tracking
    - User preference management
    - Session cleanup
    - Multi-platform user mapping
    """

    def __init__(self, session_timeout_minutes: int = 60):
        self.session_timeout = session_timeout_minutes
        self._sessions: dict[str, UserSession] = {}  # key: platform:user_id
        self._chat_to_user: dict[str, str] = {}  # chat_id -> user_id
        self._user_platforms: dict[str, set[Platform]] = {}  # user_id -> platforms
        self._notification_prefs: dict[str, NotificationPreferences] = {}
        self._lock = Lock()

    def _make_session_key(self, platform: Platform, user_id: str) -> str:
        """Create a unique session key."""
        return f"{platform.value}:{user_id}"

    def get_session(
        self,
        platform: Platform,
        user_id: str
    ) -> Optional[UserSession]:
        """Get an existing session."""
        key = self._make_session_key(platform, user_id)
        with self._lock:
            session = self._sessions.get(key)
            if session and not session.is_expired(self.session_timeout):
                return session
            elif session and session.is_expired(self.session_timeout):
                # Clean up expired session
                del self._sessions[key]
            return None

    def create_session(
        self,
        platform: Platform,
        user_id: str,
        chat_id: str
    ) -> UserSession:
        """Create a new session."""
        key = self._make_session_key(platform, user_id)

        with self._lock:
            session = UserSession(
                user_id=user_id,
                platform=platform,
                chat_id=chat_id
            )
            self._sessions[key] = session
            self._chat_to_user[chat_id] = user_id

            # Track user platforms
            if user_id not in self._user_platforms:
                self._user_platforms[user_id] = set()
            self._user_platforms[user_id].add(platform)

            logger.info(f"Created session for {user_id} on {platform.value}")
            return session

    def update_session(
        self,
        platform: Platform,
        user_id: str,
        chat_id: str
    ) -> UserSession:
        """Update an existing session or create a new one."""
        session = self.get_session(platform, user_id)

        if session:
            session.update_activity()
            # Update chat_id if changed
            if session.chat_id != chat_id:
                with self._lock:
                    # Remove old chat mapping
                    if session.chat_id in self._chat_to_user:
                        del self._chat_to_user[session.chat_id]
                    # Add new mapping
                    self._chat_to_user[chat_id] = user_id
                    session.chat_id = chat_id
            return session

        return self.create_session(platform, user_id, chat_id)

    def get_session_by_chat(self, chat_id: str) -> Optional[UserSession]:
        """Get a session by chat ID."""
        with self._lock:
            user_id = self._chat_to_user.get(chat_id)
            if not user_id:
                return None

            # Find the session (need to check all platforms)
            for key, session in self._sessions.items():
                if session.chat_id == chat_id and not session.is_expired(self.session_timeout):
                    return session

            return None

    def get_user_sessions(self, user_id: str) -> list[UserSession]:
        """Get all active sessions for a user."""
        sessions = []
        with self._lock:
            for key, session in self._sessions.items():
                if session.user_id == user_id and not session.is_expired(self.session_timeout):
                    sessions.append(session)
        return sessions

    def get_user_platforms(self, user_id: str) -> set[Platform]:
        """Get all platforms a user is connected on."""
        with self._lock:
            return self._user_platforms.get(user_id, set()).copy()

    def set_active_proposal(
        self,
        platform: Platform,
        user_id: str,
        proposal_id: str
    ) -> bool:
        """Set the active proposal for a user session."""
        session = self.get_session(platform, user_id)
        if session:
            session.set_active_proposal(proposal_id)
            return True
        return False

    def clear_active_proposal(
        self,
        platform: Platform,
        user_id: str
    ) -> bool:
        """Clear the active proposal for a user session."""
        session = self.get_session(platform, user_id)
        if session:
            session.clear_active_proposal()
            return True
        return False

    def get_active_proposal(
        self,
        platform: Platform,
        user_id: str
    ) -> Optional[str]:
        """Get the active proposal for a user session."""
        session = self.get_session(platform, user_id)
        if session:
            return session.active_proposal_id
        return None

    # Notification preferences

    def get_notification_preferences(
        self,
        user_id: str
    ) -> NotificationPreferences:
        """Get notification preferences for a user."""
        with self._lock:
            if user_id not in self._notification_prefs:
                self._notification_prefs[user_id] = NotificationPreferences()
            return self._notification_prefs[user_id]

    def set_notification_preferences(
        self,
        user_id: str,
        preferences: NotificationPreferences
    ) -> None:
        """Set notification preferences for a user."""
        with self._lock:
            self._notification_prefs[user_id] = preferences
        logger.info(f"Updated notification preferences for {user_id}")

    def should_notify(
        self,
        user_id: str,
        notification_type: str
    ) -> bool:
        """Check if a user should receive a notification type."""
        prefs = self.get_notification_preferences(user_id)

        # Check quiet hours
        if prefs.quiet_hours_start is not None and prefs.quiet_hours_end is not None:
            current_hour = datetime.now().hour
            if prefs.quiet_hours_start <= prefs.quiet_hours_end:
                # Same day range (e.g., 22-06 wraps around)
                in_quiet = prefs.quiet_hours_start <= current_hour < prefs.quiet_hours_end
            else:
                # Overnight range
                in_quiet = current_hour >= prefs.quiet_hours_start or current_hour < prefs.quiet_hours_end

            if in_quiet:
                return False

        # Check notification type
        type_map = {
            "trade_proposal": prefs.trade_proposals,
            "trade_executed": prefs.trade_executions,
            "position_alert": prefs.position_alerts,
            "system_notification": prefs.system_notifications,
            "daily_summary": prefs.daily_summary
        }

        return type_map.get(notification_type, True)

    # Session cleanup

    def cleanup_expired_sessions(self) -> int:
        """Remove expired sessions. Returns count of removed sessions."""
        removed = 0

        with self._lock:
            expired_keys = [
                key for key, session in self._sessions.items()
                if session.is_expired(self.session_timeout)
            ]

            for key in expired_keys:
                session = self._sessions.pop(key)
                # Clean up chat mapping
                if session.chat_id in self._chat_to_user:
                    del self._chat_to_user[session.chat_id]
                # Clean up user platforms
                if session.user_id in self._user_platforms:
                    self._user_platforms[session.user_id].discard(session.platform)
                    if not self._user_platforms[session.user_id]:
                        del self._user_platforms[session.user_id]
                removed += 1

        if removed > 0:
            logger.info(f"Cleaned up {removed} expired sessions")

        return removed

    def get_active_session_count(self) -> int:
        """Get count of active sessions."""
        with self._lock:
            return sum(
                1 for session in self._sessions.values()
                if not session.is_expired(self.session_timeout)
            )

    def get_all_recipients(
        self,
        notification_type: Optional[str] = None
    ) -> list[tuple[Platform, str]]:
        """
        Get all active recipients for notifications.

        Returns list of (platform, chat_id) tuples.
        """
        recipients = []

        with self._lock:
            for session in self._sessions.values():
                if session.is_expired(self.session_timeout):
                    continue

                # Check notification preferences if type specified
                if notification_type and not self.should_notify(
                    session.user_id,
                    notification_type
                ):
                    continue

                recipients.append((session.platform, session.chat_id))

        return recipients

    def get_stats(self) -> dict:
        """Get session statistics."""
        with self._lock:
            active = 0
            expired = 0
            by_platform = {}

            for session in self._sessions.values():
                if session.is_expired(self.session_timeout):
                    expired += 1
                else:
                    active += 1
                    platform = session.platform.value
                    by_platform[platform] = by_platform.get(platform, 0) + 1

            return {
                "active_sessions": active,
                "expired_sessions": expired,
                "total_sessions": len(self._sessions),
                "unique_users": len(self._user_platforms),
                "by_platform": by_platform
            }
