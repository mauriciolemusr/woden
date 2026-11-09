"""Lane scF gap 8: `short-interest` (FINRA Reg SHO daily + FINRA bi-monthly short interest + Finviz short float). Offline."""

from datetime import date

import pytest

from woden_data.commands import short_interest
from woden_data.errors import SourceError
from woden_data.sources import finra, finviz_short

from .conftest import R

REGSHO_9 = "CNMSshvol20261009"
REGSHO_8 = "CNMSshvol20261008"
SI_0930 = "shrt20260930"
SCREENER = r"finviz\.com/screener\.ashx"

REGSHO = (
    "Date|Symbol|ShortVolume|ShortExemptVolume|TotalVolume|Market\n"
    "20261009|GME|540000.5|100|1000000|B,Q,N\n"
    "20261009|XNDU|600000|0|1000000|Q\n"
    "20261009|BF/B|597100|598|1000000|B,Q,N\n"
    "20261009|XNDU|1|0|1|N\n"  # a second venue line of the same symbol is summed
    "20261009\n"  # trailer
)
SI_HEADER = (
    '"accountingYearMonthNumber"|"symbolCode"|"issueName"|"issuerServicesGroupExchangeCode"|"marketClassCode"|'
    '"currentShortPositionQuantity"|"previousShortPositionQuantity"|"stockSplitFlag"|"averageDailyVolumeQuantity"|'
    '"daysToCoverQuantity"|"revisionFlag"|"changePercent"|"changePreviousNumber"|"settlementDate"\n'
)


def si_line(sym, name, cur, prev, adv, dtc, chg):
    return f'"20260930"|"{sym}"|"{name}"|"A"|"NYSE"|"{cur}"|"{prev}"||"{adv}"|"{dtc}"||"{chg}"|"0"|"2026-09-30"\n'


SI = (
    SI_HEADER
    + si_line("GME", "GameStop Corp", 17_000_000, 16_000_000, 4_250_000, "4.00", "6.25")
    + si_line("XNDU", "Xanadu Quantum", 8_000_000, 6_000_000, 90_000, "1.00", "33.3")
    + si_line("BFB", "Brown-Forman Class B", 12_000_000, 11_000_000, 1_040_000, "11.53", "9.09")
    + si_line("HIDTC", "High DTC Inc", 5_000_000, 5_000_000, 250_000, "20.00", "0.0")
    + si_line("LOWADV", "Thin Inc", 5_000_000, 5_000_000, 1_000, "999.99", "0.0")
)


def fv_cell(column, value):
    return f'<div class="fv-table_cell" data-column-id="{column}" role="gridcell">{value}</div>'


def fv_row(sym, name, si_pct, ratio, float_text, price="12.50", sector="Technology"):
    cells = fv_cell("ticker", f"<span>{sym}</span>") + fv_cell("company", name) + fv_cell("sector", sector) + fv_cell("price", price)
    cells += fv_cell("sharesFloat", float_text) + fv_cell("shortInterestShare", si_pct) + fv_cell("shortInterestRatio", ratio)
    return f'<div class="fv-table_row" data-row-key="{sym}" role="row">{cells}</div>'


def fv_page(rows, total):
    return f'<html><body><div id="screener-total">{total} Total</div><div class="fv-table_body">{"".join(rows)}</div></body></html>'


def finviz_pages(web, rows=None):
    rows = rows or [fv_row("XNDU", "Xanadu Quantum", "155.13%", "1.68", "5.15M"), fv_row("GME", "GameStop Corp", "11.40%", "4.10", "300.00M")]
    web.add(SCREENER, R(200, fv_page(rows, len(rows)), "text/html"))


def finra_routes(web):
    web.add(REGSHO_9, R(200, REGSHO, "text/plain"))
    web.add(SI_0930, R(200, SI, "text/csv"))
    web.add(r"cdn\.finra\.org/equity/regsho", R(403, "<Error/>", "text/xml"))  # every other day: not posted
    web.add(r"cdn\.finra\.org/equity/otcmarket", R(403, "<Error/>", "text/xml"))


