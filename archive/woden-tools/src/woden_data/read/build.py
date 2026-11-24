"""Turn the gathered blocks into the inputs of the read: indexes, sectors, today line, risk, drivers, news, direction inputs.

Pure: the clock comes in as `now`. Each number keeps its source and asOf. A missing block is the word MISSING.
"""

from datetime import datetime

from .. import market, output
from ..sources._cal import CT
from . import calc, collect

MISSING = collect.MISSING
PRIOR_CLOSE_TOLERANCE = 0.5  # percent: quote previousClose vs the stored prior bar close; more = a warning


def _block(row):
    return collect.quote_block(row)


def _today_line(g: dict, now: datetime, warnings: list[str]) -> dict:
    spy = g["quotes"].get("SPY")
    spy_rows = g["bars"].get("SPY") or []
    if spy is None or not spy_rows:
        return {"line": MISSING, "pct": None}
    session = collect.session_day(spy)
    prior = collect.prior_session(spy_rows, session) if session else None
    if session is None or prior is None:
        return {"line": MISSING, "pct": None}
    from datetime import date

    out = calc.today_line(spy.get("price"), spy.get("previousClose"), session, date.fromisoformat(prior["date"]), now.astimezone(output.NY).date())
    off = calc.pct_change(spy.get("previousClose"), prior["close"])
    if off is not None and abs(off) > PRIOR_CLOSE_TOLERANCE:
        warnings.append(f"SPY previousClose {spy.get('previousClose')} differs {off}% from the {prior['date']} bar close {prior['close']}; check the source")
    out.update(source=spy.get("source"), asOf=spy.get("asOf"), price=spy.get("price"), previousClose=spy.get("previousClose"))
    return out


def _vix(risk: dict | None, key: str):
    block = (risk or {}).get(key)
    return block.get("close") if isinstance(block, dict) else None


def _news(news: dict | None):
    if not news:
        return MISSING
    return [{"time": r.get("published_at"), "source": r.get("source"), "title": r.get("title")} for r in news.get("rows", [])]


def _calendar(cal: dict | None):
    if not cal:
        return MISSING
    rows = cal.get("rows") or cal.get("events") or []
    return [{k: r.get(k) for k in ("date", "time_ct", "event", "source", "consensus") if k in r} for r in rows]


def build(g: dict, now: datetime) -> tuple[dict, list[str]]:
    warnings = list(g["warnings"])
    quotes, closes = g["quotes"], g["closes"]
    spy_closes = closes.get("SPY", [])
    line = _today_line(g, now, warnings)
    today_pct = {s: calc.pct_change(q.get("price"), q.get("previousClose")) for s, q in quotes.items()}
    sectors = calc.sector_rank(today_pct, closes, spy_closes)
    risk = g["risk"]
    inputs = calc.direction_inputs(
        spy_closes=spy_closes, today_pct=line.get("pct"), rsp_closes=closes.get("RSP", []), breadth=g["breadth"],
        vix=_vix(risk, "vix"), vix3m=_vix(risk, "vix3m"), sectors=sectors,
    )
    data = {
        "asOf": output.iso_ct(now), "timezone": "America/Chicago",
        "marketOpen": market.is_open(now),
        "todayLine": line,
        "indexes": {s: _block(quotes.get(s)) for s in calc.INDEXES},
        "sectors": sectors,
        "breadth": g["breadth"] if g["breadth"] else MISSING,
        "risk": risk if risk else MISSING,
        "drivers": {s: dict(_block(quotes.get(s)) if quotes.get(s) else {"symbol": s, "price": MISSING}, name=name) for s, name in calc.DRIVERS.items()},
        "news": _news(g["news"]),
        "calendar": _calendar(g["calendar"]),
        "directionInputs": inputs,
        "leadsAndLags": {"leaders": sectors["leaders"], "laggards": sectors["laggards"]},
        "scoreRules": {"bandsPct": calc.BANDS, "scored": "direction_today at 1 session; direction (1 to 2 weeks) at 5 and 10 sessions"},
    }
    return data, warnings


def base_bar(spy_rows: list[dict], now: datetime, on: str | None = None) -> dict | None:
    """The base close of a read: the last SPY bar whose session has ended at `now`, or the bar dated `on`."""
    done = [r for r in spy_rows if calc.bar_final(r["date"], now, market.session_end) and r.get("close") is not None]
    if on:
        return next((r for r in done if r["date"] == on), None)
    return done[-1] if done else None


def read_date(now: datetime) -> str:
    return now.astimezone(CT).date().isoformat()
