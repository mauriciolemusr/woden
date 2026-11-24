"""v2-L1: 50-symbol quotes with asOf/session, alerts, lookup, chain snapshot, bridge renew."""

import json
import sqlite3

import pytest

from woden_data import etrade_bridge
from woden_etrade import clock, errors, http
from conftest import R, text

QUOTE = r"/v1/market/quote/"
EPOCH = 1_760_000_000


def body(obj):
    return R(200, json.dumps(obj), "application/json")


def quote_reply(call):
    syms = call["path"].rsplit("/", 1)[1].split(",")
    data = [{"quoteStatus": "INDICATIVE_REALTIME", "Product": {"symbol": s, "securityType": "EQ"},
             "All": {"timeOfLastTrade": clock.now().timestamp() - 90}} for s in syms]
    return body({"QuoteResponse": {"QuoteData": data}})


def test_quotes_50_per_call_with_asof_session_and_no_noise(run, live):
    live.add(QUOTE, quote_reply)
    code, out, _ = run("quotes", *[f"S{i:02d}" for i in range(51)])
    calls = [c for c in live.calls if "/market/quote/" in c["path"]]
    assert code == 0 and [len(c["path"].rsplit("/", 1)[1].split(",")) for c in calls] == [50, 1]
    assert calls[0]["query"]["overrideSymbolCount"] == "true" and "overrideSymbolCount" not in calls[1]["query"]
    row = out["data"]["quotes"][0]
    assert row["ageSec"] == 90 and row["session"] == "regular" and row["live"] is True
    assert row["asOf"].endswith("-05:00") and row["source"] == "E*TRADE quote"
    assert out["warnings"] == []  # INDICATIVE_REALTIME in market hours is not a warning


def test_quote_without_trade_time_says_missing_and_detail_flag(run, live):
    item = {"quoteStatus": "REALTIME", "Product": {"symbol": "AAA", "securityType": "EQ"}}
    live.add(QUOTE, body({"QuoteResponse": {"QuoteData": item}}))
    code, out, _ = run("quotes", "AAA", "--detail", "INTRADAY")
    row = out["data"]["quotes"][0]
    assert code == 0 and row["asOf"] == "MISSING" and row["ageSec"] == "MISSING"
    assert live.calls[-1]["query"]["detailFlag"] == "INTRADAY"
    assert run("quotes", "AAA", "--detail", "NOPE")[0] == 2


ALERT_LIST = {"AlertsResponse": {"Alert": [
    {"id": 7, "createTime": EPOCH, "subject": "Executed: Buy 1 GME", "status": "UNREAD"}]}}
ALERT_ONE = {"AlertDetailsResponse": {"id": 7, "createTime": EPOCH, "subject": "s", "msgText":
             "<style>p{x:y}</style>.a { color: red; }<p>Order filled &amp; done</p><p>Qty: 1</p>"}}


def test_alerts_list_and_read_are_get_only(run, live):
    live.add(r"/v1/user/alerts$", body(ALERT_LIST))
    live.add(r"/v1/user/alerts/7$", body(ALERT_ONE))
    code, out, _ = run("alerts", "--unread", "--count", "5")
    assert code == 0 and out["data"]["alerts"][0]["subject"] == "Executed: Buy 1 GME"
    assert live.calls[-1]["query"]["status"] == "UNREAD" and live.calls[-1]["query"]["count"] == "5"
    code, out, _ = run("alert", "7")
    assert code == 0 and out["data"]["text"] == "Order filled & done\nQty: 1"
    assert "READ" in out["warnings"][0]
    for method in ("DELETE", "POST", "PUT"):
        with pytest.raises(errors.ApiError):
            http.check_allowed(method, "/v1/user/alerts/7")


def test_lookup(run, live):
    live.add(r"/v1/market/lookup/", body({"LookupResponse": {"Data": {"symbol": "GME", "description": "GAMESTOP"}}}))
    code, out, _ = run("lookup", "gamestop")
    assert code == 0 and out["data"]["matches"][0]["symbol"] == "GME"
    assert run("lookup", "bad/name")[0] == 2


def leg(strike, side, oi, vol):
    return {"optionType": side, "strikePrice": strike, "bid": 1.0, "ask": 1.2, "lastPrice": 1.1, "volume": vol,
            "openInterest": oi, "osiKey": f"AAA--261127{side[0]}{int(strike * 1000):08d}",
            "OptionGreeks": {"iv": 0.5, "delta": 0.4}}


CHAIN = {"OptionChainResponse": {"nearPrice": 10.0, "quoteType": "CLOSING", "timeStamp": EPOCH, "OptionPair": [
    {"Call": leg(10, "CALL", 100, 5), "Put": leg(10, "PUT", 200, 7)}]}}


def test_chain_snapshot_stores_one_row_per_contract_per_day(run, live, tmp_path):
    db = tmp_path / "chain.sqlite"
    live.add(r"/optionexpiredate$", body({"OptionExpireDateResponse": {"ExpirationDate": [
        {"year": 2026, "month": 11, "day": 27, "expiryType": "WEEKLY"}]}}))
    live.add(r"/optionchains$", body(CHAIN))
    args = ["chain-snapshot", "AAA", "--db", str(db)]
    for _ in range(2):  # a second run on the same day replaces, never doubles
        code, out, _ = run(*args)
        assert code == 0 and out["data"]["rowsStored"] == 2
    sym = out["data"]["symbols"][0]
    assert sym["totalOpenInterest"] == 300 and sym["totalVolume"] == 12 and sym["source"] == "E*TRADE optionchains"
    rows = sqlite3.connect(db).execute("select side, open_interest, snap_date from chain_snapshots order by side").fetchall()
    assert rows == [("CALL", 100, "2026-10-12"), ("PUT", 200, "2026-10-12")]
    assert run("chain-snapshot", "AAA", "--no-store")[1]["data"]["file"] is None


def test_chain_snapshot_failed_symbol_is_partial(run, live, tmp_path):
    live.add(r"/optionexpiredate$", body({"OptionExpireDateResponse": {"ExpirationDate": []}}))
    code, out, _ = run("chain-snapshot", "ZZZ", "--db", str(tmp_path / "c.sqlite"))
    assert code == 10 and out["missing"] == ["ZZZ"]


def test_bridge_renews_idle_token_and_reports_down_when_dead(live, fake_clock):
    live.add(r"/oauth/renew_access_token$", text("renewed.txt"))
    fake_clock.t += 115 * 60  # idle past 110 minutes
    assert etrade_bridge._stored_state() == "IDLE_RISK"
    assert etrade_bridge.token_state() == "ACTIVE" and etrade_bridge.etrade_line() == "etrade: RENEWED"
    assert etrade_bridge.token_state() == "ACTIVE" and etrade_bridge.etrade_line() == "etrade: OK"
    fake_clock.t += 24 * 3600  # past the midnight expiry
    calls = len(live.calls)
    assert etrade_bridge.token_state() == "DEAD" and len(live.calls) == calls  # no network for a dead token
    assert etrade_bridge.etrade_line().startswith("etrade: DOWN (token expired")


def test_bridge_failed_renew_keeps_idle_state_and_says_why(live, fake_clock):
    live.add(r"/oauth/renew_access_token$", R(400, "oauth_problem=token_rejected", "text/html"))
    fake_clock.t += 115 * 60
    assert etrade_bridge.token_state() == "IDLE_RISK"
    assert etrade_bridge.etrade_line().startswith("etrade: DOWN (")
