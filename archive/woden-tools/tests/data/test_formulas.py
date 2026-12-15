"""Formula tests against known series. Each fails if the smoothing method changes."""

import pytest

from woden_data import indicators as ind


def test_sma_known_series():
    # mean of each 3-value window of 1..6
    assert ind.sma([1, 2, 3, 4, 5, 6], 3) == [None, None, 2, 3, 4, 5]
    assert ind.sma([1, 2], 3) == [None, None]  # not enough bars: None, never 0


# Closes and 10-day EMA from the StockCharts ChartSchool "Moving Averages" table
# (seed = SMA of the first 10 closes = 22.22, then k = 2/11).
SC_CLOSES = [
    22.27, 22.19, 22.08, 22.17, 22.18, 22.13, 22.23, 22.43, 22.24, 22.29, 22.15, 22.39, 22.38,
    22.61, 23.36, 24.05, 23.75, 23.83, 23.95, 23.63, 23.82, 23.87, 23.65, 23.19, 23.10, 23.33,
    22.68, 23.10, 22.40, 22.17,
]
SC_EMA10 = [22.22, 22.21, 22.24, 22.27, 22.33, 22.52, 22.80, 22.97, 23.13, 23.28, 23.34, 23.43,
            23.51, 23.53, 23.47, 23.40, 23.39, 23.26, 23.23, 23.08, 22.92]


def test_ema_seed_is_sma_and_k_is_2_over_n_plus_1():
    out = ind.ema(SC_CLOSES, 10)
    assert out[:9] == [None] * 9
    assert out[9] == pytest.approx(22.221, abs=1e-9)  # mean of the first 10 closes
    assert [round(v, 2) for v in out[9:]] == SC_EMA10
    # by hand: 22.15 * (2/11) + 22.221 * (9/11) = 22.2090...
    assert out[10] == pytest.approx(22.15 * 2 / 11 + 22.221 * 9 / 11)


# Hand-worked RSI, period 3. closes 10,11,10,12,13,12 -> changes +1,-1,+2,+1,-1.
# first avg gain = 3/3 = 1, first avg loss = 1/3 -> RS 3 -> RSI 75 (index 3).
# next +1: avg gain (1*2+1)/3 = 1, avg loss (1/3*2+0)/3 = 0.2222 -> RS 4.5 -> 81.8182.
# next -1: avg gain (1*2+0)/3 = 0.6667, avg loss (0.2222*2+1)/3 = 0.4815 -> RSI 58.0645.
# A plain 3-bar average would give 75 at the last index, so this fails on a wrong smoothing.
def test_rsi_wilder_hand_series():
    out = ind.rsi([10, 11, 10, 12, 13, 12], 3)
    assert out[:3] == [None] * 3
    assert out[3] == pytest.approx(75.0)
    assert out[4] == pytest.approx(81.8182, abs=1e-4)
    assert out[5] == pytest.approx(58.0645, abs=1e-4)
    assert ind.rsi([1, 2, 3, 4, 5], 3)[-1] == 100.0  # no loss
    assert ind.rsi([5, 5, 5, 5, 5], 3)[-1] == 50.0  # no change
    assert ind.rsi([1, 2, 3], 14) == [None] * 3  # not enough bars


# StockCharts ChartSchool RSI table, 14 periods. The published values (70.53, 66.32, ...)
# agree with the exact Wilder values below within 0.1.
SC_RSI_CLOSES = [
    44.34, 44.09, 44.15, 43.61, 44.33, 44.83, 45.10, 45.42, 45.84, 46.08, 45.89, 46.03, 45.61,
    46.28, 46.28, 46.00, 46.03, 46.41, 46.22, 45.64, 46.21, 46.25, 45.71, 46.45, 45.78, 45.35,
    44.03, 44.18, 44.22, 44.57, 43.42, 42.66, 43.13,
]
SC_RSI = [70.53, 66.32, 66.55, 69.41, 66.36, 57.97, 62.93, 63.26, 56.06, 62.38, 54.71, 50.42,
          39.99, 41.46, 41.87, 45.46, 37.30, 33.08, 37.77]


def test_rsi_14_matches_published_table():
    out = ind.rsi(SC_RSI_CLOSES, 14)
    assert out[:14] == [None] * 14
    got = out[14:]
    assert len(got) == len(SC_RSI)
    for value, published in zip(got, SC_RSI):
        assert value == pytest.approx(published, abs=0.1)
    assert got[0] == pytest.approx(70.46, abs=0.01)  # exact first value


# MACD with periods 3, 5, 3 on 12 closes. By hand, first values:
# EMA3 at index 2 = 11, index 3 = 11, index 4 = 13*0.5 + 11*0.5 = 12; EMA5 at index 4 =
# (10+11+12+11+13)/5 = 11.4; line[4] = 0.6. Signal seed (index 6) = mean(line[4..6]) = 0.60741.
def test_macd_line_signal_histogram():
    closes = [10, 11, 12, 11, 13, 14, 13, 15, 16, 15, 17, 18]
    line, signal, hist = ind.macd(closes, 3, 5, 3)
    assert line[:4] == [None] * 4
    assert line[4] == pytest.approx(0.6)
    assert line[5:] == pytest.approx(
        [0.733333, 0.488889, 0.659259, 0.772840, 0.515226, 0.676818, 0.784545], abs=1e-6
    )
    assert signal[:6] == [None] * 6
    assert signal[6] == pytest.approx(0.607407, abs=1e-6)
    assert signal[7:] == pytest.approx([0.633333, 0.703086, 0.609156, 0.642987, 0.713766], abs=1e-6)
    assert hist[6] == pytest.approx(0.488889 - 0.607407, abs=1e-6)
    assert hist[-1] == pytest.approx(0.070779, abs=1e-6)


