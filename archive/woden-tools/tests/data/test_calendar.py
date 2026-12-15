"""T8: `econ-calendar`, `ipo-watch`, `calendar`. Offline: parsers on fixtures, the CLI on scripted replies.

Fixtures are in tests/fixtures/data/calendar. The BLS, FOMC, BEA, Nasdaq IPO, SEC submissions and company-search
files are trimmed real replies (2026-11-06). The ForexFactory file keeps real jobs rows and adds synthetic CPI and
fed-funds rows. The EDGAR full-text file is built from the documented reply shape (the live endpoint answered 403
to this lane); it is the only synthetic source reply.
"""

import json
from datetime import date, datetime, timezone

import pytest

from woden_data import http
from woden_data.commands import _calendar
from woden_data.errors import SourceError
from woden_data.sources import bea, bls, edgar_fts, fed, forexfactory, nasdaq_ipo

from ._sources_helpers import sec_contact  # noqa: F401  (a fixture is imported)
from .conftest import FIXTURES, START, R

CAL = FIXTURES / "calendar"
TODAY = date(2026, 11, 6)
NOV6_NOON_CT = (datetime(2026, 11, 6, 18, 0, tzinfo=timezone.utc) - START).total_seconds()  # fake clock: Fri 2026-11-06 12:00 CT


def txt(name: str) -> str:
    return (CAL / name).read_text(encoding="utf-8")


def ok(name: str, ctype: str = "application/json") -> R:
    return R(200, txt(name), ctype)


def routes(web, *, bls_reply=None, efts=None, fed_reply=None, earnings=None):
    """Scripted replies for every host the calendar commands reach."""
    web.add(r"bls\.gov/schedule", bls_reply or ok("bls.ics", "text/calendar"))
    web.add(r"federalreserve\.gov/monetarypolicy/fomccalendars", fed_reply or ok("fomc.html", "text/html"))
    web.add(r"bea\.gov/news/schedule", ok("bea.html", "text/html"))
    web.add(r"nfs\.faireconomy\.media", ok("ff_week.json"))
    web.add(r"efts\.sec\.gov", efts or R(403, '{"message":"Forbidden"}'))
    web.add(r"data\.sec\.gov/submissions/CIK0002130357", ok("submissions_anthropic.json"))
    web.add(r"sec\.gov/cgi-bin/browse-edgar", ok("company_search_empty.xml", "application/atom+xml"))
    web.add(r"api\.nasdaq\.com/api/ipo/calendar", ok("nasdaq_ipo.json"))
    web.add(r"api\.nasdaq\.com/api/calendar/earnings", earnings or (lambda call: R(200, json.dumps({"data": {"rows": None}}))))


def gme_earnings(call):
    rows = [{"symbol": "GME", "name": "GameStop", "time": "time-after-hours", "epsForecast": "$0.10", "noOfEsts": "3",
             "lastYearEPS": "$0.05", "fiscalQuarterEnding": "Oct/2026", "marketCap": "$9,000,000,000"}]
    day = call["query"].get("date")
    return R(200, json.dumps({"data": {"rows": rows if day == "2026-11-12" else None}}))


# ---- parsers ----------------------------------------------------------------------------


def test_bls_ics_parser_gives_central_time_and_skips_other_releases():
    rows = bls.parse_ics(txt("bls.ics"))
    by = {(r["kind"], r["date"]): r for r in rows}
    assert by[("CPI", "2026-11-10")]["time_ct"] == "07:30" and by[("CPI", "2026-11-10")]["releaseEt"] == "2026-11-10 08:30"  # folded SUMMARY line
    assert by[("JOBS", "2026-11-06")]["time_ct"] == "07:30" and by[("JOLTS", "2026-12-01")]["time_ct"] == "09:00"
    assert {r["kind"] for r in rows} == {"CPI", "PPI", "JOBS", "JOLTS"}  # Real Earnings, State Employment, Veterans are left out
    assert by[("CPI", "2026-11-10")]["event_id"] == "CPI_2026-11-10" and by[("CPI", "2026-11-10")]["source"] == "bls_ics"
    with pytest.raises(SourceError):
        bls.parse_ics("<html>Access Denied</html>")


