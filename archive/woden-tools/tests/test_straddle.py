"""Straddle snapshots: bracketing rule, ATM pick, arithmetic, list command, store. Offline."""

import json
import sqlite3
from datetime import date

import pytest

from conftest import ALL_FAKE_SECRETS, NO_CONTENT, ok
from woden_etrade import config, straddle
from woden_etrade.errors import ApiError

QUOTE_AAPL = r"/v1/market/quote/AAPL$"
QUOTE_MSFT = r"/v1/market/quote/MSFT$"
EXPIRE = r"/optionexpiredate$"
CHAIN = r"/optionchains$"
D = date.fromisoformat

EXPIRIES = [D("2026-10-16"), D("2026-10-23"), D("2026-10-30"), D("2026-11-20")]


def fx(name: str):
    return ok("straddle/" + name)


def scripted(live, quote="quote_aapl.json", chain="chain.json", expire="expirations.json"):
    live.add(QUOTE_AAPL, fx(quote))
    live.add(EXPIRE, fx(expire))
    live.add(CHAIN, fx(chain))
    return live


# ---- bracketing rule ----------------------------------------------------


def test_bmo_on_expiry_day_takes_that_expiry():
    assert straddle.pick_expiry(EXPIRIES, D("2026-10-23"), "BMO") == (D("2026-10-23"), D("2026-10-16"), "on_or_after")


def test_amc_on_expiry_day_takes_the_next_expiry():
    assert straddle.pick_expiry(EXPIRIES, D("2026-10-23"), "AMC") == (D("2026-10-30"), D("2026-10-23"), "after")


def test_unknown_time_follows_the_amc_rule():
    assert straddle.pick_expiry(EXPIRIES, D("2026-10-23"), "unknown")[0] == D("2026-10-30")


def test_weekend_earnings_date_takes_the_next_weekly():
    for time in ("BMO", "AMC", "unknown"):  # Saturday 2026-10-17
        expiry, previous, _ = straddle.pick_expiry(EXPIRIES, D("2026-10-17"), time)
        assert (expiry, previous) == (D("2026-10-23"), D("2026-10-16"))


def test_weekly_is_preferred_over_the_later_monthly():
    expiry, previous, _ = straddle.pick_expiry(EXPIRIES, D("2026-10-14"), "AMC")
    assert (expiry, previous) == (D("2026-10-16"), None)  # no earlier expiry in the list


def test_no_later_expiry_is_an_error():
    with pytest.raises(ApiError, match="after 2026-11-20"):
        straddle.pick_expiry(EXPIRIES, D("2026-11-20"), "AMC")
    with pytest.raises(ApiError, match="on or after 2026-11-21"):
        straddle.pick_expiry(EXPIRIES, D("2026-11-21"), "BMO")


# ---- ATM pick and arithmetic ----------------------------------------------


def test_atm_is_the_nearest_strike_and_a_tie_gives_the_lower():
    assert straddle.atm_strike([220.0, 225.0, 230.0], 226.0) == 225.0
    assert straddle.atm_strike([220.0, 225.0, 230.0], 227.5) == 225.0  # tie
    assert straddle.atm_strike([220.0, 225.0, 230.0], 400.0) == 230.0


def test_straddle_envelope_and_hand_computed_values(run, live):
    scripted(live)
    code, out, _ = run("straddle", "AAPL", "--earnings", "2026-10-16", "--time", "AMC")
    assert code == 0
    data = out["data"]
    # call mid (4.9+5.1)/2 = 5.0; put mid (4.4+4.6)/2 = 4.5; straddle 9.5; 9.5/230.1*100 = 4.13
    assert data["call"]["mid"] == 5.0 and data["put"]["mid"] == 4.5
    assert data["straddle"] == {
        "source": "etrade", "asOf": data["straddle"]["asOf"], "mid": 9.5, "ask": 9.7,
        "impliedMovePct": 4.13, "breakevenLow": 220.5, "breakevenHigh": 239.5,
    }
    assert data["atm"]["strike"] == 230.0
    assert (data["atm"]["strikeBelow"], data["atm"]["strikeAbove"]) == (225.0, 235.0)
    assert data["expiry"]["date"] == "2026-10-23" and data["expiry"]["rule"] == "after"
    assert data["expiry"]["previousExpiry"] == "2026-10-16" and data["expiry"]["daysAfterEarnings"] == 7
    assert data["earnings"]["date"] == "2026-10-16" and data["earnings"]["time"] == "AMC"
    assert data["underlying"]["price"] == 230.1 and data["underlying"]["asOf"] == "2026-10-12T10:00:00-04:00"
    assert data["call"]["iv"] == pytest.approx(0.3330) and data["put"]["delta"] == -0.5
    assert data["call"]["volume"] == 100 and data["call"]["openInterest"] == 500
    for block in ("underlying", "expiry", "atm", "call", "put", "straddle"):
        assert data[block]["source"] == "etrade" and data[block]["asOf"]
    assert out["warnings"] == []


