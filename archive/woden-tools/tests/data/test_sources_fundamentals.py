"""`fundamentals`: SEC company facts, TTM arithmetic, debt parts, not-applicable cases."""

import json
import re
from datetime import date

from woden_data.sources import sec

from ._sources_helpers import js, reply, sec_contact  # noqa: F401  (sec_contact is a fixture)
from .conftest import R

TICKERS = r"www\.sec\.gov/files/company_tickers\.json"
FACTS = r"data\.sec\.gov/api/xbrl/companyfacts/CIK"
QUOTE = r"query1\.finance\.yahoo\.com/v7/finance/quote"
YAHOO_QUOTE_TIME = 1791576000  # 2026-10-09 20:00 UTC


def yahoo_web(web, forward_pe=12.5, symbol="ACME"):
    web.add(r"fc\.yahoo\.com/", R(404, "", "text/plain"))
    web.add(r"query1\.finance\.yahoo\.com/v1/test/getcrumb", R(200, "FAKECRUMB1", "text/plain"))
    row = {"symbol": symbol, "regularMarketTime": YAHOO_QUOTE_TIME}
    if forward_pe is not None:
        row["forwardPE"] = forward_pe
    web.add(QUOTE, R(200, json.dumps({"quoteResponse": {"error": None, "result": [row]}})))


def sec_calls(web):
    return [c for c in web.calls if c["host"].endswith("sec.gov")]


def row(end, val, form="10-Q", filed=None, accn="a", start=None):
    return {"start": start, "end": end, "val": val, "accn": accn, "form": form, "filed": filed or end}


def facts_reply(gaap=None, ifrs=None, dei=None, unit="USD", name="Test Co"):
    def block(node, u):
        return {n: {"units": {u: rows}} for n, rows in node.items()}

    body = {"cik": 1, "entityName": name, "facts": {}}
    if gaap is not None:
        body["facts"]["us-gaap"] = block(gaap, "USD")
    if ifrs is not None:
        body["facts"]["ifrs-full"] = block(ifrs, unit)
    if dei is not None:
        body["facts"]["dei"] = block(dei, "shares")
    return R(200, json.dumps(body))


def sec_web(web, facts="sec_facts_acme.json", forward_pe=12.5):
    yahoo_web(web, forward_pe)
    web.add(TICKERS, reply("sec_tickers.json"))
    web.add(FACTS + "0001234567", reply("sec_facts_acme.json"))
    web.add(FACTS + "0002345678", reply("sec_facts_nodebt.json"))
    web.add(FACTS + "0003456789", reply("sec_facts_nogaap.json"))
    web.add(FACTS + "0007654321", R(404, "{}"))


def test_no_contact_is_a_config_error_and_sends_nothing(web, run):
    sec_web(web)
    code, out, err = run("fundamentals", "ACME")
    assert code == 9 and out is None and err["error"] == "config" and web.calls == []


def test_values_with_their_filings(web, run, sec_contact):
    sec_web(web)
    code, out, err = run("fundamentals", "acme")
    assert code == 0 and err is None
    data = out["data"]
    assert data["applicable"] is True and data["cik"] == 1234567 and data["source"] == "sec_companyfacts"
    assert data["cash"] == {
        "value": 500, "unit": "USD", "periodEnd": "2026-06-30", "filed": "2026-08-05", "form": "10-Q",
        "accession": "0001234567-26-000030", "concept": "us-gaap:CashAndCashEquivalentsAtCarryingValue",
        "source": "sec_companyfacts", "asOf": "2026-06-30", "stale": False, "periodMismatch": False,
    }
    debt = data["debt"]
    assert debt["value"] == 330  # 300 noncurrent + 20 current + 10 short-term borrowings
    assert [p["concept"] for p in debt["parts"]] == [
        "us-gaap:LongTermDebtNoncurrent", "us-gaap:LongTermDebtCurrent", "us-gaap:ShortTermBorrowings"]
    assert debt["periodEnd"] == "2026-06-30"
    assert any("CommercialPaper" in w and "2026-03-31" in w for w in out["warnings"])  # other period end: not added
    shares = data["sharesOutstanding"]
    assert (shares["value"], shares["unit"], shares["periodEnd"], shares["concept"]) == (
        12345678, "shares", "2026-07-31", "dei:EntityCommonStockSharesOutstanding")
    assert data["asOf"] == "2026-08-05" and data["cache"]["facts"]["hit"] is False
    ua = [c["headers"]["User-Agent"] for c in sec_calls(web)]
    assert all("tester@woden.local" in a for a in ua) and len(ua) == 2
    assert data["forwardPe"] == {
        "value": 12.5, "unit": "ratio", "source": "yahoo_quote", "asOf": "2026-10-09", "stale": False}


