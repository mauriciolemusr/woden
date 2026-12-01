"""Build one earnings snapshot row (before or after a report). Every field group is guarded: a group that fails
becomes a "not checked: <why>" note and the row is still written."""

import html
from datetime import date, timedelta

from .. import bardata, etrade_bridge, market, output
from ..commands import company_news, short_interest
from ..core import Context
from ..errors import ConfigError, DataError, DeadlineExceeded
from ..sources import apewisdom, earnings_release, finra, nasdaq, nasdaq_surprise, sec, sec_filings, stocktwits
from ..sources._util import strip_html
from . import fields as F
from . import store, timing

NC = F.NOT_CHECKED


def replay_note(group: str) -> str:
    return f"{NC}{group}: replay (the source has no history for a past date)"


BROWSER = NC + "Earnings Whispers data needs a browser (the API answers 403)"
LOOKAHEAD_DAYS = 14
NEWS_DAYS = 3


class Notes(dict):
    """group -> note text. `guard` runs one field group and turns any failure into a note."""

    def guard(self, group: str, call, *args):
        try:
            return call(*args)
        except ConfigError as error:
            self[group] = f"{NC}{group}: {error.reason}"
        except DeadlineExceeded:
            self[group] = f"{NC}{group}: the command deadline came"
        except DataError as error:
            self[group] = f"{NC}{group}: {error.reason}"
        except Exception as error:  # a bug in one group never stops the row; the message may hold a path
            self[group] = f"{NC}{group}: unexpected {type(error).__name__}"
        return None


# ---- report date and time ----------------------------------------------------------------------


def calendar_row(ctx: Context, symbol: str, day: date) -> dict | None:
    rows, _info, _warn = nasdaq.fetch_day(ctx, day)
    return next((r for r in rows if r["symbol"] == symbol), None)


def find_ahead(ctx: Context, symbol: str, since: date) -> dict | None:
    """The next report of `symbol` in the Nasdaq calendar: weekdays from `since`, up to LOOKAHEAD_DAYS days."""
    for step in range(LOOKAHEAD_DAYS + 1):
        day = since + timedelta(days=step)
        if day.weekday() < 5:
            row = calendar_row(ctx, symbol, day)
            if row:
                return row
    return None


def time_from_filing(ctx: Context, symbol: str, report: date) -> str:
    """BMO, AMC or DURING from the acceptance time of the 8-K item 2.02 filed on the report day or the day after.
    A HEURISTIC for past reports: the Nasdaq calendar drops the time label once the day is past."""
    ticker_map, _i = sec.load_ticker_map(ctx)
    cik = ticker_map.get(symbol.replace(".", "-"))
    if cik is None:
        raise DataError("symbol is not in the SEC ticker file")
    rows = sec_filings.load(ctx, cik)["rows"]
    lo, hi = report.isoformat(), (report + timedelta(days=1)).isoformat()
    hits = sorted((r for r in rows if r["form"] in sec_filings.EIGHT_K and "2.02" in r["items"] and lo <= r["filed"] <= hi),
                  key=lambda r: r.get("accepted_at") or r["filed"])
    stamp = sec_filings._utc(hits[0].get("accepted_at")) if hits else None
    if stamp is None:
        raise DataError(f"no 8-K item 2.02 with an acceptance time on {lo}")
    local = stamp.astimezone(output.NY)
    if local.date() > report:
        return "AMC"
    return "BMO" if local.time() < market.OPEN else "AMC" if local.time() >= market.CLOSE else "DURING"


def surprise_rows(ctx: Context, symbol: str) -> list[dict]:
    rows, _info = nasdaq_surprise.load(ctx, symbol)
    return [r for r in rows if r["dateReported"]]