def test_straddle_calls_only_read_endpoints_with_the_right_flags(run, live):
    scripted(live)
    run("straddle", "AAPL", "--earnings", "2026-10-16", "--time", "BMO")
    assert [c["method"] for c in live.calls] == ["GET"] * 3
    assert [c["path"].rsplit("/", 1)[-1] for c in live.calls] == ["AAPL", "optionexpiredate", "optionchains"]
    q = live.calls[-1]["query"]
    assert (q["expiryDay"], q["priceType"], q["includeWeekly"]) == ("16", "ALL", "true")  # BMO: Oct 16 holds it
    assert (q["strikePriceNear"], q["noOfStrikes"]) == ("230.1", str(config.STRADDLE_STRIKES))


def test_zero_bid_gives_null_mid_and_a_warning_never_zero(run, live):
    scripted(live, chain="chain_zero_bid.json")
    code, out, _ = run("straddle", "AAPL", "--earnings", "2026-10-16")
    data = out["data"]
    assert code == 0 and data["put"]["mid"] is None and data["put"]["bid"] == 0.0
    assert data["straddle"]["mid"] is None and data["straddle"]["impliedMovePct"] is None
    assert data["straddle"]["breakevenLow"] is None
    assert any("put: bid or ask is 0 or missing" in w for w in out["warnings"])


def test_wide_market_leg_gets_a_warning(run, live):
    scripted(live, chain="chain_wide.json")
    _, out, _ = run("straddle", "AAPL", "--earnings", "2026-10-16")
    # call bid 1.0 ask 2.0: mid 1.5, (2.0 - 1.0) / 1.5 = 0.67 > 0.25
    assert any(w.startswith("call: wide market") for w in out["warnings"])
    assert not any(w.startswith("put:") for w in out["warnings"])


def test_delayed_quote_warning_passes_through(run, live):
    scripted(live, quote="quote_aapl_delayed.json")
    _, out, _ = run("straddle", "AAPL", "--earnings", "2026-10-16")
    assert out["data"]["underlying"]["quoteStatus"] == "DELAYED"
    assert any("DELAYED" in w for w in out["warnings"])


def test_no_expiry_after_the_date_exits_with_a_clear_reason(run, live):
    scripted(live, expire="expirations_early.json")
    code, out, err = run("straddle", "AAPL", "--earnings", "2026-10-16", "--time", "AMC")
    assert code == config.EXIT_API_ERROR and out is None
    assert "no option expiry after 2026-10-16" in err["reason"]


def test_time_flag_is_checked(run, live):
    code, _, err = run("straddle", "AAPL", "--earnings", "2026-10-16", "--time", "noon")
    assert code == config.EXIT_USAGE and err["error"] == "usage"


# ---- the list command ---------------------------------------------------------


def test_plain_list_parses_comments_and_bad_lines():
    rows, warnings = straddle.parse_rows("# list\nAAPL 2026-10-16 BMO\n\nmsft 2026-10-20\nbad line\nNVDA 2026-13-40\n")
    assert [(r["symbol"], r["date"].isoformat(), r["time"]) for r in rows] == [
        ("AAPL", "2026-10-16", "BMO"), ("MSFT", "2026-10-20", "unknown"),
    ]
    assert len(warnings) == 2


def test_earnings_window_json_is_detected():
    body = {"ok": True, "command": "earnings-window",
            "data": {"rows": [{"symbol": "AAPL", "date": "2026-10-16", "time": "amc"},
                              {"symbol": "MSFT", "date": "2026-10-20", "time": None},
                              {"symbol": "X"}]}}
    rows, warnings = straddle.parse_rows(json.dumps(body))
    assert [(r["symbol"], r["time"]) for r in rows] == [("AAPL", "AMC"), ("MSFT", "unknown")]
    assert len(warnings) == 1


def test_days_filter_keeps_today_to_n_days_ahead_without_repeats():
    rows = [straddle._row(s, D(d), None) for s, d in
            [("A", "2026-10-11"), ("B", "2026-10-12"), ("C", "2026-10-26"), ("D", "2026-10-27"), ("C", "2026-10-26")]]
    kept = straddle.select_rows(rows, 14, today=D("2026-10-12"))
    assert [r["symbol"] for r in kept] == ["B", "C"]