def test_fomc_parser_dates_minutes_and_estimates():
    rows = {(r["kind"], r["meeting"]): r for r in fed.parse_fomc(txt("fomc.html"))}
    assert (rows[("FOMC", "Oct 27-28")]["date"], rows[("FOMC", "Oct 27-28")]["time_ct"]) == ("2026-10-28", "13:00")
    assert rows[("FOMC", "Dec 8-9")]["date"] == "2026-12-09" and "projections" in rows[("FOMC", "Dec 8-9")]["event"]
    assert rows[("FOMC", "Jan 26-27")]["date"] == "2027-01-27"
    printed = rows[("FOMC_MIN", "Sep 15-16")]
    assert (printed["date"], printed["estimated"]) == ("2026-10-07", False)  # "(Released October 07, 2026)"
    guess = rows[("FOMC_MIN", "Oct 27-28")]
    assert (guess["date"], guess["estimated"]) == ("2026-11-18", True) and "estimated" in guess["event"]
    with pytest.raises(SourceError):
        fed.parse_fomc("<html></html>")


def test_bea_parser_infers_the_year_and_keeps_gdp_and_pce_only():
    rows = bea.parse_schedule(txt("bea.html"), TODAY)
    got = {(r["kind"], r["date"], r["time_ct"]) for r in rows}
    assert ("GDP", "2026-11-25", "07:30") in got and ("PCE", "2026-11-25", "07:30") in got
    assert ("GDP", "2026-12-23", "07:30") in got and len(rows) == 4  # county, trade and state releases are left out
    assert bea.parse_schedule(txt("bea.html"), date(2026, 12, 30))[0]["date"] == "2026-11-25"  # the page is older than 45 days: year still fits
    with pytest.raises(SourceError):
        bea.parse_schedule("<html></html>", TODAY)


def test_forexfactory_maps_only_us_events_of_interest():
    details = forexfactory.parse_week(json.loads(txt("ff_week.json")))
    kinds = {(d["kind"], d["date"]) for d in details}
    assert ("JOBS", "2026-11-06") in kinds and ("CPI", "2026-11-10") in kinds and ("FOMC", "2026-12-09") in kinds
    assert not any("ADP" in d["title"] or "Member" in d["title"] or d["date"] == "2026-11-01" for d in details)
    cpi = forexfactory.consensus(details)[("CPI", "2026-11-10")]
    assert {c["title"] for c in cpi} == {"CPI m/m", "Core CPI m/m", "CPI y/y"}  # the CAD row is not there
    rows = {(r["kind"], r["date"]): r for r in forexfactory.as_rows(details)}
    assert rows[("CPI", "2026-11-10")]["time_ct"] == "07:30" and rows[("CPI", "2026-11-10")]["unofficial"] is True
    with pytest.raises(SourceError):
        forexfactory.parse_week({"not": "a list"})


def test_edgar_parsers_full_text_submissions_and_company_search():
    rows, mention_only = edgar_fts.parse_fts(json.loads(txt("edgar_fts_anthropic.json")), "Anthropic")
    assert mention_only == 1 and [(r["form"], r["filed"], r["match"]) for r in rows] == [
        ("S-1/A", "2026-11-02", "fts_company_name"), ("S-1", "2026-10-26", "fts_company_name")]
    assert rows[0]["cik"] == 2130357 and rows[0]["company"] == "Anthropic, PBC"
    assert rows[0]["url"] == "https://www.sec.gov/Archives/edgar/data/2130357/000162828026068676/anthropicpbc-sx1ax1.htm"
    sub = edgar_fts.parse_submissions(json.loads(txt("submissions_anthropic.json")), "2026-10-01")
    assert [(r["form"], r["filed"], r["accn"], r["match"]) for r in sub] == [
        ("S-1/A", "2026-11-02", "0001628280-26-068676", "cik"), ("S-1", "2026-10-26", "0001628280-26-067168", "cik")]
    assert edgar_fts.parse_submissions(json.loads(txt("submissions_anthropic.json")), "2026-01-01", name="Anduril") == []
    assert edgar_fts.parse_company_search(txt("company_search_empty.xml")) == []
    assert edgar_fts.parse_company_search(txt("company_search_hit.xml")) == [2024387]
    with pytest.raises(SourceError):
        edgar_fts.parse_fts({"hits": "x"}, "Anthropic")
    with pytest.raises(SourceError):
        edgar_fts.parse_company_search("<!DOCTYPE x><feed/>")