# ATR period 3. TR = 1, 1.5, 1.5, 1, 1.5, 1. First ATR = (1+1.5+1.5)/3 = 1.3333.
# Then (1.3333*2+1)/3 = 1.2222, (1.2222*2+1.5)/3 = 1.3148, (1.3148*2+1)/3 = 1.2099.
# A plain 3-bar mean of the last TR values would give 1.1667 at the end.
def test_atr_wilder():
    highs = [10, 11, 12, 11.5, 12.5, 13]
    lows = [9, 9.5, 10.5, 10.5, 11, 12]
    closes = [9.5, 10.5, 11.5, 11, 12, 12.5]
    out = ind.atr(highs, lows, closes, 3)
    assert out[:2] == [None, None]
    assert out[2:] == pytest.approx([1.33333, 1.22222, 1.31481, 1.20988], abs=1e-4)


# 2,4,4,4,5,5,7,9: mean 5, population standard deviation 2 (the sample one is 2.138).
def test_bollinger_uses_population_standard_deviation():
    upper, middle, lower = ind.bollinger([2, 4, 4, 4, 5, 5, 7, 9], 8, 2)
    assert (upper[-1], middle[-1], lower[-1]) == (9.0, 5.0, 1.0)
    assert upper[:7] == [None] * 7
    assert ind.percent_b(7.0, 9.0, 1.0) == pytest.approx(0.75)
    assert ind.percent_b(7.0, 5.0, 5.0) is None


def test_volume_ratio_uses_the_20_sessions_before_the_last():
    volumes = [100.0] * 20 + [300.0]
    assert ind.volume_ratio(volumes, 20) == (300.0, 100.0, 3.0)
    assert ind.volume_ratio([1.0] * 20, 20) == (None, None, None)  # needs 21 values
    assert ind.volume_ratio([None] + [100.0] * 20, 20)[2] is None  # a gap in the window


def test_high_low_52w_window_and_ties():
    dates = ["2025-01-02", "2025-06-02", "2025-10-01", "2026-01-05", "2026-01-06"]
    highs = [50.0, 20.0, 30.0, 25.0, 30.0]
    lows = [1.0, 10.0, 12.0, 11.0, 12.0]
    # window = dates after 2025-01-06 (365 days before the last date): the 2025-01-02 bar is out
    out = ind.high_low_52w(dates, highs, lows)
    assert out == {"high": 30.0, "highDate": "2026-01-06", "low": 10.0, "lowDate": "2025-06-02"}
    assert ind.high_low_52w([], [], [])["high"] is None


def test_swings_need_5_lower_bars_each_side():
    highs = [1, 2, 3, 4, 5, 9, 5, 4, 3, 2, 1, 2, 3]
    lows = [h - 0.5 for h in highs]
    pivot_highs, pivot_lows = ind.swings(highs, lows, 5)
    assert pivot_highs == [5]
    assert pivot_lows == []
    assert ind.swings(highs[:10], lows[:10], 5) == ([], [])  # last 5 bars cannot confirm a pivot


def test_levels_merge_within_one_percent_and_split_around_close():
    # pivot highs at index 5 (110), 17 (110.5) and 29 (130); pivot lows at 11 (90) and 23 (90.4)
    highs = [100.0] * 36
    lows = [95.0] * 36
    for i, v in ((5, 110.0), (17, 110.5), (29, 130.0)):
        highs[i] = v
    for i, v in ((11, 90.0), (23, 90.4)):
        lows[i] = v
    dates = [f"d{i:02d}" for i in range(36)]
    out = ind.levels(dates, highs, lows, close=100.0, window=5, lookback=120)
    assert [(lv["price"], lv["touches"], lv["date"]) for lv in out["resistance"]] == [
        (pytest.approx(110.25), 2, "d17"),
        (130.0, 1, "d29"),
    ]
    assert [(lv["price"], lv["touches"]) for lv in out["support"]] == [(pytest.approx(90.2), 2)]


def test_trend_labels_and_cross_dates():
    assert ind.trend(110, 105, 100)["label"] == "uptrend"
    assert ind.trend(90, 95, 100)["label"] == "downtrend"
    assert ind.trend(98, 105, 100)["label"] == "mixed"
    unknown = ind.trend(100, 99, None)
    assert unknown["label"] == "unknown" and unknown["aboveSma200"] is None
    dates = ["a", "b", "c", "d", "e", "f"]
    fast = [None, 1, 3, 3, 1, 1]
    slow = [None, 2, 2, 2, 2, 2]
    # fast goes above slow on c (golden), then below on e (death)
    assert ind.last_cross(dates, fast, slow) == {"type": "death", "date": "e"}
    assert ind.last_cross(dates[:4], fast[:4], slow[:4]) == {"type": "golden", "date": "c"}
    assert ind.last_cross(dates[:2], fast[:2], slow[:2]) == {"type": None, "date": None}


def test_breakout_needs_new_high_and_1_5x_volume():
    highs = [10.0] * 20 + [12.0]
    closes = [10.0] * 20 + [11.0]
    base = [1000.0] * 20
    hit = ind.breakout(highs, closes, base + [1600.0])
    assert hit == {"flag": True, "close": 11.0, "high20": 10.0, "volumeRatio": 1.6}
    assert ind.breakout(highs, closes, base + [1500.0])["flag"] is False  # ratio must be above 1.5
    assert ind.breakout(highs, [10.0] * 20 + [10.0], base + [2000.0])["flag"] is False  # no new high
    assert ind.breakout(highs[:10], closes[:10], base[:10])["flag"] is None  # too few bars