def resolve(ctx: Context, con, symbol: str, phase: str, report_date: date | None, as_of: date | None, today: date,
            notes: Notes) -> dict | None:
    """Return {date, time, timeSource, cal} or None. `cal` is the Nasdaq calendar row of the report day (consensus)."""
    if report_date is None:
        if as_of is None and phase == "before":
            entry = store.week_entry(con, symbol, today.isoformat())
            if entry and entry["report_date"]:
                report_date = date.fromisoformat(entry["report_date"])
            else:
                row = notes.guard("report date", find_ahead, ctx, symbol, today)
                report_date = date.fromisoformat(row["date"]) if row else None
        else:
            rows = notes.guard("report date", surprise_rows, ctx, symbol) or []
            limit = (as_of or today).isoformat()
            if phase == "after":
                past = [r["dateReported"] for r in rows if r["dateReported"] <= limit]
                report_date = date.fromisoformat(max(past)) if past else None
            else:
                ahead = [r["dateReported"] for r in rows if r["dateReported"] > limit]
                report_date = date.fromisoformat(min(ahead)) if ahead else None
    if report_date is None:
        return None
    time, source = None, None
    entry = store.week_entry(con, symbol, report_date.isoformat())
    if entry and entry["report_date"] == report_date.isoformat() and entry["report_time"] in ("BMO", "AMC", "DURING"):
        time, source = entry["report_time"], entry["source"]
    cal = notes.guard("report time", calendar_row, ctx, symbol, report_date)
    if time is None and cal and cal["time"] in ("BMO", "AMC"):
        time, source = cal["time"], nasdaq.SOURCE
    if time is None:
        got = notes.guard("report time", time_from_filing, ctx, symbol, report_date)
        if got:
            time, source = got, "sec_8k_accepted_time"
            notes.pop("report time", None)
    if time is None:
        time, source = "unknown", None
        notes["report time"] = f"{NC}report time (BMO/AMC) not found for {report_date}"
    return {"date": report_date, "time": time, "timeSource": source, "cal": cal}


# ---- before ------------------------------------------------------------------------------------


def options_group(ctx: Context, symbol: str, react: date, close: float | None, rv20: float | None, ev: dict) -> dict:
    left = ctx.deadline.remaining()
    if left < 8:
        raise DeadlineExceeded("deadline near")
    reply = etrade_bridge.option_chains(symbol, 1, None, react, min(left - 2, 45.0))
    ev["etradeCalls"] = ev.get("etradeCalls", 0) + reply.requests
    if reply.status != "ok" or not reply.expiries:
        raise DataError(reply.reason or "no chain")
    chain = reply.expiries[0]
    out, notes = F.option_fields(chain, chain.get("nearPrice") or close, ctx.now().astimezone(output.NY).date())
    out["iv_rv20"] = round(out["atm_iv_pct"] / rv20, 2) if out.get("atm_iv_pct") and rv20 else None
    ev.setdefault("optionNotes", []).extend(notes)
    return out


def short_group(ctx: Context, symbol: str, today: date) -> dict:
    si, si_day, _info = finra.latest_short_interest(ctx, today)
    fv_rows, stamp = short_interest.finviz_tickers(ctx, [symbol])
    fv = next((r for r in fv_rows if r["symbol"] == symbol), None)
    row = short_interest.build_row(symbol, today, None, si, fv, None, si_day.isoformat() if si_day else None, stamp)
    return {"short_pct_float": row["si_pct_float"], "days_to_cover": row["days_to_cover"],
            "short_interest_shares": row["short_interest_shares"], "short_source": row["source"], "short_asof": row["asOf"]}


def news_group(ctx: Context, symbol: str, company: str | None) -> tuple[dict, list[str]]:
    items, _info = company_news.yahoo_rss_items(ctx, symbol)
    cutoff = ctx.now() - timedelta(days=NEWS_DAYS)
    mine = [i for i in items if i.get("published") and i["published"] >= cutoff and company_news._names_company(i, symbol, company)]
    mine.sort(key=lambda i: i["published"], reverse=True)
    return {"news_count_3d": len(mine)}, [i["title"] for i in mine[:5]]


def sentiment_group(ctx: Context, symbol: str) -> dict:
    block, _w = stocktwits.read(ctx, symbol)
    return {"st_bullish": block["bullish"], "st_bearish": block["bearish"], "st_messages": block["messages"]}


def ape_group(ctx: Context, symbol: str) -> dict:
    block, _w, _m = apewisdom.read(ctx, symbol)
    return {"ape_rank": block.get("rank"), "ape_mentions": block.get("mentions")}


