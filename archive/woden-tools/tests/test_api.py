"""Commands end to end through cli.main with scripted replies."""

import json
import pathlib
import re

from woden_etrade import api, cli, output
from woden_etrade.http import as_list

from conftest import NO_CONTENT, R, err_json, html, ok

SRC = pathlib.Path(__file__).parents[1] / "src"
BALANCE = r"/v1/accounts/FAKEKEY_ONE/balance$"
PORTFOLIO = r"/v1/accounts/FAKEKEY_ONE/portfolio$"
TRANSACTIONS = r"/v1/accounts/FAKEKEY_ONE/transactions$"
QUOTE = r"/v1/market/quote/"


def test_as_list_normalizes_collapsed_arrays():
    assert as_list(None) == []
    assert as_list({"a": 1}) == [{"a": 1}]
    assert as_list([{"a": 1}, {"a": 2}]) == [{"a": 1}, {"a": 2}]


def test_accounts_masks_ids_and_removes_keys_even_for_one_account(run, live):
    live.routes.clear()
    live.add(r"/v1/accounts/list$", ok("accounts_one.json"))  # collapsed shape
    code, out, _ = run("accounts")
    assert code == 0 and out["ok"] is True and out["command"] == "accounts"
    assert out["data"][0]["accountId"] == "****6789"
    assert out["asOf"].endswith("-05:00")  # hD: Central Time (CDT in October) and out["warnings"] == []
    dumped = json.dumps(out)
    assert "accountIdKey" not in dumped and "FAKEKEY" not in dumped and "123456789" not in dumped


def test_account_must_match_exactly_one_account(run, live):
    code, out, err = run("balance", "--account", "0000")
    assert (code, out, err["error"]) == (2, None, "usage")
    code, _, err = run("balance", "--account", "12")
    assert code == 2
    live.routes.clear()
    live.add(r"/v1/accounts/list$", ok("accounts_dup.json"))  # two accounts end in 6789
    code, _, err = run("balance", "--account", "6789")
    assert code == 2 and "more than one" in err["reason"]


def test_balance_has_buying_power_and_never_invents_zero(run, live):
    live.add(BALANCE, ok("balance.json"))
    code, out, _ = run("balance", "--account", "6789")
    data = out["data"]
    assert code == 0 and data["cashBuyingPower"] == 1000.00
    assert (data["optionLevel"], data["accountMode"]) == ("LEVEL_2", "MARGIN")
    assert data["accountId"] == "****6789" and data["totalAccountValue"] == 25000.5
    call = live.calls[-1]
    assert call["query"] == {"instType": "BROKERAGE", "realTimeNAV": "true"}
    live.routes.pop()
    live.add(BALANCE, ok("balance_sparse.json"))
    code, out, _ = run("balance", "--account", "6789")
    data = out["data"]
    assert code == 0 and data["cashBuyingPower"] is None and data["optionLevel"] is None
    assert data["accountMode"] is None and data["marginBuyingPower"] == 0
    assert len(out["warnings"]) == 3


def test_portfolio_follows_pages_and_keeps_greeks(run, live):
    live.add(PORTFOLIO, ok("portfolio_p1.json"), ok("portfolio_p2.json"))
    code, out, _ = run("portfolio", "--account", "6789")
    assert code == 0 and out["data"]["positionCount"] == 3 and out["data"]["pages"] == 2
    assert out["data"]["positions"][0]["Complete"]["delta"] == 0.5
    assert out["data"]["totals"] == {"totalMarketValue": 1234.5}
    first, second = [c for c in live.calls if c["path"].endswith("/portfolio")]
    assert first["query"] == {
        "view": "COMPLETE", "totalsRequired": "true", "count": "50", "pageNumber": "1",
    }
    assert second["query"]["pageNumber"] == "2"
    assert "sortOrder" not in first["query"]
    assert "FAKEKEY" not in json.dumps(out)  # account key inside lotsDetails URL is masked


def test_portfolio_failed_page_prints_no_data(run, live):
    live.add(PORTFOLIO, ok("portfolio_p1.json"), err_json(500, "err_100.json"))
    code, out, err = run("portfolio", "--account", "6789")
    assert code == 5 and out is None and err["ok"] is False


