"""Lane scF gap 13: `insiders` flags a value above $5B or above the market cap. It never drops the row. LONA case (live 2026-11-06: $27.2B buy)."""

import json

from ._sources_helpers import reply, sec_contact, text, unavailable  # noqa: F401  (sec_contact is a fixture)
from .conftest import R
from .test_insiders import BUY, FEED_FILING, GRANT, INDEX_FRI, TICKERS  # noqa: F401
from .test_quote import COOKIE, CRUMB, QUOTE, crumb_routes

SHARES_OLD = "<transactionShares><value>2000</value>"


def lona_routes(web, shares: int):
    tickers = text("company_tickers_acme.json").replace("ACME", "LONA")
    filing = text("form4_filing_buy.txt").replace("ACME", "LONA").replace(SHARES_OLD, f"<transactionShares><value>{shares}</value>")
    assert str(shares) in filing
    web.add(TICKERS, R(200, tickers))
    web.add(INDEX_FRI, R(200, text("form4_index_20261102.idx"), "text/plain"))
    web.add(BUY, R(200, filing, "text/plain"))
    web.add(GRANT, R(200, text("form4_filing_grant.txt"), "text/plain"))


def quote_reply(cap):
    return R(200, json.dumps({"quoteResponse": {"result": [{"symbol": "LONA", "marketCap": cap}]}}))


def test_lona_value_above_5b_is_flagged_not_dropped(web, run, sec_contact):
    lona_routes(web, 1_067_000_000)  # x $25.50 = $27.2B
    crumb_routes(web)
    web.add(QUOTE, quote_reply(300_000_000))
    code, out, _ = run("insiders", "--days", "2", "--code", "P")
    assert code == 0
    rows = out["data"]["rows"]
    big = next(r for r in rows if r["shares"] == 1_067_000_000)
    assert big["value_suspect"] is True and big["value"] > 27e9  # the value is kept as parsed
    assert "shares x $25.5000" in big["value_check"] and "1,067,000,000 shares" in big["value_check"] and "market cap $300,000,000" in big["value_check"]
    assert len(big["value_suspect_reasons"]) == 2  # above $5B and above the market cap
    assert out["data"]["valueSuspectCount"] == 1 and len(rows) == 2  # the other buy row stays, clean
    clean = next(r for r in rows if r is not big)
    assert clean["value_suspect"] is False and "value_check" not in clean
    assert any("value_suspect" in w for w in out["warnings"])


def test_value_above_market_cap_but_under_5b_is_flagged(web, run, sec_contact):
    lona_routes(web, 11_764_706)  # about $300M
    crumb_routes(web)
    web.add(QUOTE, quote_reply(120_000_000))
    _, out, _ = run("insiders", "--days", "2", "--code", "P")
    big = next(r for r in out["data"]["rows"] if r["shares"] == 11_764_706)
    assert big["value_suspect"] is True and len(big["value_suspect_reasons"]) == 1
    assert "above the market cap" in big["value_suspect_reasons"][0]


def test_value_below_market_cap_is_not_flagged(web, run, sec_contact):
    lona_routes(web, 11_764_706)
    crumb_routes(web)
    web.add(QUOTE, quote_reply(9_000_000_000))
    _, out, _ = run("insiders", "--days", "2", "--code", "P")
    assert out["data"]["valueSuspectCount"] == 0 and all(r["value_suspect"] is False for r in out["data"]["rows"])


def test_market_cap_lookup_failure_keeps_the_5b_rule_and_warns(web, run, sec_contact):
    lona_routes(web, 1_067_000_000)
    web.add(COOKIE, R(404, "", "text/plain"))
    web.add(CRUMB, unavailable())
    code, out, _ = run("insiders", "--days", "2", "--code", "P")
    assert code == 0
    big = next(r for r in out["data"]["rows"] if r["shares"] == 1_067_000_000)
    assert big["value_suspect"] is True and "market cap not available" in big["value_check"]
    assert any("market cap lookup failed" in w for w in out["warnings"])