def before_values(ctx: Context, symbol: str, rep: dict, loaded, replay: bool, use_etrade: bool, today: date,
                  notes: Notes, extra: dict, company: str | None) -> dict:
    bar_dates = {r["date"] for r in loaded.rows}
    day = timing.before_day(rep["date"], bar_dates)
    vals, bar_notes = F.bar_fields(loaded, day.isoformat())
    for n in bar_notes:
        notes[f"bars {len(notes)}"] = n
    cal = rep.get("cal")
    if cal:
        vals.update(eps_consensus=cal["epsEstimate"], eps_num_estimates=cal["numEstimates"])
    else:
        notes["consensus"] = f"{NC}consensus EPS: symbol not in the Nasdaq calendar for {rep['date']}"
    notes["revenue consensus"] = BROWSER
    notes["whisper"] = BROWSER
    if replay:
        for g in ("options", "short interest", "news", "stocktwits", "apewisdom"):
            notes[g] = replay_note(g)
        return vals
    react = timing.reaction_day(rep["date"], rep["time"], bar_dates) or rep["date"]
    if not use_etrade:
        notes["options"] = f"{NC}options: --no-etrade"
    elif etrade_bridge.token_state() != etrade_bridge.ACTIVE:
        notes["options"] = f"{NC}options: {etrade_bridge.etrade_line()}"
    else:
        got = notes.guard("options", options_group, ctx, symbol, react, vals.get("close"), vals.get("rv20_pct"), extra)
        vals.update(got or {})
    vals.update(notes.guard("short interest", short_group, ctx, symbol, today) or {})
    got = notes.guard("news", news_group, ctx, symbol, company)
    if got:
        vals.update(got[0])
        extra["headlines"] = got[1]
    vals.update(notes.guard("stocktwits", sentiment_group, ctx, symbol) or {})
    vals.update(notes.guard("apewisdom", ape_group, ctx, symbol) or {})
    return vals


# ---- after -------------------------------------------------------------------------------------


def filing_group(ctx: Context, symbol: str, report: date) -> dict:
    """Revenue and guide from the 8-K item 2.02 filed from the day before to 4 days after the report day."""
    ticker_map, _i = sec.load_ticker_map(ctx)
    cik = ticker_map.get(symbol.replace(".", "-"))
    if cik is None:
        raise DataError("symbol is not in the SEC ticker file")
    loaded = sec_filings.load(ctx, cik)
    lo, hi = (report - timedelta(days=1)).isoformat(), (report + timedelta(days=4)).isoformat()
    hits = sorted((r for r in loaded["rows"] if r["form"] in sec_filings.EIGHT_K and "2.02" in r["items"] and lo <= r["filed"] <= hi),
                  key=lambda r: r["filed"])
    if not hits:
        raise DataError(f"no 8-K item 2.02 filed {lo} to {hi}")
    hit = hits[0]
    index = ctx.http.get(sec_filings.archive_url(cik, hit["accn"]), expect="text", accept="text/html, */*")
    exhibit = sec_filings.exhibit_99_link(index, cik, hit["accn"])
    if not exhibit:
        raise DataError("no exhibit 99.1 on the 8-K index")
    page = ctx.http.get(exhibit, expect="text", accept="text/html, */*")
    parsed = earnings_release.parse(page)
    text = html.unescape(strip_html(page))
    revenue = parsed["revenue"]["amount"] if parsed.get("revenue") else None
    return {"revenue_actual": revenue, "guide": F.guide_from_text(text), "guide_method": "keyword heuristic on exhibit 99.1",
            "filing_url": exhibit}


REVENUE_VS_CAP = (0.0005, 3.0)  # one quarter of revenue / market cap lies far inside this band for any listed company


def check_revenue(vals: dict, market_cap, notes: Notes) -> None:
    """The release parser can mis-read the table unit. A revenue far out of line with the market cap is dropped."""
    revenue = vals.get("revenue_actual")
    if revenue is None:
        return
    if not market_cap:
        notes["revenue check"] = f"{NC}revenue sanity check: no market cap in the Nasdaq calendar row"
        return
    ratio = revenue / market_cap
    if not REVENUE_VS_CAP[0] <= ratio <= REVENUE_VS_CAP[1]:
        notes["revenue check"] = f"{NC}revenue dropped: {revenue:,.0f} is {ratio:.5f} of market cap {market_cap:,.0f} (unit read looks wrong)"
        vals["revenue_actual"] = None


def surprise_group(ctx: Context, symbol: str, report: date) -> dict:
    rows = surprise_rows(ctx, symbol)
    near = [r for r in rows if abs((date.fromisoformat(r["dateReported"]) - report).days) <= 1]
    if not near:
        raise DataError(f"no reported quarter near {report}")
    return F.eps_vs_consensus(near[0])


