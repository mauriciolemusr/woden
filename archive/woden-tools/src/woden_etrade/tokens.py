"""Access token store and expiry model.

TOKEN MODEL (two independent clocks; two earlier projects mixed them up):

* The 2-hour clock is an IDLE timer. Any API call resets it.
  `GET /oauth/renew_access_token` also resets it, with no browser. It returns
  only a text line, never a new token. So a token stays alive until midnight
  as long as a call or a renew happens at least every 2 hours.
* Midnight US Eastern is a HARD expiry. Only a full browser login recovers it.
  Use ZoneInfo("America/New_York"), never Chicago. `expires_at` is the next
  New York midnight, computed from the New York calendar date, so the offset
  is right on DST change days.
* The tool treats the token as dead from 23:55 New York time (no margin game:
  a margin plus a wrong zone once left a window where the clock said "alive"
  while every call failed).
* `oauth_problem=token_expired` or HTTP 401 from E*TRADE wins over the clock.
* A failed renew never changes or deletes the stored token.
"""

import json
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from . import clock, config, secrets
from .errors import LoginNeeded

NY = ZoneInfo("America/New_York")

ACTIVE = "ACTIVE"
IDLE_RISK = "IDLE_RISK"
DEAD = "DEAD"
NO_TOKEN = "NO_TOKEN"


@dataclass
class StoredToken:
    oauth_token: str = field(repr=False)
    oauth_token_secret: str = field(repr=False)
    obtained_at: datetime
    expires_at: datetime
    last_renew_at: datetime

    def to_json(self) -> str:
        return json.dumps(
            {
                "oauth_token": self.oauth_token,
                "oauth_token_secret": self.oauth_token_secret,
                "obtained_at": self.obtained_at.isoformat(),
                "expires_at": self.expires_at.isoformat(),
                "last_renew_at": self.last_renew_at.isoformat(),
            }
        )

    @classmethod
    def from_json(cls, text: str) -> "StoredToken":
        data = json.loads(text)
        parsed = {}
        for name in ("obtained_at", "expires_at", "last_renew_at"):
            value = datetime.fromisoformat(data[name])
            if value.tzinfo is None:
                raise ValueError("naive timestamp")
            parsed[name] = value
        return cls(str(data["oauth_token"]), str(data["oauth_token_secret"]), **parsed)


def now_ny() -> datetime:
    return clock.now().astimezone(NY)


def next_ny_midnight(moment: datetime) -> datetime:
    """The next 00:00 in New York after `moment`, DST-correct."""
    local = moment.astimezone(NY)
    nxt: date = local.date() + timedelta(days=1)
    return datetime(nxt.year, nxt.month, nxt.day, tzinfo=NY)


def new_token(oauth_token: str, oauth_token_secret: str) -> StoredToken:
    moment = now_ny()
    return StoredToken(oauth_token, oauth_token_secret, moment, next_ny_midnight(moment), moment)


def state_of(token: StoredToken | None) -> str:
    if token is None:
        return NO_TOKEN
    moment = clock.now()
    if moment >= token.expires_at - timedelta(minutes=config.DEAD_GUARD_MINUTES):
        return DEAD
    if moment - token.last_renew_at > timedelta(minutes=config.IDLE_RISK_MINUTES):
        return IDLE_RISK
    return ACTIVE


def load() -> StoredToken | None:
    """Read the token from keyring. None if absent or unreadable."""
    raw = secrets.get_value(config.KEY_ACCESS_TOKEN)
    if not raw:
        return None
    try:
        token = StoredToken.from_json(raw)
    except (ValueError, KeyError, TypeError):
        return None
    secrets.register(token.oauth_token, token.oauth_token_secret)
    return token


def save(token: StoredToken) -> None:
    secrets.register(token.oauth_token, token.oauth_token_secret)
    secrets.set_value(config.KEY_ACCESS_TOKEN, token.to_json())


def require_live() -> StoredToken:
    """Return the stored token, or raise LoginNeeded when none or dead."""
    token = load()
    state = state_of(token)
    if token is None:
        raise LoginNeeded("no access token stored; login needed")
    if state == DEAD:
        raise LoginNeeded("access token is past its New York midnight expiry; login needed")
    return token