def list_file(tmp_path, text):
    path = tmp_path / "list.txt"
    path.write_text(text, encoding="utf-8")
    return str(path)


def test_straddles_from_plain_list_prints_compact_rows(run, live, tmp_path):
    scripted(live)
    path = list_file(tmp_path, "AAPL 2026-10-16 AMC\nAAPL 2026-11-30 AMC\n")  # second is beyond --days
    code, out, _ = run("straddles", "--from-file", path)
    assert code == 0 and out["data"]["count"] == 1
    assert out["data"]["rows"][0] == {
        "symbol": "AAPL", "earnings": "2026-10-16", "time": "AMC", "expiry": "2026-10-23", "rule": "after",
        "underlying": 230.1, "strike": 230.0, "callMid": 5.0, "putMid": 4.5, "straddleMid": 9.5,
        "impliedMovePct": 4.13, "ivCall": pytest.approx(0.3330), "ivPut": pytest.approx(0.3530), "warnings": [],
    }
    assert out["data"]["requests"] == 3 and out["data"]["stored"] is None
    assert live.count(r"/optionchains$") == 1


def test_straddles_from_earnings_window_json(run, live, tmp_path):
    scripted(live)
    body = {"ok": True, "data": {"rows": [{"symbol": "AAPL", "date": "2026-10-16", "time": "bmo"}]}}
    code, out, _ = run("straddles", "--from-file", list_file(tmp_path, json.dumps(body)), "--days", "5")
    assert code == 0 and out["data"]["rows"][0]["rule"] == "on_or_after"
    assert out["data"]["rows"][0]["expiry"] == "2026-10-16"


def test_one_failing_symbol_gives_partial_and_the_others_still_print(run, live, tmp_path):
    scripted(live)
    live.add(QUOTE_MSFT, NO_CONTENT)  # E*TRADE has no quote for MSFT
    path = list_file(tmp_path, "MSFT 2026-10-16 AMC\nAAPL 2026-10-16 AMC\n")
    code, out, _ = run("straddles", "--from-file", path)
    assert code == config.EXIT_PARTIAL and out["ok"] is False and out["complete"] is False
    assert out["missing"] == ["MSFT"]
    assert [r["symbol"] for r in out["data"]["rows"]] == ["AAPL"]
    assert out["data"]["failed"] == [{"symbol": "MSFT", "reason": "MSFT: E*TRADE returned no quote"}]


def test_store_appends_rows_to_sqlite_without_account_data(run, live, tmp_path):
    scripted(live)
    path = list_file(tmp_path, "AAPL 2026-10-16 AMC\n")
    db = tmp_path / "snap" / "s.sqlite"
    for _ in range(2):  # append only: a second run adds a second row
        code, out, _ = run("straddles", "--from-file", path, "--store", "--db", str(db))
        assert code == 0 and out["data"]["stored"] == {"path": str(db), "rows": 1}
    conn = sqlite3.connect(db)
    try:
        rows = conn.execute(
            "select symbol, earnings_date, expiry, strike, underlying, straddle_mid, implied_move_pct, "
            "iv_call, iv_put, taken_at, json from straddle_snapshots"
        ).fetchall()
    finally:
        conn.close()
    assert len(rows) == 2
    symbol, earnings, expiry, strike, price, mid, pct, iv_call, _, taken_at, blob = rows[0]
    assert (symbol, earnings, expiry, strike, price, mid, pct) == (
        "AAPL", "2026-10-16", "2026-10-23", 230.0, 230.1, 9.5, 4.13)
    assert iv_call == pytest.approx(0.3330) and taken_at.startswith("2026-10-12")
    assert json.loads(blob)["straddle"]["mid"] == 9.5
    everything = blob + str(rows)
    for secret in ALL_FAKE_SECRETS:
        assert secret not in everything
    assert "accountId" not in everything and "accountIdKey" not in everything


def test_db_needs_store_and_missing_file_is_a_usage_error(run, live, tmp_path):
    code, _, err = run("straddles", "--from-file", str(tmp_path / "x.txt"), "--db", "a.sqlite")
    assert code == config.EXIT_USAGE and "--db needs --store" in err["reason"]
    code, _, err = run("straddles", "--from-file", str(tmp_path / "nope.txt"))
    assert code == config.EXIT_USAGE and err["error"] == "usage"