def test_nasdaq_ipo_parser_rows_and_dates():
    rows = nasdaq_ipo.parse_calendar(json.loads(txt("nasdaq_ipo.json")))
    by = {(r["status"], r["company"]): r for r in rows}
    assert by[("upcoming", "Rezera Inc.")]["date"] == "2026-11-12" and by[("priced", "Narragansett Bancorp, Inc.")]["date"] == "2026-11-02"
    assert by[("filed", "Anduril Industries, Inc.")]["date"] == "2026-11-05" and by[("filed", "Anduril Industries, Inc.")]["symbol"] is None
    with pytest.raises(SourceError):
        nasdaq_ipo.parse_calendar({"nope": 1})


# ---- econ-calendar ----------------------------------------------------------------------


def test_econ_calendar_rows_consensus_and_the_bls_user_agent(web, run, sec_contact):
    routes(web)
    code, out, err = run("econ-calendar", "--from", "2026-11-01", "--to", "2026-12-31")
    assert code == 0 and err is None, out
    rows = {r["event_id"]: r for r in out["data"]["rows"]}
    cpi = rows["CPI_2026-11-10"]
    assert (cpi["date"], cpi["time_ct"], cpi["source"]) == ("2026-11-10", "07:30", "bls_ics") and cpi["asOf"].endswith("-05:00")
    assert {c["title"] for c in cpi["consensus"]} == {"CPI m/m", "Core CPI m/m", "CPI y/y"} and cpi["consensusSource"].startswith("forexfactory")
    assert rows["FOMC_2026-12-09"]["time_ct"] == "13:00" and rows["FOMC_MIN_2026-11-18"]["estimated"] is True
    assert rows["GDP_2026-11-25"]["source"] == "bea_schedule" and not any(r.get("unofficial") for r in rows.values())
    bls_call = next(c for c in web.calls if c["host"] == "www.bls.gov")
    assert bls_call["headers"]["User-Agent"].startswith("woden-tools/") and "Mozilla" not in bls_call["headers"]["User-Agent"]
    assert "@woden.local" in bls_call["headers"]["User-Agent"]


def test_econ_calendar_force_fallback_uses_forexfactory_only(web, run, sec_contact):
    routes(web)
    code, out, _ = run("econ-calendar", "--from", "2026-11-01", "--to", "2026-12-31", "--force-fallback")
    assert code == 0 and out["data"]["forcedFallback"] is True
    assert web.count(r"bls\.gov|federalreserve|bea\.gov") == 0 and web.count("faireconomy") == 1
    assert any("FORCED FALLBACK" in w for w in out["warnings"])
    rows = out["data"]["rows"]
    assert rows and all(r["source"] == "forexfactory" and r["unofficial"] is True for r in rows)
    assert {r["event_id"] for r in rows} >= {"CPI_2026-11-10", "JOBS_2026-11-06", "FOMC_2026-12-09"}


def test_econ_calendar_a_failed_official_source_is_missing_and_backed_up(web, run, sec_contact):
    routes(web, bls_reply=R(503, "down", "text/plain"))
    code, out, _ = run("econ-calendar", "--from", "2026-11-01", "--to", "2026-12-31")
    assert code == 10 and out["ok"] is False and out["missing"][0]["source"] == "bls_ics"
    rows = {r["event_id"]: r for r in out["data"]["rows"]}
    assert rows["CPI_2026-11-10"]["source"] == "forexfactory" and rows["CPI_2026-11-10"]["unofficial"] is True
    assert rows["FOMC_2026-12-09"]["source"] == "fed_fomc"  # the other official sources are kept
    assert any("PRIMARY FAILED (bls_ics)" in w for w in out["warnings"])


