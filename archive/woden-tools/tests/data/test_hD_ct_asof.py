"""Lane hD (R3FIX-D7): the tool envelope `asOf` prints America/Chicago. Same instant as before; source stamps keep New York."""
from datetime import datetime, timezone

from woden_data import clock as data_clock
from woden_data import output as data_output
from woden_etrade import clock as et_clock
from woden_etrade import output as et_output

from .test_scF_short_interest import finra_routes, finviz_pages, fv_cell, fv_row  # noqa: F401

NOV_UTC = datetime(2026, 11, 9, 11, 33, 25, tzinfo=timezone.utc)   # 05:33:25 CST = 06:33:25 EST
OCT_UTC = datetime(2026, 10, 12, 14, 0, 0, tzinfo=timezone.utc)    # CDT -05:00 / EDT -04:00


def test_woden_data_asof_is_ct_same_instant(monkeypatch):
    monkeypatch.setattr(data_clock, "now", lambda: NOV_UTC)
    assert data_output.as_of() == "2026-11-09T05:33:25-06:00"
    assert datetime.fromisoformat(data_output.as_of()) == NOV_UTC
    assert data_output.envelope("macro", {})["asOf"] == "2026-11-09T05:33:25-06:00"
    monkeypatch.setattr(data_clock, "now", lambda: OCT_UTC)
    assert data_output.as_of() == "2026-10-12T09:00:00-05:00"
    assert data_output.iso_ny(OCT_UTC) == "2026-10-12T10:00:00-04:00"   # source and cache stamps stay New York


def test_woden_etrade_asof_is_ct_same_instant(monkeypatch):
    monkeypatch.setattr(et_clock, "now", lambda: NOV_UTC)
    assert et_output.as_of() == "2026-11-09T05:33:25-06:00"
    assert datetime.fromisoformat(et_output.as_of()) == NOV_UTC
    assert et_output.envelope("accounts", [])["asOf"] == "2026-11-09T05:33:25-06:00"


def test_short_interest_row_carries_finviz_industry(web, run):
    """hD add-on (request from main): merge_scouts needs `industry` for its industry -> SPDR table."""
    finra_routes(web)
    row = fv_row("XNDU", "Xanadu Quantum", "155.13%", "1.68", "5.15M").replace(
        "</div></div>", "</div>" + fv_cell("industry", "Software - Infrastructure") + "</div>")
    finviz_pages(web, [row])
    code, out, _ = run("short-interest")
    assert code == 0 and out["data"]["rows"][0]["industry"] == "Software - Infrastructure"
