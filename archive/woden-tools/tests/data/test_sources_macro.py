"""`macro`: live VIX, VIX9D, VIX3M (Yahoo; backup CBOE history) and 2y, 10y from the US Treasury."""

import json
from datetime import datetime, timezone

from woden_data.sources import cboe

from ._sources_helpers import CSV, cboe_redirect_host, cboe_routes, reply, text, unavailable  # noqa: F401  (a fixture is imported)
from .conftest import R

TREASURY = r"home\.treasury\.gov/.*/(\d{4})/all"
HEADER = "DATE,OPEN,HIGH,LOW,CLOSE\n"
COOKIE = r"fc\.yahoo\.com/"
CRUMB = r"query1\.finance\.yahoo\.com/v1/test/getcrumb"
QUOTE = r"query1\.finance\.yahoo\.com/v7/finance/quote"
FRIDAY_CLOSE = datetime(2026, 10, 9, 20, 15, tzinfo=timezone.utc)  # 16:15 New York
MONDAY_10_00 = 165600  # seconds after the fake clock start (Saturday 12:00 New York)
VIX9D_REDIRECT = "https://cdn-api.cboe.com/api/global/us_indices/daily_prices/VIX9D_History.csv"


def treasury(web, year="2026", name="treasury_2026.csv"):
    web.add(rf"home\.treasury\.gov/.*/{year}/all", reply(name))


def yahoo_crumb(web):
    web.add(COOKIE, R(404, "", "text/plain"))
    web.add(CRUMB, R(200, "FAKECRUMB1", "text/plain"))


def yahoo_vix(web, when=FRIDAY_CLOSE, state="CLOSED", vix=14.84, vix9d=13.9, vix3m=17.77, symbols=("^VIX", "^VIX9D", "^VIX3M")):
    """Scripted cookie, crumb and v7 quote replies for the three VIX indices."""
    yahoo_crumb(web)
    values = dict(zip(("^VIX", "^VIX9D", "^VIX3M"), (vix, vix9d, vix3m)))
    rows = [
        {"symbol": s, "regularMarketPrice": values[s], "regularMarketTime": int(when.timestamp()), "marketState": state,
         "regularMarketPreviousClose": values[s] + 1.0, "exchangeDataDelayedBy": 15}
        for s in symbols
    ]
    web.add(QUOTE, R(200, json.dumps({"quoteResponse": {"result": rows, "error": None}}), "application/json"))


def cboe_vix9d(web, close="13.5"):
    web.add(r"cdn\.cboe\.com/.*/VIX9D_History", R(307, "", "text/html", {"Location": VIX9D_REDIRECT}))
    web.add(r"cdn-api\.cboe\.com/.*/VIX9D_History", R(200, HEADER + f"10/09/2026,1,1,1,{close}\n", CSV))


def test_values_ratio_regime_and_treasury(web, run):
    yahoo_vix(web)
    treasury(web)
    code, out, err = run("macro")
    assert code == 0 and err is None and out["warnings"] == []
    data = out["data"]
    vix = data["vix"]
    assert (vix["close"], vix["date"], vix["source"], vix["basis"]) == (14.84, "2026-10-09", "yahoo_quote", "prior_close")
    assert vix["asOf"] == "2026-10-09T16:15:00-04:00" and "_close" not in vix and vix["previousClose"] == 15.84
    assert data["vix9d"]["close"] == 13.9 and data["vix3m"]["close"] == 17.77
    assert data["vixRegime"]["ratio"] == round(14.84 / 17.77, 2) == 0.84 and data["vixRegime"]["regime"] == "contango"
    assert data["vixRegime"]["ratio9dVix"] == round(13.9 / 14.84, 2) and data["vixRegime"]["basis"] == "prior_close"
    tre = data["treasury"]
    assert (tre["date"], tre["y2"], tre["y10"], tre["spread10y2y"]) == ("2026-10-09", 4.8, 5.24, 0.44)
    assert web.count("cdn.cboe.com") == 0  # the backup is not called when the primary works
    assert web.count("v7/finance/quote") == 1


def test_live_in_session_has_basis_live_and_asof(web, run, fake_clock):
    fake_clock.t = MONDAY_10_00  # Monday 2026-10-12 10:00 New York
    yahoo_vix(web, when=datetime(2026, 10, 12, 13, 50, tzinfo=timezone.utc), state="REGULAR", vix=28.18, vix9d=32.66, vix3m=25.55)
    treasury(web)
    code, out, _ = run("macro")
    assert code == 0 and out["warnings"] == []
    vix = out["data"]["vix"]
    assert (vix["close"], vix["basis"], vix["asOf"], vix["marketState"], vix["delayMinutes"]) == (28.18, "live", "2026-10-12T09:50:00-04:00", "REGULAR", 15)
    assert out["data"]["vixRegime"]["regime"] == "backwardation" and out["data"]["vixRegime"]["basis"] == "live"
    quote_calls = [c for c in web.calls if "v7/finance/quote" in c["url"]]
    assert [c["query"]["symbols"] for c in quote_calls] == ["^VIX,^VIX9D,^VIX3M"]


def test_a_stale_quote_in_session_fails_loud_with_exit_10(web, run, fake_clock):
    fake_clock.t = MONDAY_10_00
    yahoo_vix(web, when=datetime(2026, 10, 12, 13, 0, tzinfo=timezone.utc), state="REGULAR")  # 60 minutes old
    treasury(web)
    code, out, _ = run("macro")
    assert code == 10 and out["ok"] is False and out["error"] == "partial_data"
    assert "stale" in out["missing"][0]["reason"] and "60 min old" in out["missing"][0]["reason"]
    assert out["data"]["vix"]["basis"] == "prior_close" and out["data"]["treasury"]["y10"] == 5.24
    assert any("NOT live" in w for w in out["warnings"])