def test_revenue_ttm_is_fy_plus_ytd_minus_year_ago_ytd(web, run, sec_contact):
    sec_web(web)
    _, out, _ = run("fundamentals", "ACME")
    rev = out["data"]["revenueTtm"]
    assert rev["value"] == 1000 + 540 - 480 == 1060  # hand computed
    assert rev["basis"] == "TTM" and rev["periodEnd"] == "2026-06-30" and rev["form"] == "10-Q"
    assert rev["periods"]["fy"] == {"start": "2025-01-01", "end": "2025-12-31", "value": 1000, "accession": "0001234567-26-000010"}
    assert rev["periods"]["ytd"]["value"] == 540 and rev["periods"]["priorYtd"]["value"] == 480


def test_net_income_and_free_cash_flow_are_ttm_arithmetic(web, run, sec_contact):
    sec_web(web)
    _, out, _ = run("fundamentals", "ACME")
    data = out["data"]
    assert data["netIncomeTtm"]["value"] == 100 + 70 - 50 == 120 and data["netIncomeTtm"]["concept"] == "us-gaap:NetIncomeLoss"
    assert data["operatingCashFlowTtm"]["value"] == 300 + 200 - 120 == 380
    assert data["capexTtm"]["value"] == 60 + 40 - 30 == 70 and data["capexTtm"]["basis"] == "TTM"
    fcf = data["freeCashFlowTtm"]
    assert fcf["value"] == 380 - 70 == 310 and fcf["formula"] == "operatingCashFlowTtm - capexTtm"
    assert fcf["periodEnd"] == "2026-06-30" and fcf["source"] == "sec_companyfacts" and fcf["basis"] == "TTM"
    assert fcf["concept"].startswith("us-gaap:NetCashProvidedByUsedInOperatingActivities - us-gaap:PaymentsToAcquire")
    assert not any(w.startswith(("netIncomeTtm", "operatingCashFlowTtm", "capexTtm", "freeCashFlowTtm")) for w in out["warnings"])


def test_free_cash_flow_is_null_when_capex_is_missing_or_periods_differ():
    base = {"periodEnd": "2026-06-30", "basis": "TTM", "value": 10, "filed": "2026-08-05", "form": "10-Q",
            "accession": "a", "concept": "c"}
    w: list[str] = []
    assert sec.build_free_cash_flow(base, None, w) is None and "NOT free cash flow" in w[0]
    assert sec.build_free_cash_flow(None, base, w) is None
    assert sec.build_free_cash_flow(base, {**base, "basis": "FY"}, w) is None and "different periods" in w[-1]
    assert sec.build_free_cash_flow(base, {**base, "value": 4}, w)["value"] == 6


def test_revenue_falls_back_to_the_last_year_when_the_ttm_cannot_be_built():
    def row(start, end, val, form):
        return {"start": start, "end": end, "val": val, "accn": "a", "form": form, "filed": end}

    year = row("2025-01-01", "2025-12-31", 1000, "10-K")
    ytd = row("2026-01-01", "2026-06-30", 540, "10-Q")
    warnings: list[str] = []
    got = sec.build_revenue({"Revenues": [year, ytd]}, warnings)  # no year-ago YTD value
    assert (got["value"], got["basis"]) == (1000, "FY") and "year-ago" in warnings[0]
    assert sec.build_revenue({"Revenues": [ytd]}, []) is None  # no fiscal year at all: null
    assert sec.build_revenue({"Revenues": [year]}, [])["basis"] == "FY"  # the annual report is the latest


def test_missing_debt_is_null_with_a_warning_and_concepts_fall_back(web, run, sec_contact):
    sec_web(web)
    code, out, _ = run("fundamentals", "NODEBT")
    data = out["data"]
    assert code == 0 and data["debt"] is None  # never 0
    assert any(w.startswith("debt:") for w in out["warnings"])
    assert data["cash"]["concept"].endswith("CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents")
    assert any(w.startswith("cash: the value includes restricted cash") for w in out["warnings"])
    assert data["revenueTtm"]["concept"] == "us-gaap:Revenues" and data["revenueTtm"]["basis"] == "FY"


