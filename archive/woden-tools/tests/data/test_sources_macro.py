"""`macro`: VIX and VIX3M from CBOE, 2y and 10y from the US Treasury."""

import json

from woden_data import http
from woden_data.sources import cboe

from ._sources_helpers import CSV, cboe_redirect_host, cboe_routes, reply, text  # noqa: F401  (a fixture is imported)
from .conftest import R

TREASURY = r"home\.treasury\.gov/.*/(\d{4})/all"
HEADER = "DATE,OPEN,HIGH,LOW,CLOSE\n"


def treasury(web, year="2026", name="treasury_2026.csv"):
    web.add(rf"home\.treasury\.gov/.*/{year}/all", reply(name))


def test_values_ratio_regime_and_treasury(web, run, cboe_redirect_host):
    cboe_routes(web)
    treasury(web)
    code, out, err = run("macro")
    assert code == 0 and err is None and out["warnings"] == []
    data = out["data"]
    assert data["vix"]["close"] == 14.84 and data["vix"]["date"] == "2026-10-09" and data["vix"]["source"] == "cboe_vix_history"
    assert data["vix3m"]["close"] == 17.77 and "_close" not in data["vix"]
    assert data["vixRegime"]["ratio"] == round(14.84 / 17.77, 2) == 0.84 and data["vixRegime"]["regime"] == "contango"
    assert data["vixRegime"]["asOf"] == "2026-10-09"
    tre = data["treasury"]
    assert (tre["date"], tre["y2"], tre["y10"], tre["spread10y2y"]) == ("2026-10-09", 4.8, 5.24, 0.44)
    assert tre["source"] == "us_treasury_par_yield" and tre["asOf"] == "2026-10-09" and tre["cache"]["hit"] is False
    assert web.count("cdn.cboe.com") == 2 and web.count("cdn-api.cboe.com") == 2  # the redirect is followed by hand
    calls = len(web.calls)
    _, again, _ = run("macro")  # CBOE 1 hour, Treasury 6 hours
    assert len(web.calls) == calls and again["data"]["vix"]["cache"]["hit"] and again["data"]["treasury"]["cache"]["hit"]


def test_backwardation_when_the_ratio_is_above_1(web, run, cboe_redirect_host):
    cboe_routes(web, vix=HEADER + "10/09/2026,1,1,1,25.0\n", vix3m=HEADER + "10/09/2026,1,1,1,20.0\n")
    treasury(web)
    _, out, _ = run("macro")
    assert out["data"]["vixRegime"]["ratio"] == 1.25 and out["data"]["vixRegime"]["regime"] == "backwardation"


def test_ratio_is_null_when_the_dates_differ(web, run, cboe_redirect_host):
    cboe_routes(web, vix3m=HEADER + "10/08/2026,1,1,1,18.0\n")
    treasury(web)
    code, out, _ = run("macro")
    block = out["data"]["vixRegime"]
    assert code == 0 and block["ratio"] is None and block["regime"] is None
    assert (block["vixDate"], block["vix3mDate"]) == ("2026-10-09", "2026-10-08")
    assert any("VIX3M is dated 2026-10-08" in w for w in out["warnings"])


def test_old_values_warn_after_5_days(web, run, cboe_redirect_host, fake_clock):
    cboe_routes(web)
    treasury(web)
    fake_clock.t = 7 * 86400  # 2026-10-17: the data is 8 days old
    _, out, _ = run("macro")
    assert sum("stale data" in w and "8 days old" in w for w in out["warnings"]) == 3


def test_empty_new_year_file_falls_back_to_the_last_year(web, run, cboe_redirect_host, fake_clock):
    cboe_routes(web)
    treasury(web, "2027", "treasury_empty.csv")
    treasury(web, "2026")
    fake_clock.t = 86 * 86400  # 2027-01-04
    code, out, _ = run("macro")
    assert code == 0 and out["data"]["treasury"]["date"] == "2026-10-09" and web.count("treasury.gov") == 2


def test_a_host_missing_from_the_table_makes_vix_missing_and_treasury_stays(web, run, monkeypatch):
    monkeypatch.delitem(http.HOSTS, "cdn-api.cboe.com", raising=False)
    cboe_routes(web)
    treasury(web)
    code, out, _ = run("macro")
    assert code == 10 and out["ok"] is False and out["data"]["treasury"]["y10"] == 5.24
    assert [m["item"] for m in out["missing"]] == ["VIX", "VIX3M"] and "allowlist" in out["missing"][0]["reason"]
    assert web.count("cdn-api") == 0  # no request goes to a host that is not in the table


def test_changed_shapes_are_exit_6_and_a_bad_file_is_not_cached(web, run, cboe_redirect_host):
    cboe_routes(web, vix="DATE,PRICE\n10/09/2026,1\n", vix3m="nothing\n")
    web.add(TREASURY, R(200, "Name,Value\nx,1\n", CSV))
    code, out, err = run("macro")
    assert code == 6 and out is None and err["error"] == "source_error"
    web.routes.clear()
    cboe_routes(web)
    treasury(web)
    code, out, _ = run("macro")  # the bad replies were not cached: the good ones are used
    assert code == 0 and out["data"]["vix"]["close"] == 14.84
    assert json.loads(json.dumps(out))["data"]["treasury"]["y2"] == 4.8


def test_the_last_row_is_found_in_any_file_order():
    shuffled = HEADER + "10/09/2026,1,1,1,14.0\n10/07/2026,1,1,1,99.0\n10/08/2026,1,1,1,98.0\n"
    assert cboe.last_close(shuffled, "VIX")[1] == 14.0
    assert cboe.last_close(text("vix.csv"), "VIX")[0].isoformat() == "2026-10-09"