def test_the_same_old_quote_is_fine_when_the_market_is_closed(web, run):
    yahoo_vix(web, when=datetime(2026, 10, 9, 20, 15, tzinfo=timezone.utc))  # Saturday noon: market closed
    treasury(web)
    code, out, _ = run("macro")
    assert code == 0 and out["data"]["vix"]["basis"] == "prior_close"


def test_primary_down_uses_cboe_history_as_prior_close_when_the_market_is_closed(web, run, cboe_redirect_host):
    yahoo_crumb(web)
    web.add(QUOTE, unavailable())
    cboe_routes(web)
    cboe_vix9d(web)
    treasury(web)
    code, out, _ = run("macro")
    assert code == 0 and any("PRIMARY FAILED" in w and "cboe_vix_history" in w for w in out["warnings"])
    data = out["data"]
    assert (data["vix"]["close"], data["vix"]["source"], data["vix"]["basis"]) == (14.84, "cboe_vix_history", "prior_close")
    assert data["vix9d"]["close"] == 13.5 and data["vix3m"]["close"] == 17.77


def test_force_fallback_reads_cboe_without_calling_yahoo(web, run, cboe_redirect_host):
    """acc7 item 7: --force-fallback skips Yahoo on purpose and reads the CBOE files (prior close)."""
    cboe_routes(web)
    cboe_vix9d(web)
    treasury(web)
    code, out, _ = run("macro", "--force-fallback")
    assert code == 0 and out["ok"] is True and not out.get("missing")
    assert any(w.startswith("FORCED FALLBACK") and "cboe_vix_history" in w for w in out["warnings"])
    data = out["data"]
    assert (data["vix"]["close"], data["vix"]["source"], data["vix"]["basis"]) == (14.84, "cboe_vix_history", "prior_close")
    assert data["vix9d"]["close"] == 13.5 and data["vix3m"]["close"] == 17.77
    assert data["vixRegime"]["basis"] == "prior_close" and data["vixRegime"]["source"] == "cboe_vix_history"
    assert web.count(QUOTE) == 0 and web.count(CRUMB) == 0  # Yahoo was never called


def test_force_fallback_in_session_is_still_exit_0_and_never_says_live(web, run, cboe_redirect_host, fake_clock):
    fake_clock.t = MONDAY_10_00
    cboe_routes(web)
    cboe_vix9d(web)
    treasury(web)
    code, out, _ = run("macro", "--force-fallback")
    assert code == 0 and out["data"]["vix"]["basis"] == "prior_close"


def test_primary_down_in_session_fails_loud_even_with_the_backup(web, run, cboe_redirect_host, fake_clock):
    fake_clock.t = MONDAY_10_00
    yahoo_crumb(web)
    web.add(QUOTE, unavailable())
    cboe_routes(web)
    cboe_vix9d(web)
    treasury(web)
    code, out, _ = run("macro")
    assert code == 10 and out["ok"] is False and out["data"]["vix"]["basis"] == "prior_close"
    assert any("live VIX is unavailable in an open session" in m["reason"] for m in out["missing"])


def test_ratio_is_null_when_the_dates_differ(web, run, cboe_redirect_host):
    yahoo_crumb(web)
    web.add(QUOTE, unavailable())
    cboe_routes(web, vix3m=HEADER + "10/08/2026,1,1,1,18.0\n")
    cboe_vix9d(web)
    treasury(web)
    code, out, _ = run("macro")
    block = out["data"]["vixRegime"]
    assert code == 0 and block["ratio"] is None and block["regime"] is None
    assert (block["vixDate"], block["vix3mDate"]) == ("2026-10-09", "2026-10-08")
    assert any("VIX3M is dated 2026-10-08" in w for w in out["warnings"])


def test_old_values_warn_after_5_days(web, run, fake_clock):
    yahoo_vix(web)
    treasury(web)
    fake_clock.t = 7 * 86400  # 2026-10-17: the data is 8 days old
    _, out, _ = run("macro")
    assert sum("stale data" in w and "8 days old" in w for w in out["warnings"]) == 4  # VIX, VIX9D, VIX3M, treasury


def test_empty_new_year_file_falls_back_to_the_last_year(web, run, fake_clock):
    yahoo_vix(web)
    treasury(web, "2027", "treasury_empty.csv")
    treasury(web, "2026")
    fake_clock.t = 86 * 86400  # 2027-01-04
    code, out, _ = run("macro")
    assert code == 0 and out["data"]["treasury"]["date"] == "2026-10-09" and web.count("treasury.gov") == 2


def test_a_reply_without_all_three_symbols_is_a_primary_failure_and_bad_backup_files_are_exit_6(web, run, cboe_redirect_host):
    yahoo_vix(web, symbols=("^VIX",))  # ^VIX9D and ^VIX3M are missing: the shape is wrong
    cboe_routes(web, vix="DATE,PRICE\n10/09/2026,1\n", vix3m="nothing\n")
    web.add(r"cdn\.cboe\.com/.*/VIX9D_History", R(404, "", "text/plain"))
    web.add(TREASURY, R(200, "Name,Value\nx,1\n", CSV))
    code, out, err = run("macro")
    assert code == 6 and out is None and err["error"] == "source_error"


def test_the_last_row_is_found_in_any_file_order():
    shuffled = HEADER + "10/09/2026,1,1,1,14.0\n10/07/2026,1,1,1,99.0\n10/08/2026,1,1,1,98.0\n"
    assert cboe.last_close(shuffled, "VIX")[1] == 14.0
    assert cboe.last_close(text("vix.csv"), "VIX")[0].isoformat() == "2026-10-09"