def test_quotes_split_into_batches_of_50(run, live):
    def reply(call):
        symbols = call["path"].rsplit("/", 1)[1].split(",")
        data = [{"quoteStatus": "REALTIME", "Product": {"symbol": s, "securityType": "EQ"}}
                for s in symbols]
        return R(200, json.dumps({"QuoteResponse": {"QuoteData": data}}), "application/json")

    live.add(QUOTE, reply)
    symbols = [f"S{i:02d}" for i in range(51)]
    code, out, _ = run("quotes", *symbols)
    assert code == 0 and out["data"]["returned"] == 51 and out["data"]["delayed"] is False
    quote_calls = [c for c in live.calls if "/market/quote/" in c["path"]]
    assert [len(c["path"].rsplit("/", 1)[1].split(",")) for c in quote_calls] == [50, 1]
    assert quote_calls[1]["query"] == {"detailFlag": "ALL", "requireEarningsDate": "true"}


def test_option_symbol_keeps_literal_colons_in_the_path(run, live):
    item = {"quoteStatus": "REALTIME", "Product": {
        "symbol": "AAPL", "securityType": "OPTN", "callPut": "CALL", "expiryYear": 2026,
        "expiryMonth": 10, "expiryDay": 16, "strikePrice": 230.0}}
    live.add(QUOTE, R(200, json.dumps({"QuoteResponse": {"QuoteData": item}}), "application/json"))
    code, out, _ = run("quotes", "AAPL:2026:10:16:CALL:230")
    assert code == 0 and out["data"]["returned"] == 1
    assert "/AAPL:2026:10:16:CALL:230?" in live.calls[-1]["raw_url"]
    assert "%3A" not in live.calls[-1]["raw_url"]


def test_delayed_quote_sets_flag_and_warning(run, live):
    live.add(QUOTE, ok("quotes_delayed.json"))
    code, out, _ = run("quotes", "AAPL")
    assert code == 0 and out["data"]["delayed"] is True
    assert out["data"]["quotes"][0]["delayed"] is True
    assert out["data"]["quotes"][0]["quoteStatus"] == "DELAYED"
    assert any("DELAYED" in w for w in out["warnings"])


def test_missing_symbol_gives_partial_envelope_on_stdout(run, live):
    live.add(QUOTE, ok("quotes_missing.json"))
    code, out, err = run("quotes", "AAPL", "ZZZZ")
    assert code == 10 and err is None
    assert out["ok"] is False and out["complete"] is False and out["missing"] == ["ZZZZ"]
    assert out["data"]["returned"] == 1 and out["error"] == "partial_data"
    assert any("ZZZZ" in w for w in out["warnings"])


def test_expirations_ask_for_weeklies_and_handle_one_date(run, live):
    live.add(r"/optionexpiredate$", ok("expirations.json"))
    code, out, _ = run("expirations", "aapl")
    assert code == 0 and out["data"]["symbol"] == "AAPL"
    assert [e["date"] for e in out["data"]["expirations"]][0] == "2026-10-16"
    assert live.calls[-1]["query"] == {"symbol": "AAPL", "expiryType": "ALL"}
    live.routes.pop()
    live.add(r"/optionexpiredate$", ok("expirations_one.json"))  # collapsed shape
    assert len(run("expirations", "AAPL")[1]["data"]["expirations"]) == 1


def test_chains_use_fixed_flags_and_report_pairs(run, live):
    live.add(r"/optionchains$", ok("chains.json"))
    code, out, _ = run("chains", "AAPL", "--expiry", "2026-10-16")
    assert code == 0 and out["data"]["pairsReturned"] == 2
    assert out["data"]["pairs"][0]["Call"]["OptionGreeks"]["iv"] == 0.3145
    assert live.calls[-1]["query"] == {
        "symbol": "AAPL", "expiryYear": "2026", "expiryMonth": "10", "expiryDay": "16",
        "priceType": "ALL", "includeWeekly": "true", "skipAdjusted": "true",
        "chainType": "CALLPUT",
    }
    live.routes.pop()
    live.add(r"/optionchains$", ok("chains_one.json"))  # collapsed: one pair
    code, out, _ = run(
        "chains", "AAPL", "--expiry", "2026-10-16", "--strike-near", "230", "--strikes", "4",
        "--type", "CALL",
    )
    assert out["data"]["pairsReturned"] == 1 and isinstance(out["data"]["pairs"], list)
    query = live.calls[-1]["query"]
    assert (query["strikePriceNear"], query["noOfStrikes"], query["chainType"]) == ("230", "4", "CALL")