def test_screen_mode_joins_the_three_sources(web, run):
    finra_routes(web)
    finviz_pages(web)
    code, out, err = run("short-interest")
    assert code == 0 and err is None
    data = out["data"]
    assert data["sources"] == ["finra_regsho_daily", "finra_short_interest", "finviz_short_float"] and data["fallback"] is None
    assert data["filters"]["minSiPct"] == 15.0 and data["counts"]["rows"] == 1  # GME 11.4 % is under the default 15
    r = data["rows"][0]
    assert r["symbol"] == "XNDU" and r["si_pct_float"] == 155.13 and r["float_shares"] == 5_150_000
    assert r["short_volume_ratio"] == 0.6 and r["short_volume"] == 600001 and r["total_volume"] == 1_000_001  # the two lines are summed
    assert (r["days_to_cover"], r["days_to_cover_source"], r["short_interest_shares"], r["si_change_pct"]) == (1.0, "finra_short_interest", 8_000_000, 33.3)
    assert r["source"] == "finra_regsho_daily+finra_short_interest+finviz_short_float"
    assert r["asOf"] == "2026-10-10" and r["asOfParts"]["short_volume"] == "2026-10-09" and r["asOfParts"]["short_interest"] == "2026-09-30"
    assert r["stale"] is False and r["sector"] == "Technology" and r["price"] == 12.5
    q = next(c for c in web.calls if "screener" in c["url"])["query"]
    assert q["f"] == "sh_short_o15" and q["o"] == "-shortinterestshare" and q["v"] == "152"
    assert all(c["headers"]["User-Agent"].startswith("Mozilla/5.0") for c in web.calls)  # the new FINRA host row uses the browser UA


def test_symbols_mode_class_shares_unknown_symbol_and_minimum(web, run):
    finra_routes(web)
    finviz_pages(web, [fv_row("BF-B", "Brown-Forman B", "11.82%", "11.5", "100.00M"), fv_row("GME", "GameStop Corp", "11.40%", "4.10", "300.00M")])
    code, out, _ = run("short-interest", "--symbols", "bf-b,gme,zzzz")
    assert code == 0
    rows = {r["symbol"]: r for r in out["data"]["rows"]}
    assert list(rows) == ["BF-B", "GME", "ZZZZ"] and out["data"]["filters"]["minSiPct"] is None  # no default minimum with symbols
    assert rows["BF-B"]["short_volume_ratio"] == 0.5971 and rows["BF-B"]["days_to_cover"] == 11.53  # BF/B in Reg SHO, BFB in short interest
    assert rows["ZZZZ"]["source"] == "none" and rows["ZZZZ"]["si_pct_float"] is None
    assert any("no short data found for: ZZZZ" in w for w in out["warnings"])
    _, out, _ = run("short-interest", "--symbols", "bf-b,gme,zzzz", "--min-si-pct", "11.5", "--no-cache")
    assert [r["symbol"] for r in out["data"]["rows"]] == ["BF-B"] and out["data"]["counts"]["droppedNoSiPct"] == 1


def test_a_file_not_posted_yet_walks_back_to_the_newest_one(web, run):
    web.add(REGSHO_8, R(200, REGSHO.replace("20261009", "20261008"), "text/plain"))
    web.add(SI_0930, R(200, SI, "text/csv"))
    web.add(r"cdn\.finra\.org/equity/regsho", R(404, "", "text/plain"))
    web.add(r"cdn\.finra\.org/equity/otcmarket", R(403, "", "text/xml"))
    finviz_pages(web)
    _, out, _ = run("short-interest", "--symbols", "gme")
    assert out["data"]["asOf"]["short_volume_date"] == "2026-10-08" and out["data"]["rows"][0]["short_volume_ratio"] == 0.54
    finra_calls = [c["url"] for c in web.calls if "cdn.finra.org" in c["url"]]
    assert finra_calls[0].endswith("CNMSshvol20261009.txt") and finra_calls[1].endswith("CNMSshvol20261008.txt")