# ---- ipo-watch --------------------------------------------------------------------------


def test_ipo_watch_primary_then_backup_then_forced_backup(web, run, sec_contact, tmp_path):
    ws = str(tmp_path / "ws")
    fts_ok = R(200, txt("edgar_fts_anthropic.json"))
    routes(web, efts=fts_ok)
    code, out, _ = run("ipo-watch", "--workspace", ws)  # primary works
    assert code == 0 and web.count("data.sec.gov") == 0
    ant = [f for f in out["data"]["filings"] if f["watch"] == "Anthropic"]
    assert [(f["form"], f["filed"], f["match"]) for f in ant] == [("S-1/A", "2026-11-02", "fts_company_name"), ("S-1", "2026-10-26", "fts_company_name")]
    assert ant[0]["event_id"] == "ANT_S1A_0001628280-26-068676"
    assert any("only mention" in w for w in out["warnings"])  # the other company's S-1 is left out
    assert (tmp_path / "ws" / "state" / "ipo_watch.json").exists()  # created with the default two companies

    web.calls.clear()
    web.routes[:] = [r for r in web.routes if "efts" not in r[0].pattern]
    web.add(r"efts\.sec\.gov", R(403, '{"message":"Forbidden"}'))
    code, out, _ = run("ipo-watch", "--workspace", ws, "--no-cache")  # primary 403: backup by CIK
    assert code == 0 and any("PRIMARY FAILED" in w and "Anthropic" in w for w in out["warnings"])
    assert [f["match"] for f in out["data"]["filings"] if f["watch"] == "Anthropic"] == ["cik", "cik"]

    web.calls.clear()
    code, out, _ = run("ipo-watch", "--workspace", ws, "--force-fallback", "--no-cache")
    assert code == 0 and web.count("efts") == 0 and web.count("data.sec.gov/submissions/CIK0002130357") == 1
    assert any("FORCED FALLBACK" in w for w in out["warnings"]) and web.count("action=getcompany") == 1  # Anduril has no CIK: company search (the current-filings feed also uses browse-edgar: lane scF)
    assert all(c["headers"]["User-Agent"].startswith("woden-tools/") for c in web.calls if c["host"].endswith("sec.gov"))


def test_ipo_watch_nasdaq_calendar_rows_for_watch_names(web, run, sec_contact, tmp_path):
    routes(web, efts=R(200, txt("edgar_fts_anthropic.json")))
    code, out, _ = run("ipo-watch", "--workspace", str(tmp_path))
    assert code == 0
    cal = out["data"]["ipoCalendar"]
    assert [(r["watch"], r["status"], r["date"]) for r in cal] == [("Anduril", "filed", "2026-11-05")]  # Rezera and Narragansett do not match
    assert web.count("ipo/calendar") == 2  # this month and the next


# ---- actions writer ---------------------------------------------------------------------