def test_funds_and_unknown_symbols_are_not_applicable(web, run, sec_contact):
    sec_web(web)
    for symbol, reason in (
        ("FUNDX", "no SEC company facts (fund or not an SEC operating company)"),  # facts reply is HTTP 404
        ("NOGAAP", "no SEC company facts (fund or not an SEC operating company)"),  # no us-gaap block
        ("YSAG", "symbol is not in the SEC ticker file"),
    ):
        code, out, _ = run("fundamentals", symbol)
        data = out["data"]
        assert code == 0 and data["applicable"] is False and data["reason"].startswith(reason)
        assert [data[k] for k in ("cash", "debt", "sharesOutstanding", "revenueTtm")] == [None] * 4


def test_cache_ttl_ticker_file_7_days_facts_1_day(web, run, sec_contact, fake_clock):
    sec_web(web)
    run("fundamentals", "ACME")
    _, out, _ = run("fundamentals", "ACME")
    assert len(sec_calls(web)) == 2 and out["data"]["cache"]["tickers"]["hit"] and out["data"]["cache"]["facts"]["hit"]
    fake_clock.t = 2 * 86400  # facts are older than 1 day, the ticker file is not older than 7 days
    _, out, _ = run("fundamentals", "ACME")
    assert len(sec_calls(web)) == 3 and sec_calls(web)[-1]["url"].endswith("CIK0001234567.json")
    assert out["data"]["cache"]["tickers"]["hit"] and not out["data"]["cache"]["facts"]["hit"]
    assert any("stale" in w for w in out["warnings"]) is False  # the 2026-08-05 filing is 67 days old


def test_stale_filing_warns_after_200_days(web, run, sec_contact, fake_clock):
    sec_web(web)
    fake_clock.t = 200 * 86400  # 2027-04-28: the 2026-08-05 filings are 266 days old
    _, out, _ = run("fundamentals", "ACME")
    sec_stale = [w for w in out["warnings"] if "stale data" in w and "forwardPe" not in w]
    assert len(sec_stale) == 8  # 4 old fields + net income, OCF, capex, FCF
    assert out["data"]["cash"]["stale"] is True and out["data"]["forwardPe"]["stale"] is True
    values, warnings = sec.extract(
        {"usGaap": {}, "dei": {}}, date(2026, 10, 10))
    assert set(values.values()) == {None} and len(warnings) == 8


def test_a_changed_facts_shape_is_exit_6(web, run, sec_contact):
    web.add(TICKERS, reply("sec_tickers.json"))
    web.add(FACTS, R(200, json.dumps({"cik": 1234567, "data": []})))
    code, out, err = run("fundamentals", "ACME")
    assert code == 6 and out is None and "different shape" in err["reason"]
    assert js("sec_facts_acme.json")["facts"]  # the fixture itself keeps the real shape


def test_the_current_concept_wins_over_a_stale_one_for_cash_and_revenue():
    def point(end, val):
        return {"start": None, "end": end, "val": val, "accn": "a", "form": "10-Q", "filed": end}

    def year(start, end, val):
        return {"start": start, "end": end, "val": val, "accn": "a", "form": "10-K", "filed": end}

    cash_old, cash_new = sec.CASH
    gaap = {
        cash_old: [point("2022-12-31", 1)],  # first in the list, but years old
        cash_new: [point("2026-06-30", 2)],
        "RevenueFromContractWithCustomerExcludingAssessedTax": [year("2021-01-01", "2021-12-31", 10)],
        "Revenues": [year("2025-01-01", "2025-12-31", 20)],
        "SalesRevenueNet": [year("2025-01-01", "2025-12-31", 30)],  # same end as Revenues: the earlier name wins
    }
    warnings: list[str] = []
    assert sec.pick_cash(gaap, warnings)["concept"] == f"us-gaap:{cash_new}"
    revenue = sec.build_revenue(gaap, warnings)
    assert (revenue["concept"], revenue["value"]) == ("us-gaap:Revenues", 20)
    gaap[cash_new] = [point("2022-12-31", 2)]  # equal period end: the earlier name in CASH wins
    assert sec.pick_cash(gaap, warnings)["concept"] == f"us-gaap:{cash_old}"


