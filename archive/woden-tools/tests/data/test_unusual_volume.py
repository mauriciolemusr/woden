"""`unusual-volume`: Finviz screener rows as measured, paging, flags, named Yahoo-bars backup."""

from ._sources_helpers import text, unavailable, sec_contact  # noqa: F401
from .conftest import R, chart_reply  # noqa: F401

SCREENER = r"finviz\.com/screener\.ashx"
PAGE2 = r"finviz\.com/screener\.ashx\?.*r=21"


def pages(web):
    web.add(r"finviz\.com/screener\.ashx\?.*r=21", R(200, text("finviz_screener_p2.html"), "text/html"))
    web.add(SCREENER, R(200, text("finviz_screener_p1.html"), "text/html"))


def test_rows_are_raw_numbers_with_source_and_asof(web, run):
    pages(web)
    code, out, err = run("unusual-volume")
    assert code == 0 and err is None
    data = out["data"]
    assert data["source"] == "finviz_screener" and data["fallback"] is None
    assert data["counts"] == {"finvizTotal": 23, "rowsRead": 23, "rows": 23}
    first = data["rows"][0]
    assert first["symbol"] == "PARA" and first["relativeVolume"] == 496.36 and first["volume"] == 101710381
    assert first["averageVolume"] == 204910.0 and first["marketCap"] == 1790000.0 and first["change"] == 60.95
    assert first["price"] == 2.72 and first["earningsDate"] == "Nov 16/a" and first["source"] == "finviz_screener"
    assert first["asOf"] == data["asOf"]["finviz_screener"]
    assert any("delayed" in w for w in out["warnings"])
    assert web.calls[0]["headers"]["User-Agent"].startswith("Mozilla/5.0")
    assert web.calls[0]["query"]["s"] == "ta_unusualvolume"


def test_flags_are_the_only_filters(web, run):
    pages(web)
    _, out, _ = run("unusual-volume", "--min-rel-volume", "300", "--min-price", "1")
    rows = out["data"]["rows"]
    assert out["data"]["counts"]["rowsRead"] == 23 and 0 < len(rows) < 23
    assert all(r["relativeVolume"] >= 300 and r["price"] >= 1 for r in rows)
    seen = len(web.calls)
    _, out, _ = run("unusual-volume", "--limit", "5", "--no-cache")
    assert len(out["data"]["rows"]) == 5 and out["data"]["counts"]["rowsRead"] == 20  # one page was enough
    assert len(web.calls) == seen + 1 and "r=21" not in web.calls[-1]["url"]


def test_finviz_failure_without_symbols_is_an_error(web, run):
    web.add(SCREENER, unavailable())
    code, out, err = run("unusual-volume")
    assert code == 5 and out is None and err["error"] == "source_unavailable"


def test_finviz_failure_uses_named_yahoo_backup(web, run):
    web.add(SCREENER, unavailable())
    web.add(r"/chart/GME\?", chart_reply("GME"))
    web.add(r"/chart/NVDA\?", chart_reply("NVDA"))
    code, out, _ = run("unusual-volume", "--symbols", "gme,nvda")
    data = out["data"]
    assert code == 0 and data["source"] == "yahoo_bars"
    assert data["fallback"]["from"] == "finviz_screener" and data["fallback"]["to"] == "yahoo_bars"
    assert out["warnings"][0].startswith("PRIMARY FAILED")
    assert {r["symbol"] for r in data["rows"]} == {"GME", "NVDA"}
    r = data["rows"][0]
    assert r["source"] == "yahoo_bars" and r["relativeVolume"] > 0 and r["averageVolume"] > 0 and r["barDate"]


def test_bad_symbol_is_a_usage_error(run):
    assert run("unusual-volume", "--symbols", "bad symbol")[0] == 2