def test_actions_writer_is_append_only_backed_up_and_idempotent(tmp_path):
    actions = tmp_path / "actions"
    actions.mkdir()
    woden = "- [ ] 07:35 | CPI (consensus 3.7%): actual vs consensus.\r\n- [x] 09:00 | REBUILD CHECK. DONE 09:05: fine"  # CRLF; no final newline
    (actions / "2026-11-10.md").write_bytes(woden.encode())
    items = [
        {"event_id": "CPI_2026-11-10", "action_date": "2026-11-10", "action_time": "07:30", "text": "CAL CPI at 07:30 CT <!-- x -->"},
        {"event_id": "PPI_2026-11-13", "action_date": "2026-11-13", "action_time": "07:30", "text": "CAL PPI"},
    ]
    day = date(2026, 11, 6)
    added, backups = _calendar.append_actions(actions, _calendar.plan_actions(items, actions), day)
    assert [a["event_id"] for a in added] == ["CPI_2026-11-10", "PPI_2026-11-13"] and backups == ["2026-11-10.md.bak-2026-11-06"]
    new = (actions / "2026-11-10.md").read_bytes()
    assert new.startswith(woden.encode()) and new[len(woden):].startswith(b"\r\n- [ ] 07:30 | CAL CPI at 07:30 CT")  # old bytes are a prefix
    assert new.endswith(b"<!-- cal:CPI_2026-11-10 -->\r\n") and b"<!-- x" not in new  # CRLF kept; a stray comment mark is dropped
    assert (actions / "2026-11-10.md.bak-2026-11-06").read_bytes() == woden.encode()
    assert not (actions / "2026-11-13.md.bak-2026-11-06").exists()  # a new file has nothing to back up
    again, backups2 = _calendar.append_actions(actions, _calendar.plan_actions(items, actions), day)
    assert again == [] and backups2 == []
    # the id is found in ANY file: a new item for the same id on another date is not added
    moved = [{**items[0], "action_date": "2026-11-11"}]
    assert _calendar.plan_actions(moved, actions) == {}


# ---- calendar ---------------------------------------------------------------------------


def workspace(tmp_path):
    ws = tmp_path / "woden"
    (ws / "state").mkdir(parents=True)
    (ws / "actions").mkdir()
    (ws / "state" / "portfolio_state.json").write_text(json.dumps({
        "stock": {"positions": []}, "options": {"byUnderlying": {"GME": 948.0}, "positions": [{"symbol": "GME", "underlying": "GME"}]},
    }), encoding="utf-8")
    (ws / "state" / "portfolio_plan.json").write_text(json.dumps({"cash_like_symbols": ["SGOV"], "slots": [
        {"name": "ENERGY", "symbols": ["XOM"]}, {"name": "ANT-RESERVE", "symbols": ["SGOV"]}]}), encoding="utf-8")
    (ws / "actions" / "2026-11-10.md").write_text("- [ ] 07:35 | CPI (consensus 3.7%): actual vs consensus.\n", encoding="utf-8")
    return ws


def test_calendar_dry_run_writes_nothing_and_lists_the_lines(web, run, sec_contact, tmp_path, fake_clock):
    fake_clock.t = NOV6_NOON_CT
    ws = workspace(tmp_path)
    routes(web, efts=R(200, txt("edgar_fts_anthropic.json")), earnings=gme_earnings)
    before = {p.name: p.read_bytes() for p in (ws / "actions").iterdir()}
    code, out, _ = run("calendar", "--workspace", str(ws))
    assert code == 0 and out["data"]["mode"] == "dry-run" and out["data"]["wouldAdd"] > 5
    assert not (ws / "state" / "calendar.json").exists() and not (ws / "state" / "ipo_watch.json").exists()
    assert {p.name: p.read_bytes() for p in (ws / "actions").iterdir()} == before
    lines = [a["line"] for a in out["data"]["wouldAddLines"]]
    assert any("cal:CPI_2026-11-10 -->" in x for x in lines) and any("cal:ER_GME_2026-11-12 -->" in x for x in lines)


