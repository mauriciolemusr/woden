"""v2 lane L10: pure math of the call builder (levels, size, option contract, 2-year line). Offline, no clock, no network."""

import datetime as dt

import pytest

from woden_data.call import history, levels, sizing
from woden_data.call import options as opt

TODAY = dt.date(2026, 11, 23)


def tech(atr=2.0, support=(), resistance=()):
    return {"atr14": atr, "levels": {"support": [{"price": p} for p in support], "resistance": [{"price": p} for p in resistance]}}


def test_levels_long_skip_levels_inside_the_noise():
    # price 100, ATR 2: a cut needs 1.0+ below (99.5 is too close), a target needs 2.0+ above (101 is too close)
    p = levels.propose("call", 100.0, tech(2.0, support=[99.5, 95.0], resistance=[101.0, 106.0, 110.0]))
    assert p["cut"]["price"] == 95.0
    assert [t["price"] for t in p["targets"]] == [106.0, 110.0]
    assert p["entry"]["lo"] == 99.0 and p["entry"]["hi"] == 100.0


def test_levels_short_mirror_and_atr_fallback_is_labelled():
    p = levels.propose("put", 100.0, tech(2.0, support=[], resistance=[104.0]))
    assert p["cut"]["price"] == 104.0  # a cut above the entry for a put
    assert p["targets"][0]["price"] == 96.0 and "ATR fallback" in p["targets"][0]["source"]
    assert levels.wrong_side("put", 100.0, 98.0, [101.0])  # cut below and target above are the wrong side for a put


def test_levels_file_wins_for_cut_and_target(tmp_path):
    f = tmp_path / "watch_levels.json"
    f.write_text('{"asOf":"2026-11-23","source":"woden-data chart","symbols":{"GME":{"cut":24.5,"target":31.0}}}')
    block = levels.read_levels_file(f, "GME")
    p = levels.propose("buy", 27.0, tech(1.0, support=[26.0], resistance=[29.0]), block)
    assert (p["cut"]["price"], p["targets"][0]["price"]) == (24.5, 31.0)
    assert levels.read_levels_file(tmp_path / "none.json", "GME") is None


def test_size_growth_loss_at_cut_and_cash_cap():
    s = sizing.share_size("growth", 100.0, 95.0, 5000.0, 3841.0)
    assert s["qty"] == 15 and s["lossAtCut"] == 75.0 and s["binding"] == "loss at the cut level"  # 1.5% of 5000 = 75; 75 / 5 = 15
    c = sizing.share_size("growth", 100.0, 95.0, 5000.0, 600.0)
    assert c["qty"] == 3 and c["binding"] == "settled cash less cushion"  # (600 - 250) / 100
    assert sizing.share_size("growth", 100.0, None, 5000.0, 3000.0)["qty"] is None  # no cut level, no guess


def test_size_safe_is_one_third_of_the_ten_percent_position():
    assert sizing.share_size("safe", 50.0, 45.0, 5000.0, 4000.0)["qty"] == 3  # 5000 * 10% / 3 = 166.67 / 50


def test_size_option_guide_room_and_cut_loss():
    ok = sizing.option_size(2.0, 0.9, 5000.0, 400.0)
    assert (ok["contracts"], ok["premium"], ok["lossAtCut"]) == (1, 200.0, 110.0)  # guide 250: 1 contract
    big = sizing.option_size(40.0, None, 5000.0, 400.0)
    assert big["contracts"] == 0 and "over the 5% guide" in big["note"] and big["binding"] == "bucket budget"  # $4,000 > a third of 5000
    room = sizing.option_size(3.0, None, 5000.0, 200.0)  # $300 premium: over the 5% guide, inside the third, over the 20% option room
    assert room["contracts"] == 1 and "option room" in room["note"]
    assert any("cut level" in x for x in room["notChecked"])
    assert sizing.option_size(None, None, 5000.0, 400.0)["contracts"] is None


def chain_expiry():
    def leg(strike, bid, ask, delta, iv=0.5):
        return {"strikePrice": strike, "bid": bid, "ask": ask, "openInterest": 120, "OptionGreeks": {"delta": delta, "iv": iv}}

    pairs = [{"Call": leg(k, b, a, d), "Put": leg(k, b / 2, a / 2, d - 1)} for k, b, a, d in
             [(95, 6.0, 6.4, 0.72), (100, 3.0, 3.4, 0.52), (105, 1.2, 1.4, 0.32)]]
    return [{"date": "2026-12-24", "quoteType": "REALTIME", "timeStamp": 1795467601, "pairs": pairs}]


def test_option_pick_nearest_delta_and_woden_override():
    rows = opt.rows_of(chain_expiry(), "CALL", TODAY)
    chosen, near, why = opt.pick(rows)
    assert chosen["strike"] == 100 and len(near) == 2 and "delta" in why  # |0.52 - 0.45| beats |0.32 - 0.45|
    assert (chosen["mid"], chosen["spreadUsd"], chosen["dte"]) == (3.2, 40.0, 31)
    assert opt.pick(rows, strike=105.0)[0]["strike"] == 105
    assert opt.pick(rows, strike=77.0)[0] is None


def test_option_details_breakeven_iv_and_model_values():
    row = opt.rows_of(chain_expiry(), "CALL", TODAY)[0 + 1]  # strike 100, mid 3.2
    d = opt.details(row, 100.0, 20, 0.30, 110.0, 92.0, TODAY)
    assert d["breakeven"] == 103.2 and d["breakevenMovePct"] == 3.2
    assert "IV 50.0% vs 30.0% realized" in d["ivVsRealized"]
    assert d["modelValueAtTarget"] > row["mid"] > d["modelValueAtCut"] > 0  # a call gains at the target and loses at the cut
    put = opt.rows_of(chain_expiry(), "PUT", TODAY)[1]
    dp = opt.details(put, 100.0, 20, None, 90.0, 108.0, TODAY)
    assert dp["modelValueAtTarget"] > dp["modelValueAtCut"] > 0  # a put gains when the stock falls to the target


def rows_of_bars(n=300, step=0.5):
    out, day, price = [], dt.date(2025, 1, 1), 100.0
    for i in range(n):
        price += step if i % 7 else -step * 2  # a drift up with dips
        out.append({"date": (day + dt.timedelta(days=i)).isoformat(), "open": price, "high": price + 1, "low": price - 1, "close": price, "volume": 1})
    return out


def test_two_year_line_counts_cases_and_says_not_checked_when_short():
    line = history.two_year_line(rows_of_bars(), True, 14)
    assert line["cases"] > 20 and 0 <= line["madeMoneyPct"] <= 100 and "last 2 years" in line["text"] and "overlap" in line["text"]
    assert history.two_year_line(rows_of_bars(40), True, 14)["text"].startswith("not checked")
    assert history.realized_vol([100.0] * 10) is None
    assert history.realized_vol([100 + (i % 2) for i in range(30)]) > 0