def test_force_fallback_reads_finviz_only(web, run):
    finviz_pages(web)
    code, out, _ = run("short-interest", "--force-fallback", "--min-si-pct", "10")
    assert code == 0 and web.count("cdn.finra.org") == 0
    assert out["warnings"][0].startswith("FORCED FALLBACK") and out["data"]["sources"] == ["finviz_short_float"]
    rows = out["data"]["rows"]
    assert [r["symbol"] for r in rows] == ["XNDU", "GME"]
    assert rows[0]["short_volume_ratio"] is None and (rows[0]["days_to_cover"], rows[0]["days_to_cover_source"]) == (1.68, "finviz_short_float")
    assert next(c for c in web.calls if "screener" in c["url"])["query"]["f"] == "sh_short_o10"


def test_finviz_down_names_come_from_the_finra_file(web, run):
    finra_routes(web)
    web.add(SCREENER, R(503, "down", "text/plain"))
    code, out, _ = run("short-interest", "--limit", "5")
    assert code == 10 and out["missing"][0]["source"] == "finviz_short_float"  # partial: named
    data = out["data"]
    assert [r["symbol"] for r in data["rows"]] == ["HIDTC", "BFB", "GME"]  # XNDU and LOWADV: average volume under 200,000
    assert data["fallback"]["to"] == "finra_short_interest" and data["filters"]["minSiPct"] is None
    assert all(r["si_pct_float"] is None for r in data["rows"])
    assert any("--min-si-pct cannot be applied" in w for w in out["warnings"])


def test_every_source_down_is_an_error(web, run):
    web.add(r"cdn\.finra\.org", R(403, "", "text/xml"))
    web.add(SCREENER, R(503, "down", "text/plain"))
    code, out, err = run("short-interest")
    assert code != 0 and out is None and err["error"]


def test_parsers_refuse_a_changed_shape_and_candidates_are_newest_first():
    with pytest.raises(SourceError):
        finra.parse_regsho("Symbol|Date\nGME|1\n")
    with pytest.raises(SourceError):
        finra.parse_short_interest('"a"|"b"\n"1"|"2"\n')
    broken = fv_row("GME", "g", "1%", "1", "1M").replace("shortInterestShare", "other").replace("shortInterestRatio", "other2")
    with pytest.raises(SourceError):
        finviz_short.parse(fv_page([broken], 1))
    days = finra.settlement_candidates(date(2026, 11, 9))
    assert days[0] == date(2026, 10, 30) and date(2026, 10, 15) in days and days == sorted(days, reverse=True)
    assert finviz_short.screen_filter(15) == "sh_short_o15" and finviz_short.screen_filter(17.5) == "sh_short_o15" and finviz_short.screen_filter(3) is None


def test_stale_flag_names_the_old_part():
    vol = {"GME": {"date": "2026-10-01", "short_volume": 1, "total_volume": 2, "short_volume_ratio": 0.5}}
    si = {"GME": {"settlement_date": "2026-08-31", "name": "g", "short_interest_shares": 5, "days_to_cover": 2.0, "change_pct": 0.0, "avg_daily_volume": 1.0}}
    row = short_interest.build_row("GME", date(2026, 10, 10), vol, si, None, "2026-10-01", "2026-08-31", None)
    assert row["stale"] is True and len(row["staleReasons"]) == 2 and row["asOf"] == "2026-10-01"
    fresh_vol = {"GME": {**vol["GME"], "date": "2026-10-09"}}
    fresh = short_interest.build_row("GME", date(2026, 10, 10), fresh_vol, None, None, "2026-10-09", None, None)
    assert fresh["stale"] is False
