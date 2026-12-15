"""Constants and settings. One place for every tunable.

Settings: env `WODEN_DATA_<NAME>` first, then the JSON file `var/woden-data.json`
(gitignored), else None. No setting has a default value in the repo.
"""

import json
import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]  # the repo root (src/woden_data/config.py)

CONFIG_FILE = ROOT / "var" / "woden-data.json"
DEFAULT_DB = ROOT / "var" / "data.sqlite"
ENV_PREFIX = "WODEN_DATA_"
ENV_DB = "WODEN_DATA_DB"

CONNECT_TIMEOUT = 10.0
READ_TIMEOUT = 20.0
DEFAULT_DEADLINE = 60.0
WATCHDOG_GRACE = 3.0  # hard stop this many seconds after the soft deadline
MAX_REDIRECTS = 5

BACKOFF_BASE = 1.0
BACKOFF_CAP = 20.0
RETRIES_RATE_LIMIT = 2
RETRIES_SERVER = 2
RETRIES_NETWORK = 1

DB_BUSY_TIMEOUT = 10.0  # seconds a second process waits for the SQLite lock

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_RATE_LIMITED = 4
EXIT_UNAVAILABLE = 5
EXIT_SOURCE_ERROR = 6  # source error or changed shape
EXIT_NETWORK = 7  # network error and timeout (including the command deadline)
EXIT_CONFIG = 9
EXIT_PARTIAL = 10


def db_path() -> Path:
    override = os.environ.get(ENV_DB)
    return Path(override) if override else DEFAULT_DB


def setting(name: str) -> str | None:
    """Return the setting `name` (for example `SEC_CONTACT`), or None."""
    value = os.environ.get(ENV_PREFIX + name)
    if value and value.strip():
        return value.strip()
    try:
        data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    value = data.get(name) if isinstance(data, dict) else None
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


PLACEHOLDER_DOMAIN = "woden.local"
_EMAIL = re.compile(r"[^\s@<>()\[\],;]+@([^\s@<>()\[\],;]+)")
_NEED_PLACEHOLDER = "use the @woden.local placeholder, never a personal email"


def contact_is_safe(value: str) -> bool:
    """True when the contact has no email, or only emails at the placeholder domain."""
    return all(m.group(1).lower().rstrip(".") == PLACEHOLDER_DOMAIN for m in _EMAIL.finditer(value))


def sec_contact() -> str:
    """The contact for the SEC user agent. Missing or a real email = the config error (exit 9)."""
    from .errors import ConfigError

    value = setting("SEC_CONTACT")
    if value is None:
        raise ConfigError(f"set WODEN_DATA_SEC_CONTACT for the SEC user agent: {_NEED_PLACEHOLDER}")
    if not contact_is_safe(value):
        raise ConfigError(f"WODEN_DATA_SEC_CONTACT holds a real email: {_NEED_PLACEHOLDER}")
    return value