def after_values(ctx: Context, con, symbol: str, rep: dict, loaded, replay: bool, use_etrade: bool, today: date,
                 notes: Notes, extra: dict) -> dict:
    bar_dates = {r["date"] for r in loaded.rows}
    before = timing.before_day(rep["date"], bar_dates)
    react = timing.reaction_day(rep["date"], rep["time"], bar_dates)
    vals: dict = {}
    if react is None:
        notes["moves"] = f"{NC}moves: report time is unknown, so the reaction day is unknown"
        return vals
    vals, bar_notes = F.bar_fields(loaded, react.isoformat())
    for n in bar_notes:
        notes[f"bars {len(notes)}"] = n
    mv, mv_notes = F.moves(loaded.rows, before.isoformat(), react.isoformat())
    vals.update(mv)
    for n in mv_notes:
        notes[f"moves {len(notes)}"] = n
    prior, _n = F.bar_fields(loaded, before.isoformat())
    if mv["move_1d_pct"] is not None and prior.get("atr_pct"):
        vals["move_vs_atr"] = round(abs(mv["move_1d_pct"]) / prior["atr_pct"], 2)
    vals.update(notes.guard("surprise", surprise_group, ctx, symbol, rep["date"]) or {})
    vals.update(notes.guard("filing", filing_group, ctx, symbol, rep["date"]) or {})
    check_revenue(vals, (rep.get("cal") or {}).get("marketCap"), notes)
    notes["revenue consensus"] = f"{NC}revenue vs consensus: no revenue consensus source (Earnings Whispers needs a browser)"
    prev = store.latest_snap(con, symbol, "before", rep["date"].isoformat())
    prev = prev if prev and prev["report_date"] == rep["date"].isoformat() else None
    if prev and prev["implied_move_pct"] and mv["move_1d_pct"] is not None:
        vals["actual_vs_implied"] = round(abs(mv["move_1d_pct"]) / prev["implied_move_pct"], 2)
    else:
        notes["implied"] = f"{NC}actual vs implied move: no implied move stored in the before row" + (" (replay)" if replay else "")
    if replay:
        notes["iv crush"] = replay_note("IV after")
    elif not use_etrade:
        notes["iv crush"] = f"{NC}IV crush: --no-etrade"
    elif not (prev and prev["opt_expiry"] and prev["atm_iv_pct"]):
        notes["iv crush"] = f"{NC}IV crush: the before row has no ATM IV"
    elif etrade_bridge.token_state() != etrade_bridge.ACTIVE:
        notes["iv crush"] = f"{NC}IV crush: {etrade_bridge.etrade_line()}"
    else:
        expiry = date.fromisoformat(prev["opt_expiry"])
        got = notes.guard("iv crush", options_group, ctx, symbol, max(expiry, today), vals.get("close"), vals.get("rv20_pct"), extra)
        if got and got["opt_expiry"] == prev["opt_expiry"]:
            vals["atm_iv_after_pct"] = got["atm_iv_pct"]
            vals["iv_crush"] = round(got["atm_iv_pct"] / prev["atm_iv_pct"], 2) if got["atm_iv_pct"] else None
        elif got:
            notes["iv crush"] = f"{NC}IV crush: expiry {prev['opt_expiry']} is gone; the first one now is {got['opt_expiry']}"
    return vals


# ---- one symbol --------------------------------------------------------------------------------


def snap_symbol(ctx: Context, con, symbol: str, phase: str, report_date: date | None, as_of: date | None, today: date,
                use_etrade: bool, company: str | None = None) -> dict:
    """Build the row of one symbol. Return {symbol, reportDate, reportTime, phase, snapDate, values, notes, extra} or {symbol, skipped}."""
    notes = Notes()
    replay = as_of is not None
    rep = resolve(ctx, con, symbol, phase, report_date, as_of, today, notes)
    if rep is None:
        return {"symbol": symbol, "phase": phase, "skipped": notes.get("report date") or f"{NC}no report date found"}
    loaded = bardata.load(ctx, symbol)
    extra: dict = {}
    if phase == "before":
        vals = before_values(ctx, symbol, rep, loaded, replay, use_etrade, as_of or today, notes, extra, company)
    else:
        vals = after_values(ctx, con, symbol, rep, loaded, replay, use_etrade, as_of or today, notes, extra)
    vals.update(report_time=rep["time"], report_time_source=rep["timeSource"],
                snap_date=vals.get("close_date") or (as_of or today).isoformat())
    extra["notes"] = dict(notes)
    for n in extra.pop("optionNotes", []):
        extra["notes"][f"options {len(extra['notes'])}"] = n
    return {"symbol": symbol, "phase": phase, "reportDate": rep["date"].isoformat(), "reportTime": rep["time"],
            "mode": "replay" if replay else "live", "values": vals, "notes": extra["notes"], "extra": extra}