def test_calendar_write_end_to_end_second_run_adds_zero(web, run, sec_contact, tmp_path, fake_clock):
    fake_clock.t = NOV6_NOON_CT
    ws = workspace(tmp_path)
    routes(web, efts=R(200, txt("edgar_fts_anthropic.json")), earnings=gme_earnings)
    old = (ws / "actions" / "2026-11-10.md").read_bytes()
    code, out, err = run("calendar", "--workspace", str(ws), "--write")
    assert code == 0 and err is None, out
    assert out["data"]["added"] > 5 and out["data"]["earningsSymbols"] == ["GME", "XOM"]  # SGOV is cash-like, left out
    cal = json.loads((ws / "state" / "calendar.json").read_text(encoding="utf-8"))
    ids = {e["event_id"]: e for e in cal["events"]}
    assert {"CPI_2026-11-10", "PPI_2026-11-13", "FOMC_MIN_2026-11-18", "ER_GME_2026-11-12", "ANT_S1A_0001628280-26-068676"} <= set(ids)
    assert "JOBS_2026-11-06" not in ids and "ER_GME_2026-11-06" not in ids  # 07:30 CT today is already over at 12:00 CT
    assert all(e["source"] and e["asOf"] for e in cal["events"]) and cal["count"] == len(cal["events"])
    assert ids["ER_GME_2026-11-12"]["part"] == "AMC" and ids["ER_GME_2026-11-12"]["time_ct"] == "15:30"
    day10 = (ws / "actions" / "2026-11-10.md").read_bytes()
    assert day10.startswith(old) and b"<!-- cal:CPI_2026-11-10 -->" in day10  # Woden's line is untouched, ours is appended
    assert (ws / "actions" / "2026-11-10.md.bak-2026-11-06").read_bytes() == old
    today_file = (ws / "actions" / "2026-11-06.md").read_text(encoding="utf-8")
    assert "IPO FILING Anthropic S-1/A filed 2026-11-02" in today_file and "<!-- cal:ANT_S1_0001628280-26-067168 -->" in today_file
    assert (ws / "state" / "ipo_watch.json").exists()
    snapshot = {p.name: p.read_bytes() for p in (ws / "actions").iterdir()}
    code, out, _ = run("calendar", "--workspace", str(ws), "--write")  # second run
    assert code == 0 and out["data"]["added"] == 0 and out["data"]["addedLines"] == []
    assert {p.name: p.read_bytes() for p in (ws / "actions").iterdir()} == snapshot


def test_calendar_a_failed_source_exits_10_and_keeps_its_old_rows(web, run, sec_contact, tmp_path, fake_clock):
    fake_clock.t = NOV6_NOON_CT
    ws = workspace(tmp_path)
    routes(web, efts=R(200, txt("edgar_fts_anthropic.json")), earnings=gme_earnings)
    assert run("calendar", "--workspace", str(ws), "--write", "--skip-earnings")[0] == 0
    web.routes[:] = [r for r in web.routes if "bls" not in r[0].pattern]
    web.add(r"bls\.gov/schedule", R(503, "down", "text/plain"))
    code, out, _ = run("calendar", "--workspace", str(ws), "--write", "--skip-earnings", "--no-cache")
    assert code == 10 and out["missing"][0]["source"] == "bls_ics"
    cal = json.loads((ws / "state" / "calendar.json").read_text(encoding="utf-8"))
    cpi = next(e for e in cal["events"] if e["event_id"] == "CPI_2026-11-10")
    assert cpi["source"] in ("bls_ics", "forexfactory") and cal["failedSources"] == ["bls_ics"]
    assert out["data"]["added"] == 0  # nothing new, nothing duplicated


def test_calendar_test_hit_plants_a_fake_s1_and_the_item_appears(run, tmp_path, web):
    ws = tmp_path / "t"
    code, out, err = run("calendar", "--test-hit", "--workspace", str(ws))
    assert code == 0 and err is None and out["data"]["testMode"] is True and not web.calls  # no network
    data = out["data"]
    assert data["itemAppears"] is True and data["runs"][0]["added"] == 1 and data["secondRunAdded"] == 0
    assert data["eventIds"] == [f"ANDURIL_S1_{data['plantedHit']['accn']}"]
    text = (ws / "actions" / "2026-10-10.md").read_text(encoding="utf-8")
    assert "CAL IPO FILING Anduril S-1 filed 2026-10-10" in text and "Anduril Industries, Inc." in text
    assert any("TEST MODE" in w for w in out["warnings"])


def test_new_hosts_are_on_the_policy_and_bls_uses_the_bot_user_agent():
    for host in ("www.bls.gov", "www.federalreserve.gov", "www.bea.gov", "nfs.faireconomy.media", "efts.sec.gov"):
        assert host in http.HOSTS
    assert http.HOSTS["www.bls.gov"].ua == "sec" and http.HOSTS["efts.sec.gov"].min_gap >= 0.2  # at most 5 requests per second
