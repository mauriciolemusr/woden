"""Constants: hosts, timeouts, exit codes. One place for every tunable."""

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

# Token model (see tokens.py).
IDLE_RISK_MINUTES = 110
DEAD_GUARD_MINUTES = 5  # token is dead from 23:55 New York time

QUOTE_BATCH = 25
PAGE_SIZE = 50
MAX_PAGES = 400  # guard against a paging loop

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_LOGIN_NEEDED = 3
EXIT_RATE_LIMITED = 4
EXIT_UNAVAILABLE = 5
EXIT_API_ERROR = 6
EXIT_NETWORK = 7  # network error and timeout
EXIT_LOGIN_FAILURE = 8  # reserved for the browser login lane
EXIT_CONFIG = 9
EXIT_PARTIAL = 10