def test_debt_without_any_part_for_the_anchor_is_null_with_a_warning(monkeypatch):
    entry = {"start": None, "end": "2026-06-30", "val": 5, "accn": "a", "form": "10-Q", "filed": "2026-08-05"}
    monkeypatch.setattr(sec, "_at", lambda entries, end: None)
    warnings: list[str] = []
    assert sec.build_debt({"LongTermDebt": [entry]}, warnings) is None
    assert any("no concept has a value" in w for w in warnings)


# ---- T7: forward P/E, predecessor CIK, same period, foreign filers ------------------------


def test_forward_pe_is_null_with_a_reason_when_yahoo_has_none_or_fails(web, run, sec_contact):
    sec_web(web, forward_pe=None)
    code, out, _ = run("fundamentals", "ACME")
    assert code == 0 and out["data"]["forwardPe"] is None
    assert any(w.startswith("forwardPe: Yahoo has no forward P/E") for w in out["warnings"])


def test_a_yahoo_failure_keeps_the_sec_values(web, run, sec_contact):
    sec_web(web)
    web.routes.insert(0, (re.compile(QUOTE), [R(503, "down", "text/plain")]))  # the first matching route wins
    code, out, _ = run("fundamentals", "ACME")
    assert code == 0 and out["data"]["forwardPe"] is None and out["data"]["cash"]["value"] == 500
    assert any(w.startswith("forwardPe: Yahoo quote failed") for w in out["warnings"])


def test_a_successor_registrant_joins_the_facts_of_its_predecessor_cik(web, run, sec_contact):
    sec_web(web)
    new = {  # the new holding company: only the latest 10-Q (year to date and the year before)
        "Revenues": [row("2026-09-30", 900, start="2026-01-01", filed="2026-11-02", accn="N-1"),
                     row("2025-09-30", 800, start="2025-01-01", filed="2026-11-02", accn="N-1")],
        "CashAndCashEquivalentsAtCarryingValue": [row("2026-09-30", 50, filed="2026-11-02", accn="N-1")],
        "LongTermDebtAndCapitalLeaseObligations": [row("2026-09-30", 300, filed="2026-11-02", accn="N-1")],
        "DebtCurrent": [row("2026-09-30", 20, filed="2026-11-02", accn="N-1")],
    }
    old = {  # the old company: the fiscal year
        "Revenues": [row("2025-12-31", 1100, "10-K", "2026-02-20", "O-1", start="2025-01-01")],
        "CashAndCashEquivalentsAtCarryingValue": [row("2025-12-31", 40, "10-K", "2026-02-20", "O-1")],
    }
    shares = {"EntityCommonStockSharesOutstanding": [row("2026-10-20", 7, filed="2026-11-02", accn="N-1")]}
    web.add(FACTS + "0002115436", facts_reply(new, dei=shares))
    web.add(FACTS + "0000034088", facts_reply(old))
    code, out, _ = run("fundamentals", "XOMX")
    data = out["data"]
    assert code == 0 and data["predecessorCiks"] == [34088] and data["cik"] == 2115436
    assert data["revenueTtm"]["value"] == 1100 + 900 - 800 and data["revenueTtm"]["basis"] == "TTM"
    assert data["cash"]["value"] == 50 and data["debt"]["value"] == 320 and data["sharesOutstanding"]["value"] == 7
    assert data["debt"]["concept"] == "us-gaap:LongTermDebtAndCapitalLeaseObligations+us-gaap:DebtCurrent"
    assert data["cash"]["periodMismatch"] is False and data["debt"]["periodMismatch"] is False
    assert any("predecessor CIK 34088" in w for w in out["warnings"])


def test_a_filer_with_no_annual_report_warns_to_add_a_predecessor():
    gaap = {"Revenues": [row("2026-09-30", 900, start="2026-01-01")]}
    _, warnings = sec.extract({"usGaap": gaap, "dei": {}}, date(2026, 11, 6))
    assert any("PREDECESSOR_CIKS" in w for w in warnings)


