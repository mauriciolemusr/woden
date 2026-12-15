"""Lane bot item 4: `ipo-watch` and `calendar` emit ANT_LISTING_<date> and ANT_PRICING_<date> for Anthropic rows.

Fixture only: no live Anthropic listing exists. `nasdaq_ipo_ant.json` is the real 2026-11-06 Nasdaq reply plus two synthetic
Anthropic rows (priced 2026-11-05, expected pricing 2026-11-10). The memory register (MEM-0008/0009) matches `ANT_LISTING*`.
"""

from woden_data.commands import ipo_watch

from ._sources_helpers import sec_contact  # noqa: F401  (a fixture is imported)
from .conftest import R
from .test_calendar import NOV6_NOON_CT, routes, txt, workspace


def test_ipo_event_id_rules():
    priced = {"status": "priced", "date": "2026-11-05", "dealId": "D1", "company": "Anthropic PBC"}
    assert ipo_watch.ipo_event_id("ANT", priced) == "ANT_LISTING_2026-11-05"
    assert ipo_watch.ipo_event_id("ANT", {**priced, "status": "upcoming", "date": "2026-11-10"}) == "ANT_PRICING_2026-11-10"
    assert ipo_watch.ipo_event_id("ANT", {**priced, "status": "filed", "date": "2026-11-01"}) == "ANT_IPOFILED_D1"
    assert ipo_watch.ipo_event_id("ANT", {**priced, "date": None}) == "ANT_IPOPRICED_D1"  # no date: the old id form


def test_ipo_watch_and_calendar_emit_the_ant_listing_and_pricing_ids(web, run, sec_contact, tmp_path, fake_clock):
    fake_clock.t = NOV6_NOON_CT
    ws = workspace(tmp_path)
    routes(web, efts=R(200, txt("edgar_fts_anthropic.json")))
    web.routes[:] = [r for r in web.routes if "ipo/calendar" not in r[0].pattern]
    web.add(r"api\.nasdaq\.com/api/ipo/calendar", R(200, txt("nasdaq_ipo_ant.json")))
    code, out, _ = run("ipo-watch", "--workspace", str(ws))
    assert code == 0
    ids = {r["event_id"]: r for r in out["data"]["ipoCalendar"]}
    assert set(ids) >= {"ANT_LISTING_2026-11-05", "ANT_PRICING_2026-11-10"}
    assert ids["ANT_LISTING_2026-11-05"]["status"] == "priced" and ids["ANT_PRICING_2026-11-10"]["status"] == "upcoming"
    assert not any(i.startswith("ANDURIL_LISTING") or i.startswith("ANDURIL_PRICING") for i in ids)  # other names do not match Anthropic rows
    code, out, _ = run("calendar", "--workspace", str(ws), "--no-cache")
    lines = " ".join(a["line"] for a in out["data"]["wouldAddLines"])
    assert "cal:ANT_LISTING_2026-11-05 -->" in lines and "cal:ANT_PRICING_2026-11-10 -->" in lines
