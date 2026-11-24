"""Paths and every tunable number of the watch sweep. All thresholds are starting values (design 2.3, 2.4)."""

import os
from pathlib import Path

from .. import config as _config

DEFAULT_STATE_DIR = Path("C:/Users/you/AppData/Local/hermes/profiles/woden/workspace/state")
ENV_STATE_DIR = "WODEN_WATCH_STATE_DIR"  # tests and other setups
ENV_DB = "WODEN_WATCH_DB"
ENV_WATCHLIST = "WODEN_WATCH_WATCHLIST"
SOURCE = "E*TRADE quotes"
QUOTE_CHUNK = 25  # symbols per bridge call; the E*TRADE client batches by its own limit (50 after lane L1)
FEED_SECONDS = 8.0  # the whole quote pull of one sweep; each sweep must end in under 10 s
STALE_SECONDS = 300  # a last trade older than this in session = STALE row, no trigger
THIN_SPREAD = 0.01  # (ask - bid) / mid above this = thin quote; a trigger then needs 2 sweeps in a row
SWEEP_TOLERANCE_MIN = 7  # the run time may differ from the slot by this many minutes

FUNDS = frozenset(
    "SPY QQQ IWM DIA RSP SMH XLK XLF XLE XLV XLY XLP XLI XLB XLU XLRE XLC VIX VIX9D VIX3M TNX USO GLD UUP KRE".split()
)
GAUGES = ("SPY", "QQQ", "IWM", "DIA", "RSP", "SMH", "VIX", "VIX9D", "VIX3M", "TNX", "USO", "GLD", "UUP", "KRE")
SECTOR_FUNDS = ("XLK", "XLF", "XLE", "XLV", "XLY", "XLP", "XLI", "XLB", "XLU", "XLRE", "XLC")
MARKET = "SPY"

# T1
T1_ATR = 0.25
T1_PACE_STRONG = 1.5
# T3 (day move in ATR%)
T3_PACE = 2.0
T3_MOVE_ATR = 0.5
T3_PACE_ALONE = 3.0
T3_PRE_PACE, T3_PRE_PACE_ALONE = 3.0, 4.0  # before 09:00 CT
T3_STRONG_PACE, T3_STRONG_MOVE_ATR = 3.0, 1.0
# T4
T4_ATR, T4_MIN_PCT, T4_STRONG_ATR, T4_STRONG_PCT = 1.5, 2.0, 2.5, 5.0
# T5
T5_ATR, T5_MIN_PCT, T5_STRONG_PCT, T5_MAX_GAP_MIN = 0.75, 1.5, 3.0, 20
# T6
T6_POINTS, T6_ATR, T6_AGAINST_PCT = 2.0, 1.0, 1.0
# T6s
T6S_PCT, T6S_VS_SPY, T6S_STRONG_PCT = 1.5, 1.0, 2.5
# T7
T7_PCT, T7_ATR, T7_STRONG_PCT = 2.0, 1.0, 5.0
# T2
T2_ATR = 0.25
# actions
COMBO_MINUTES = 30
ANALYSIS_GAP_MINUTES = 60
HELD_MOVE_UP, HELD_MOVE_DOWN = 0.75, 0.25  # range position at the 14:45 close check
OWN_CURVE_DAYS = 20

TRIGGER_TYPES = ("T1", "T2", "T3", "T4", "T5", "T6", "T6s", "T7", "T8")

# A name with no sector fund in `state/sector_cache.json` uses this map (watchlist of 2026-11-23).
SECTOR_FALLBACK = {
    "AAPL": "XLK", "AMD": "XLK", "INTC": "XLK", "MSFT": "XLK", "NVDA": "XLK", "ORCL": "XLK", "SMCI": "XLK", "TXN": "XLK",
    "PLTR": "XLK", "MSTR": "XLK", "SOFI": "XLF", "HOOD": "XLF", "V": "XLF", "BRK-B": "XLF",
    "AMZN": "XLY", "TSLA": "XLY", "ABNB": "XLY", "BBY": "XLY", "CAKE": "XLY", "CHWY": "XLY", "CMG": "XLY",
    "EBAY": "XLY", "F": "XLY", "HD": "XLY", "HTZ": "XLY", "MCD": "XLY", "NKE": "XLY", "RIVN": "XLY", "SBUX": "XLY",
    "UBER": "XLY", "GMEU": "XLY", "AMC": "XLC", "DIS": "XLC", "GOOG": "XLC", "META": "XLC", "NFLX": "XLC", "RDDT": "XLC",
    "KO": "XLP", "MNST": "XLP", "COST": "XLP", "WMT": "XLP", "CVX": "XLE", "KMI": "XLE", "OXY": "XLE", "XOM": "XLE",
    "LMT": "XLI", "WM": "XLI", "ZIM": "XLI", "TLRY": "XLV", "VKTX": "XLV", "CTXR": "XLV",
}


def state_dir() -> Path:
    override = os.environ.get(ENV_STATE_DIR)
    return Path(override) if override else DEFAULT_STATE_DIR


def db_path() -> Path:
    override = os.environ.get(ENV_DB)
    return Path(override) if override else _config.ROOT / "var" / "watch.sqlite"


def log_path() -> Path:
    return db_path().with_name("watch-sweep.log")


def watchlist_path() -> Path:
    override = os.environ.get(ENV_WATCHLIST)
    return Path(override) if override else state_dir().parent / "watchlist.txt"


def levels_path() -> Path:
    return state_dir() / "watch_levels.json"


def board_path() -> Path:
    return state_dir() / "watch_board.json"


def hot_path() -> Path:
    return state_dir() / "watch_hot.json"