def test_cash_and_debt_keep_their_own_period_end_and_flag_a_mismatch():
    """acc7 item 3: a fresh field is never back-dated to match a stale one (MNST: cash 9/30/2026, debt tag 3/31/2025)."""
    debt = {"LongTermDebt": [row("2026-06-30", 100)]}
    cash = "CashAndCashEquivalentsAtCarryingValue"
    both = {**debt, cash: [row("2026-06-30", 7), row("2026-09-30", 9)]}  # cash is newer than debt: it keeps 9/30
    values, warnings = sec.extract({"usGaap": both, "dei": {}}, date(2026, 11, 6))
    assert (values["cash"]["value"], values["cash"]["periodEnd"]) == (9, "2026-09-30")
    assert (values["debt"]["value"], values["debt"]["periodEnd"]) == (100, "2026-06-30")
    for field in ("cash", "debt"):
        assert values[field]["periodMismatch"] is True
        assert values[field]["periodEnds"] == {"cash": "2026-09-30", "debt": "2026-06-30"}
    assert any("periodMismatch: true" in w and "debt value is the older" in w for w in warnings)
    assert not any("to match" in w for w in warnings)
    same = {**debt, cash: [row("2026-06-30", 7)]}  # same period end: no flag
    values, warnings = sec.extract({"usGaap": same, "dei": {}}, date(2026, 11, 6))
    assert values["cash"]["periodMismatch"] is False and values["debt"]["periodMismatch"] is False
    newer_debt = {"LongTermDebt": [row("2026-06-30", 100), row("2026-09-30", 120)], cash: [row("2026-06-30", 7)]}
    values, warnings = sec.extract({"usGaap": newer_debt, "dei": {}}, date(2026, 11, 6))  # debt is newer: debt keeps 9/30
    assert (values["debt"]["value"], values["debt"]["periodEnd"], values["debt"]["periodMismatch"]) == (120, "2026-09-30", True)
    assert (values["cash"]["value"], values["cash"]["periodEnd"]) == (7, "2026-06-30")
    assert any("cash value is the older" in w for w in warnings)


def test_mnst_shape_stale_debt_tag_does_not_pull_cash_back_546_days():
    mnst = {"LongTermDebt": [row("2025-03-31", 0)],
            "CashAndCashEquivalentsAtCarryingValue": [row("2025-03-31", 1903), row("2026-09-30", 2148, filed="2026-11-06")]}
    values, _ = sec.extract({"usGaap": mnst, "dei": {}}, date(2026, 11, 6))
    assert (values["cash"]["value"], values["cash"]["periodEnd"]) == (2148, "2026-09-30")
    assert values["cash"]["periodMismatch"] is True and values["cash"]["periodEnds"]["debt"] == "2025-03-31"


def test_a_foreign_filer_reads_its_annual_ifrs_facts_only(web, run, sec_contact):
    sec_web(web)
    year = dict(start="2025-01-01")
    ifrs = {
        "Revenue": [row("2025-12-31", 5000, "20-F", "2026-02-20", "F-1", **year), row("2026-06-30", 2000, "6-K", "2026-08-01", "F-2", start="2026-01-01")],
        "CashAndCashEquivalents": [row("2025-12-31", 700, "20-F", "2026-02-20", "F-1"), row("2026-06-30", 650, "6-K", "2026-08-01", "F-2")],
        "Borrowings": [row("2025-12-31", 1500, "20-F", "2026-02-20", "F-1")],
        "ProfitLossAttributableToOwnersOfParent": [row("2025-12-31", 400, "20-F", "2026-02-20", "F-1", **year)],
    }
    web.add(FACTS + "0005678901", facts_reply(ifrs=ifrs))
    code, out, _ = run("fundamentals", "IFRSCO")
    data = out["data"]
    assert code == 0 and data["applicable"] is True and data["taxonomy"] == "ifrs-full"
    assert (data["revenueTtm"]["value"], data["revenueTtm"]["basis"], data["revenueTtm"]["unit"]) == (5000, "FY", "USD")
    assert data["revenueTtm"]["concept"] == "ifrs-full:Revenue" and data["revenueTtm"]["form"] == "20-F"
    assert (data["cash"]["value"], data["cash"]["accession"]) == (700, "F-1")  # the 6-K quarter is not used
    assert data["debt"]["value"] == 1500 and data["cash"]["periodMismatch"] is False
    assert data["netIncomeTtm"]["value"] == 400 and data["sharesOutstanding"] is None
    assert any(w.startswith("foreign filer (IFRS") for w in out["warnings"])


def test_a_foreign_filer_without_usable_facts_is_not_applicable(web, run, sec_contact):
    sec_web(web)
    web.add(FACTS + "0005678902", facts_reply(ifrs={"Assets": [row("2025-12-31", 1, "20-F")]}))
    code, out, _ = run("fundamentals", "IFRSNONE")
    data = out["data"]
    assert code == 0 and data["applicable"] is False and data["reason"].startswith("foreign filer (20-F / 40-F, IFRS)")
    assert data["cash"] is None and data["forwardPe"] is None
