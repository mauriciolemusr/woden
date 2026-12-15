"""Option contract data for a call or put (design 3.1 Vehicle, 3.2 rules). Values are information, not limits.

Pure functions on chain replies from `etrade_bridge.option_chains`. The model is Black-Scholes (European, q 0,
flat rate), the same inputs as `gate_pitch.py` (MODEL_RATE 4%): it prices the option with the stock at the cut level
and at the target. It is a model, not a quote: the call labels it.
"""

import datetime as dt
import math

from .. import output
from .util import num, r2

MODEL_RATE = 0.04
DELTA_PICK = 0.45  # code proposes the strike whose |delta| is nearest this; Woden may name a strike
DTE_BUFFER_DAYS = 10  # the expiry should outlive the horizon by about this many days
OPTION_MULTIPLIER = 100


def _ncdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def bs_price(spot: float, strike: float, years: float, iv: float, right: str, rate: float = MODEL_RATE) -> float:
    if min(spot, strike, years, iv) <= 0:
        raise ValueError("spot, strike, years and iv must be above 0")
    sd = iv * math.sqrt(years)
    d1 = (math.log(spot / strike) + (rate + 0.5 * iv * iv) * years) / sd
    d2 = d1 - sd
    disc = strike * math.exp(-rate * years)
    if right.upper() == "CALL":
        return spot * _ncdf(d1) - disc * _ncdf(d2)
    return disc * _ncdf(-d2) - spot * _ncdf(-d1)


def years_to(expiry: str, today: dt.date) -> float:
    """Calendar years to expiry; the expiry day counts as half a day (same rule as gate_pitch)."""
    return (max((dt.date.fromisoformat(str(expiry)[:10]) - today).days, 0) + 0.5) / 365.0


def min_expiry(today: dt.date, horizon_days: int) -> dt.date:
    """The earliest expiry the call wants: the horizon (calendar days) plus the buffer."""
    return today + dt.timedelta(days=int(horizon_days) + DTE_BUFFER_DAYS)


def _stamp_ct(value):
    """The chain time stamp (epoch seconds) as Central Time text; anything else stays as sent."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return output.iso_ct(dt.datetime.fromtimestamp(value, dt.timezone.utc))
    return value


def _row(pair: dict, right: str, expiry: dict, today: dt.date) -> dict | None:
    o = pair.get("Call" if right == "CALL" else "Put") or {}
    strike = num(o.get("strikePrice"))
    if strike is None:
        return None
    bid, ask = num(o.get("bid")), num(o.get("ask"))
    mid = (bid + ask) / 2 if bid is not None and ask is not None and ask >= bid and ask > 0 else None
    greeks = o.get("OptionGreeks") if isinstance(o.get("OptionGreeks"), dict) else {}
    iv = num(greeks.get("iv"))
    if iv is not None and iv > 5:  # a percent number
        iv /= 100
    return {
        "expiry": expiry["date"], "dte": (dt.date.fromisoformat(expiry["date"]) - today).days, "strike": strike, "right": right,
        "bid": bid, "ask": ask, "mid": r2(mid) if mid is not None else None,
        "spreadUsd": r2((ask - bid) * OPTION_MULTIPLIER) if mid is not None else None,
        "spreadPct": r2((ask - bid) / mid * 100) if mid else None,
        "delta": num(greeks.get("delta")), "iv": iv, "theta": num(greeks.get("theta")),
        "openInterest": num(o.get("openInterest")), "volume": num(o.get("volume")),
        "asOf": _stamp_ct(expiry.get("timeStamp")), "quoteType": expiry.get("quoteType"),
    }


def rows_of(expiries: list[dict], right: str, today: dt.date) -> list[dict]:
    out = []
    for exp in expiries:
        for pair in exp.get("pairs") or []:
            row = _row(pair, right, exp, today)
            if row:
                out.append(row)
    return out


def pick(rows: list[dict], strike: float | None = None, expiry: str | None = None) -> tuple[dict | None, list[dict], str]:
    """-> (chosen row, up to 2 neighbour strikes, why). Woden's strike/expiry win; else the first expiry, |delta| nearest DELTA_PICK."""
    if expiry:
        rows = [r for r in rows if r["expiry"] == expiry]
    elif rows:
        first = min(r["expiry"] for r in rows)
        rows = [r for r in rows if r["expiry"] == first]
    if not rows:
        return None, [], "no contract rows"
    if strike is not None:
        hit = [r for r in rows if abs(r["strike"] - strike) < 1e-6]
        if not hit:
            return None, [], f"strike {strike:g} is not in the chain"
        chosen, why = hit[0], "strike named by Woden"
    else:
        usable = [r for r in rows if r["delta"] is not None and r["mid"]]
        if not usable:
            return None, [], "no row has a delta and a bid/ask"
        chosen = min(usable, key=lambda r: (abs(abs(r["delta"]) - DELTA_PICK), r["spreadPct"] if r["spreadPct"] is not None else 1e9))
        why = f"|delta| nearest {DELTA_PICK:g}"
    by_strike = sorted(rows, key=lambda r: r["strike"])
    i = by_strike.index(chosen)
    near = [by_strike[j] for j in (i - 1, i + 1) if 0 <= j < len(by_strike)]
    return chosen, near, why


def value_at(row: dict, stock_price: float, today: dt.date) -> float | None:
    """Model price of the contract with the stock at `stock_price`, today's time left, the chain IV. None = no IV."""
    iv = row.get("iv")
    if not iv or iv <= 0 or not stock_price or stock_price <= 0:
        return None
    try:
        return bs_price(stock_price, row["strike"], years_to(row["expiry"], today), iv, row["right"])
    except ValueError:
        return None


def details(row: dict, spot: float, horizon_days: int, realized_vol: float | None, target: float | None, cut: float | None, today: dt.date) -> dict:
    """The option line facts: days to expiry vs the horizon, IV vs realized move, spread cost, breakeven, model values."""
    d = dict(row)
    d["horizonDays"] = horizon_days
    d["dteVsHorizon"] = f"{row['dte']} days to expiry vs a horizon of {horizon_days} days"
    prem = row["mid"]
    sign = 1 if row["right"] == "CALL" else -1
    if prem is not None:
        be = row["strike"] + sign * prem
        d["breakeven"] = r2(be)
        d["breakevenMovePct"] = r2((be / spot - 1) * 100) if spot else None
    iv = row.get("iv")
    t = max(row["dte"], 1) / 365.0
    if iv:
        d["impliedMovePct"] = r2(iv * math.sqrt(t) * 100)
    if realized_vol:
        d["realizedVolPct"] = r2(realized_vol * 100)
        d["realizedMovePct"] = r2(realized_vol * math.sqrt(t) * 100)
    d["ivVsRealized"] = (
        f"IV {iv * 100:.1f}% vs {realized_vol * 100:.1f}% realized (20 sessions)" if iv and realized_vol else "not checked: IV or realized vol missing"
    )
    d["modelValueAtCut"] = r2(value_at(row, cut, today)) if cut else None
    d["modelValueAtTarget"] = r2(value_at(row, target, today)) if target else None
    d["model"] = "Black-Scholes, European, q 0, rate 4%, chain IV, today's time left"
    return d
