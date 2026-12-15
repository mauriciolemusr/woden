"""MSGFIX: a percent that rounds to zero prints "0.0%", never "-0.0%"; scan flags carry their % today. Offline."""
import pytest

from woden_data.commands import market_now
from woden_data.news import engine
from woden_data.pctfmt import pct_text
from woden_data.setups import rules

from test_v2_l8_rules import flags_of, mk


def test_pct_text():
    table = [
        (-0.04, 1, "0.0%"), (0.04, 1, "0.0%"), (-0.0, 1, "0.0%"), (0, 1, "0.0%"),
        (-0.06, 1, "-0.1%"), (-0.3, 1, "-0.3%"), (0.3, 1, "+0.3%"), (-0.001, 2, "0.00%"), (-0.0449, 2, "-0.04%"),
        (None, 1, "MISSING"), ("x", 1, "MISSING"),
    ]
    for value, places, want in table:
        assert pct_text(value, places) == want, (value, places)
    assert pct_text(2.34, 1, signed=False) == "2.3%"


def test_market_now_and_news_printers_use_the_helper():
    assert market_now._signed(-0.001) == "0.00%"
    assert market_now._signed(None) == "MISSING"
    line = engine.price_line({"price": 10.0, "pct": -0.04, "asOf": None}, None)
    assert "**0.0%** today" in line and "-0.0" not in line


def test_scan_flag_carries_day_move_text():
    closes = [200 - 0.25 * k + (1.2 if k % 2 else 0) for k in range(300)]
    closes[-1] = closes[-2] * 0.9996  # a -0.04% day: the incident shape (Arm "-0.0%")
    found, _ = flags_of(mk("DOWN", closes), ids={"A1"})
    assert found, "A1 must still fire on the test series"
    assert found[0]["dayMoveText"] == "0.0%"
    assert found[0]["dayMovePct"] == pytest.approx(-0.04, abs=0.005)


def test_scan_flag_day_move_text_has_a_sign_for_a_real_move():
    closes = [200 - 0.25 * k + (1.2 if k % 2 else 0) for k in range(300)]
    found, _ = flags_of(mk("DOWN", closes), ids={"A1"})
    assert found[0]["dayMoveText"] == pct_text((closes[-1] / closes[-2] - 1) * 100)
    assert found[0]["dayMoveText"][0] in "+-"
    assert rules.evaluate  # import guard
