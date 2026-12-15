"""Constants: hosts, timeouts, exit codes. One place for every tunable."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]  # the repo root (src/woden_etrade/config.py)

BASE_URL = "https://api.etrade.com"
AUTHORIZE_URL = "https://us.etrade.com/e/t/etws/authorize"

KEYRING_SERVICE = "woden-etrade"
KEY_CONSUMER_KEY = "ETRADE_CONSUMER_KEY"
KEY_CONSUMER_SECRET = "ETRADE_CONSUMER_SECRET"
KEY_ACCESS_TOKEN = "ETRADE_ACCESS_TOKEN"

CONNECT_TIMEOUT = 10.0
READ_TIMEOUT = 20.0
DEFAULT_DEADLINE = 60.0
WATCHDOG_GRACE = 3.0  # hard stop this many seconds after the soft deadline

# Minimum seconds between two requests, per module (2/s accounts, 4/s market).
PACE_ACCOUNTS = 0.5
PACE_MARKET = 0.25

# Retry limits per error class.
RETRIES_BUSY = 3  # HTTP 500 with E*TRADE code 100
RETRIES_MAINTENANCE = 2  # HTTP 500 with E*TRADE code 670
RETRIES_RATE_LIMIT = 2  # HTTP 400 HTML "exceeded the rate limit"
RETRIES_NETWORK = 1
BACKOFF_BASE = 1.0
BACKOFF_CAP = 20.0

# Browser login (see login.py and browser.py).
KEYRING_WEB_SERVICE = "woden-etrade-web"  # generic credential: web user name and password
LOGIN_DEADLINE = 180.0  # headless, seconds (the submit can stay busy up to 90 s)
LOGIN_DEADLINE_HEADED = 300.0  # headed: the user may need to approve a 2FA prompt
LOGIN_WATCHDOG_GRACE = 10.0  # after the deadline: time for the web logout and the browser close
LOGIN_BROWSERS = ("msedge", "chrome", "chromium")
LOGIN_DEFAULT_BROWSER = "msedge"
LOGIN_PROFILE_DIR = "var/browser-profile"  # under the repo root; gitignored
LOGIN_DEBUG_DIR = "var/login-debug"  # under the repo root; gitignored

# Token model (see tokens.py).
IDLE_RISK_MINUTES = 110
DEAD_GUARD_MINUTES = 5  # token is dead from 23:55 New York time

QUOTE_BATCH = 50  # E*TRADE takes 50 per call with overrideSymbolCount=true; 25 without it (error 1023)
QUOTE_BATCH_PLAIN = 25
QUOTE_DETAILS = ("ALL", "INTRADAY", "OPTIONS", "WEEK_52", "FUNDAMENTAL")
ALERTS_MAX = 300
PAGE_SIZE = 50
MAX_PAGES = 400  # guard against a paging loop

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_LOGIN_NEEDED = 3
EXIT_RATE_LIMITED = 4
EXIT_UNAVAILABLE = 5
EXIT_API_ERROR = 6
EXIT_NETWORK = 7  # network error and timeout
EXIT_LOGIN_FAILURE = 8  # browser login failed (see login.py)
EXIT_CONFIG = 9
EXIT_PARTIAL = 10

# Straddle snapshots (see straddle.py and snapshots.py).
STRADDLE_STRIKES = 7  # strikes asked around the price: enough to find the ATM and its two neighbours
STRADDLE_WIDE_MARKET = 0.25  # warn when (ask - bid) / mid on a leg is above this
STRADDLES_DEADLINE = 300.0
STRADDLES_DEFAULT_DAYS = 14
SNAPSHOT_DB = "var/etrade-snapshots.sqlite"  # under the repo root; gitignored

# Orders (see orders.py and previews.py).
MAX_ORDER_QTY = {"OPTN": 10, "EQ": 1000}  # contracts / shares per order; above is a usage error
PREVIEW_TTL_SECONDS = 170  # E*TRADE keeps a preview id about 3 minutes; stay under
PREVIEW_DB = "var/etrade-previews.sqlite"  # under the repo root; gitignored
PREVIEW_DB_ENV = "WODEN_ETRADE_PREVIEW_DB"  # path override, for tests
GATE_LOG = "C:/Users/you/AppData/Local/hermes/profiles/woden/workspace/governance/gate-log.jsonl"  # written by gate_order.py; see gate.py
ORDER_MAX_DECIMALS = {"OPTN": 2, "EQ": 4}  # decimals allowed in --limit
ORDER_CHAIN_STRIKES = 7  # strikes asked around --strike to prove the strike exists

# Chain snapshots (see snapshots.py): one row per contract per day, in their own file.
CHAIN_SNAPSHOT_DB = "var/etrade-chain-snapshots.sqlite"  # under the repo root; gitignored
CHAIN_SNAPSHOT_DB_ENV = "WODEN_ETRADE_CHAIN_DB"  # path override, for tests
CHAIN_SNAPSHOT_EXPIRIES = 4
CHAIN_SNAPSHOT_MAX_DTE = 60
CHAIN_SNAPSHOT_STRIKES = 20  # strikes asked around the price per expiry
CHAIN_SNAPSHOT_DEADLINE = 300.0