def test_transactions_follow_marker_and_send_mmddyyyy(run, live):
    live.add(TRANSACTIONS, ok("transactions_p1.json"), ok("transactions_p2.json"))
    code, out, _ = run(
        "transactions", "--account", "6789", "--start", "2026-01-01", "--end", "2026-10-09"
    )
    assert code == 0 and out["data"]["transactionCount"] == 3 and out["data"]["pages"] == 2
    assert out["data"]["truncated"] is False
    first, second = [c for c in live.calls if c["path"].endswith("/transactions")]
    assert first["query"] == {"count": "50", "startDate": "01012026", "endDate": "10092026"}
    assert second["query"]["marker"] == "MARK1" and "sortOrder" not in second["query"]
    assert "FAKEKEY" not in json.dumps(out) and "next" not in out["data"]


def test_transactions_failed_page_prints_no_data(run, live):
    live.add(TRANSACTIONS, ok("transactions_p1.json"), html(400, "oauth_callback_rejected.html"))
    code, out, err = run("transactions", "--account", "6789")
    assert code == 6 and out is None and err["ok"] is False


def test_transactions_204_is_empty_on_page_1_but_a_failure_later(run, live):
    live.add(TRANSACTIONS, NO_CONTENT)
    code, out, _ = run("transactions", "--account", "6789")
    assert code == 0 and out["data"]["transactionCount"] == 0 and out["warnings"] == []
    live.routes.pop()
    live.add(TRANSACTIONS, ok("transactions_p1.json"), NO_CONTENT)
    code, out, err = run("transactions", "--account", "6789")
    assert (code, out, err["error"]) == (6, None, "api_error")


def test_transactions_max_stops_early(run, live):
    live.add(TRANSACTIONS, ok("transactions_p1.json"), ok("transactions_p2.json"))
    code, out, _ = run("transactions", "--account", "6789", "--max", "1")
    assert code == 0 and out["data"]["transactionCount"] == 1 and out["data"]["truncated"] is True
    assert sum(1 for c in live.calls if c["path"].endswith("/transactions")) == 1
    assert out["warnings"]


def test_masking_is_recursive():
    output.register_accounts([{"accountId": "123456789", "accountIdKey": "KEYZ"}])
    nested = {
        "a": [{"b": {"accountId": 12345678, "accountIdKey": "KEYZ", "x": 1}}],
        "url": "https://api.etrade.com/v1/accounts/KEYZ/portfolio/9",
        "list": "https://api.etrade.com/v1/accounts/list",
        "text": "acct 123456789 key KEYZ",
    }
    masked = output.mask(nested)
    assert masked["a"][0]["b"] == {"accountId": "****5678", "x": 1}
    assert masked["url"] == "https://api.etrade.com/v1/accounts/***/portfolio/9"
    assert masked["list"].endswith("/accounts/list")
    assert masked["text"] == "acct ****6789 key ***"


def test_help_works_for_every_command_without_a_secret(capsys, monkeypatch):
    import keyring

    def forbidden(*a):
        raise AssertionError("help must not read the keyring")

    monkeypatch.setattr(keyring, "get_password", forbidden)
    commands = ["accounts", "balance", "portfolio", "quotes", "expirations", "chains",
                "transactions", "renew", "status"]
    for command in commands:
        assert cli.main([command, "--help"]) == 0
        assert command in capsys.readouterr().out
    assert cli.main(["--help"]) == 0


def test_usage_errors_are_json_on_stderr_with_exit_2(run):
    for argv in (("chains", "AAPL"), ("chains", "AAPL", "--expiry", "soon"), ("nope",),
                 ("transactions", "--account", "6789", "--start", "2026-02-01", "--end", "2026-01-01")):
        code, out, err = run(*argv)
        assert code == 2 and out is None and err["error"] == "usage"


# Modules that may name orders, previews and cancels. Every other module must not.
ORDER_MODULES = {"orders.py", "previews.py", "http.py", "cli.py", "config.py", "gate.py", "work_order.py"}


def test_modules_outside_the_order_code_have_no_order_words():
    """woden_data and every woden_etrade module except the order modules stay free of the words."""
    pattern = re.compile("order|preview|cancel", re.I)
    hits = [
        f"{path.relative_to(SRC)}:{n}"
        for path in SRC.rglob("*.py")
        if not (path.parent.name == "woden_etrade" and path.name in ORDER_MODULES)
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if pattern.search(line)
    ]
    assert hits == []
    assert api  # module imported
