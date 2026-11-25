"""Live fix at send (v2 lane L5, design 6.1).

Before a Woden message goes out, compare each price and day % in it with a fresh E*TRADE pull.
- A stale number is replaced with the live number. The replaced spot gets the mark "(live)".
- `Company (TICKER)` means the ticker in the parentheses. A letter inside `S&P` is never a ticker (fix M3, 11/25).
- A quote that fails the sanity check (`quotecheck`), or a live price more than 15% from the written price, is not
  used. A % with no price that is more than 5 points from the live % is not used either. The written text stays, and
  the log names the symbol and the reason.
- A quote with price = prior close and 0.0% is not used. E*TRADE sends such rows overnight with the close of the
  session before (11/25 01:33 CT: SPY 722.29 +0.0% stamped 11/24 15:00; the 11/24 close was 718.78).
- After the close, a number that equals the regular session close is right: the after-hours price does not replace it.
- When the text and the tape disagree (text says "selling", SPY is up; or the reverse) a code line
  "SPY UP 4.7% today at $722.29 (live, 07:58 CT)" is added under the status line.
- The message always goes out. Any failure here (no quotes, bad text, an error) returns the text unchanged.

Standard library only. No network call unless `fetch_quotes` runs. Read only: quotes in, text out.
Use from send_checked.py (flag --live-fix) or as `python -m woden_data.livefix --file msg.txt`.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import quotecheck

DEFAULT_ETRADE_EXE = "C:/Users/you/Documents/dev/code/woden-tools/.venv/Scripts/woden-etrade.exe"
BATCH = 25  # symbols per `woden-etrade quotes` call (25 until L1 raises it to 50)
PRICE_TOL = 0.005  # a price within 0.5% of the live price is fresh
PCT_TOL = 0.3  # a day % within 0.3 points of the live % is fresh
# A message is minutes old when it is sent. A live price this far from the written one is another instrument (11/24:
# "P" $92.18 replaced "RSP" $214.41, 57% away), so it is not used.
MAX_PRICE_JUMP = 0.15
MAX_PCT_JUMP = 5.0  # the same rule for a % written with no price, in points
TAPE_MIN = 1.0  # the tape line needs a SPY move of at least this many %
MARK = "(live)"
BARE_PRICE_OK = {"VIX"}  # only an index level may be written without "$"
PCT_FROM_BARS = {"VIX": "^VIX"}  # the day % of these comes from the daily bars (Yahoo), not from E*TRADE previousClose
DEFAULT_DATA_EXE = "C:/Users/you/Documents/dev/code/woden-tools/.venv/Scripts/woden-data.exe"
MAX_PRIOR_GAP_DAYS = 4  # prior close must be the last session: 1 day, 3 over a weekend, 4 over a holiday weekend

# not tickers (words, zones, data names)
NOT_SYMBOLS = {"CT", "ET", "EST", "EDT", "AM", "PM", "GDP", "PCE", "CPI", "PPI", "FOMC", "NFP", "EPS", "ATR", "RSI",
               "IV", "OI", "DTE", "USD", "ETF", "IPO", "CEO", "CFO", "SEC", "FED", "ADR", "YTD", "BMO", "AMC", "PUT",
               "PUTS", "CALL", "CALLS", "NO", "NOW", "ARMED", "BLIND", "MACD", "SMA", "EMA", "MA", "VS", "OK",
               "AI", "US", "EU", "UK", "EV"}
TICKER_IN_PARENS = re.compile(r"[A-Z]{1,5}(?:\.[A-Z])?")

# `Company (TICKER)` or `TICKER (Name)`, then `[label] [$price] [·] [**+x.x%**]`: the price or the % must touch the
# ticker or its closing parenthesis. `&` joins words: "S&P" holds no ticker "S" or "P".
CLAIM = re.compile(
    r"""(?:
            \(\s*(?P<psym>[A-Z]{1,5}(?:\.[A-Z])?)\s*\)
          | (?<![\w$.\-&])(?P<sym>[A-Z]{1,5})(?![\w&])
            (?:\s*\((?P<name>[^)]{0,60})\))?
        )
        (?P<label>\s+(?:pre-?market|premarket|after-?hours|futures|now|last)\b)?
        \s*
        (?:(?P<price>\$\s?\d[\d,]*(?:\.\d+)?|(?<=\s)\d[\d,]*\.\d+(?!\s?%))(?![\d/]))?
        (?P<mid>\s*[·,:\-–]?\s*)
        (?P<pct>\*{0,2}[+\-−–]?\d+(?:\.\d+)?\s?%\*{0,2})?""",
    re.X)
REF_COST = re.compile(r"\s*(?:vs\.?|versus|since|of)\s+(?:cost|your|entry|account|11/)", re.I)
PROSE_PCT = re.compile(r"\s+(?:under|over|above|below|from|off|away|of|higher|lower|more|less)\b", re.I)
BID_ASK_NEXT = re.compile(r"\s*/")
# a price followed by one of these words is a strike, a target or a level, not today's price
NOT_A_QUOTE_NEXT = re.compile(r"\s*(?:strike|calls?|puts?|target|cost|entry|stop|support|resistance)\b", re.I)

# a past-tense frame ("after the selling", "since the selloff") is not a claim about today
_PAST = r"(?<!after the )(?<!after )(?<!following the )(?<!since the )(?<!end of the )(?<!from the )"
DOWN_WORDS = re.compile(_PAST + r"\b(?:sell(?:ing|-?off)|falling|sliding|plung\w+|bleed\w*|tumbl\w+|crash\w*)\b", re.I)
UP_WORDS = re.compile(_PAST + r"\b(?:rall(?:y|ies|ied)|bounc\w+|gap(?:ped|s)?\s+up|surg\w+|soar\w+|climb\w+|buyers)\b", re.I)
NOT_DIRECTION = re.compile(r"\b(?:insider|insiders)\s+sell\w*|\bsell\s+(?:price|level)\b", re.I)
INDEX_OR_MARKET = re.compile(r"\b(?:SPY|QQQ|IWM|DIA|SMH|RSP|VIX|market|futures|stocks?|tape)\b", re.I)


def _now_ct() -> datetime:
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo("America/Chicago"))
    except Exception:  # no tzdata: US rule (DST from the 2nd Sunday of March to the 1st Sunday of November, 02:00 local)
        utc = datetime.now(timezone.utc)

        def nth_sunday(year: int, month: int, n: int) -> datetime:
            first = datetime(year, month, 1, tzinfo=timezone.utc)
            return first + timedelta(days=(6 - first.weekday()) % 7 + 7 * (n - 1))
        start = nth_sunday(utc.year, 3, 2).replace(hour=8)  # 02:00 CST = 08:00 UTC
        end = nth_sunday(utc.year, 11, 1).replace(hour=7)  # 02:00 CDT = 07:00 UTC
        return utc.astimezone(timezone(timedelta(hours=-5 if start <= utc < end else -6)))


@dataclass
class Claim:
    sym: str
    line: int
    start: int  # offset of the whole match in the line
    price: tuple[int, int, float, str] | None = None  # (start, end, value, raw) offsets in the line
    pct: tuple[int, int, float, str] | None = None
    label: str = ""
    label_span: tuple[int, int] | None = None


@dataclass
class Fix:
    sym: str
    what: str  # "price" | "pct"
    old: str
    new: str
    line: int


@dataclass
class Result:
    text: str
    changed: bool = False
    fixes: list[Fix] = field(default_factory=list)
    checked: int = 0  # claims compared with a live number
    fresh: int = 0  # claims that were already right
    missing: list[str] = field(default_factory=list)  # symbols with no live quote
    rejected: dict = field(default_factory=dict)  # {symbol: why its live quote was not used}; also listed in `missing`
    tape_line: str | None = None
    symbols: list[str] = field(default_factory=list)
    seconds: float = 0.0
    priors: dict = field(default_factory=dict)  # {"VIX": {"date","close","source"} | None} used for the % of PCT_FROM_BARS
    note: str = ""  # why nothing ran, or the fetch failure

    def summary(self) -> str:
        bits = [f"{self.checked} numbers checked", f"{len(self.fixes)} replaced"]
        if self.tape_line:
            bits.append("tape line added")
        if self.missing:
            bits.append("no live quote: " + ", ".join(self.missing))
        if self.note:
            bits.append(self.note)
        return "livefix: " + "; ".join(bits)


def _num(raw: str) -> float:
    return float(raw.replace("$", "").replace(",", "").replace("%", "").replace("*", "").replace("−", "-")
                 .replace("–", "-").replace(" ", ""))


def find_claims(text: str) -> list[Claim]:
    """Every `SYM [(Name)] [$price] [x%]` claim in the message. The title (line 1) is skipped.

    Skipped on purpose: option lines (bid/ask pairs, strikes, "calls"), a % that is vs cost or the account, share counts."""
    claims: list[Claim] = []
    for n, raw in enumerate(text.split("\n")):
        if n == 0 or not raw.strip():
            continue
        for m in CLAIM.finditer(raw):
            sym = m.group("psym") or m.group("sym")
            name = (m.group("name") or "").strip()
            if TICKER_IN_PARENS.fullmatch(name) and name not in NOT_SYMBOLS:
                sym = name  # "MKS (MKSI)": the first word is the company, the ticker is in the parentheses
            if sym in NOT_SYMBOLS:
                continue
            price_m, pct_m = m.group("price"), m.group("pct")
            if not price_m and not pct_m:
                continue
            if price_m and not price_m.lstrip().startswith("$") and sym not in BARE_PRICE_OK:
                price_m = None  # "QQQ 10.9% under": a bare number is not a price
            if not price_m and not pct_m:
                continue
            if price_m and BID_ASK_NEXT.match(raw, m.end("price")):
                continue  # "bid/ask $26.66/$26.68"
            if price_m and NOT_A_QUOTE_NEXT.match(raw, m.end("price")):
                continue  # "(GME) $30 calls", "$33 target"
            claim = Claim(sym=sym, line=n, start=m.start(), label=(m.group("label") or "").strip().lower())
            if m.group("label"):
                claim.label_span = (m.start("label"), m.end("label"))
            if price_m:
                claim.price = (m.start("price"), m.end("price"), _num(price_m), price_m)
            if pct_m:
                tail = raw[m.end("pct"):]
                core = pct_m.strip("*")
                bare_prose = not price_m and "**" not in pct_m  # "QQQ 10.9% under": prose, not a day move
                if not REF_COST.match(tail) and not PROSE_PCT.match(tail) and not bare_prose:
                    claim.pct = (m.start("pct"), m.end("pct"), _num(core), pct_m)
            if claim.price or claim.pct:
                claims.append(claim)
    return claims


# --- fresh pull -------------------------------------------------------------------------------------------------

def parse_quote(item: dict) -> dict | None:
    """One E*TRADE quote item -> {"price","pct","prev","time","session","source"} or None when it has no price."""
    all_ = item.get("All") if isinstance(item.get("All"), dict) else {}
    ext = all_.get("ExtendedHourQuoteDetail") if isinstance(all_.get("ExtendedHourQuoteDetail"), dict) else None
    status = str(item.get("quoteStatus") or "")
    ext_open = bool(ext) and str(ext.get("quoteStatus") or "") in ("EH_BEFORE_OPEN", "EH_OPEN") \
        or status.startswith("EH_") and status != "EH_CLOSED"
    if ext_open and ext and isinstance(ext.get("lastPrice"), (int, float)):
        price, pct, t = ext["lastPrice"], ext.get("percentChange"), ext.get("timeOfLastTrade")
        session = "extended"
    else:
        price, pct, t = all_.get("lastTrade"), all_.get("changeClosePercentage"), item.get("dateTimeUTC")
        session = "closed" if status in ("CLOSING", "") else "regular"
    if not isinstance(price, (int, float)) or price <= 0:
        return None
    prev = all_.get("previousClose")
    if not isinstance(pct, (int, float)) and isinstance(prev, (int, float)) and prev:
        pct = (price / prev - 1) * 100
    out = {"price": float(price), "pct": float(pct) if isinstance(pct, (int, float)) else None,
           "prev": prev, "time": t, "session": session, "status": status, "source": "E*TRADE quotes"}
    last, last_pct = all_.get("lastTrade"), all_.get("changeClosePercentage")
    if session == "extended" and isinstance(t, (int, float)) and isinstance(last, (int, float)) and last > 0 \
            and datetime.fromtimestamp(t, _now_ct().tzinfo).hour >= 15:  # after the close, not pre-market
        out["close"] = {"price": float(last), "pct": float(last_pct) if isinstance(last_pct, (int, float)) else None}
    return out


def fetch_quotes(symbols: list[str], timeout: float = 25.0, exe: str | None = None) -> tuple[dict, str]:
    """{symbol: parsed quote} and a note ("" = ok). One `woden-etrade quotes` call per 25 symbols. Never raises."""
    exe = exe or os.environ.get("WODEN_ETRADE_EXE") or DEFAULT_ETRADE_EXE
    out: dict[str, dict] = {}
    note = ""
    saved = os.environ.get("WODEN_LIVEFIX_QUOTES_FILE")  # test seam: a saved `woden-etrade quotes` JSON reply
    if saved:
        try:
            data = json.loads(Path(saved).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            return {}, f"saved quotes unreadable ({type(exc).__name__})"
        for item in (data.get("data") or {}).get("quotes") or []:
            q = parse_quote(item) if isinstance(item, dict) else None
            if q:
                out[str(item.get("symbol", "")).upper()] = q
        return {s: out[s] for s in symbols if s in out}, ""
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME")}
    for i in range(0, len(symbols), BATCH):
        chunk = symbols[i:i + BATCH]
        try:
            proc = subprocess.run([exe, "quotes", *chunk], capture_output=True, timeout=timeout, env=env)
            data = json.loads(proc.stdout.decode("utf-8", errors="replace") or "{}")
        except subprocess.TimeoutExpired:
            note = f"quote pull timed out after {timeout:g}s"
            continue
        except (OSError, ValueError) as exc:
            note = f"quote pull failed ({type(exc).__name__})"
            continue
        # `partial_data` = some symbol is unknown. The other quotes are good and are used (11/24 18:00: one unknown
        # name dropped the whole pull, so no number was checked).
        if not data.get("ok") and data.get("error") != "partial_data":
            note = f"quote pull refused: {str(data.get('error') or 'error')[:60]}"
            continue
        for item in (data.get("data") or {}).get("quotes") or []:
            q = parse_quote(item) if isinstance(item, dict) else None
            if q:
                out[str(item.get("symbol", "")).upper()] = q
    return out, note


# --- the fix ----------------------------------------------------------------------------------------------------

def _check_view(q: dict) -> dict:
    """A parsed quote in the shape `quotecheck` reads."""
    t = q.get("time")
    day = datetime.fromtimestamp(t, _now_ct().tzinfo).date().isoformat() if isinstance(t, (int, float)) else None
    return {"price": q.get("price"), "prev": q.get("prev"), "pct": q.get("pct"), "day": day,
            "basis": "extended" if q.get("session") == "extended" else "regular"}


def _rolled(q: dict) -> bool:
    """True when the quote carries no day move at all: price = prior close and 0.0%."""
    return q.get("pct") == 0 and q.get("prev") == q.get("price")


def _matches_close(c: Claim, close: dict) -> bool:
    """True when every number of the claim equals the regular session close."""
    if c.price is not None and abs(c.price[2] / close["price"] - 1) > PRICE_TOL:
        return False
    return c.pct is None or (close.get("pct") is not None and abs(c.pct[2] - close["pct"]) <= PCT_TOL)


def _fmt_price(value: float, raw: str) -> str:
    dollar = "$" if raw.lstrip().startswith("$") else ""
    body = f"{value:,.2f}" if "," in raw else f"{value:.2f}"
    return dollar + body


def _fmt_pct(value: float, raw: str) -> str:
    if abs(value) < 0.05:
        value = 0.0  # never "-0.0%"
    plain = raw.strip("*")
    signed = plain.lstrip().startswith(("+", "-", "−", "–")) or value < 0
    num = f"{value:+.1f}" if signed and value != 0 else f"{value:.1f}"
    stars_l = len(raw) - len(raw.lstrip("*"))
    stars_r = len(raw) - len(raw.rstrip("*"))
    return "*" * stars_l + num + "%" + "*" * stars_r


def tape_word(pct: float) -> str:
    return "UP" if pct >= TAPE_MIN else "DOWN" if pct <= -TAPE_MIN else "FLAT"


def disagrees(text: str, spy_pct: float) -> bool:
    """True when the market words of the text contradict the SPY move.

    Reads the status line (first bold line) and the plain, non-bullet lines before the second heading.
    Bullets are data lines and are not read."""
    scan: list[str] = []
    bold_seen = 0
    for raw in text.split("\n")[1:]:
        line = raw.strip()
        if not line:
            continue
        if re.match(r"^\*\*.+\*\*$", line) and not line.startswith("**👉"):
            bold_seen += 1
            if bold_seen >= 3:  # status line + first heading are read; stop at the second heading
                break
            scan.append(line)
        elif not re.match(r"^(?:•|-)\s", line):
            scan.append(line)
    area = NOT_DIRECTION.sub(" ", " ".join(scan))
    if not INDEX_OR_MARKET.search(area):
        return False
    if spy_pct >= TAPE_MIN:
        return bool(DOWN_WORDS.search(area))
    if spy_pct <= -TAPE_MIN:
        return bool(UP_WORDS.search(area))
    return False


def _insert_tape(text: str, line: str) -> str:
    """Put the tape line in its own paragraph after the status line (or after the title when there is none)."""
    lines = text.split("\n")
    at = 1
    if len(lines) > 1 and re.match(r"^\*\*.+\*\*$", lines[1].strip()) and (len(lines) == 2 or not lines[2].strip()):
        at = 2  # the status line stays in place; the tape paragraph goes after it
    head = lines[:at]
    rest = lines[at:]
    while rest and not rest[0].strip():
        rest.pop(0)
    return "\n".join(head + ["", line, ""] + rest)


def fetch_bars(symbol: str, timeout: float = 25.0) -> list[dict]:
    """Daily bars [{"date","close"}] of a Yahoo symbol from `woden-data bars` (cached in var/data.sqlite). [] on any failure."""
    saved = os.environ.get("WODEN_LIVEFIX_BARS_FILE")  # test seam: {"^VIX": [{"date":..., "close":...}]}
    try:
        if saved:
            return list(json.loads(Path(saved).read_text(encoding="utf-8")).get(symbol) or [])
        exe = os.environ.get("WODEN_DATA_EXE") or DEFAULT_DATA_EXE
        env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME")}
        proc = subprocess.run([exe, "bars", symbol, "--range", "1y"], capture_output=True, timeout=timeout, env=env)
        data = json.loads(proc.stdout.decode("utf-8", errors="replace") or "{}")
        return list((data.get("data") or {}).get("bars") or []) if data.get("ok") else []
    except Exception:
        return []


def prior_close(sym: str, quote: dict, bars_fn, now: datetime | None = None) -> dict | None:
    """The close of the session before the session of the live print: {"date","close","source"} or None (= MISSING).

    The session of the print is the CT date of the quote time. The prior bar must be the last session: at most
    MAX_PRIOR_GAP_DAYS calendar days before it. A bar with a zero or missing close does not count."""
    ysym = PCT_FROM_BARS[sym]
    t = quote.get("time")
    tz = (now or _now_ct()).tzinfo
    day = datetime.fromtimestamp(t, tz).date() if isinstance(t, (int, float)) else (now or _now_ct()).date()
    prior = None
    for bar in bars_fn(ysym):
        try:
            d = datetime.strptime(str(bar["date"]), "%Y-%m-%d").date()
            close = float(bar["close"])
        except (KeyError, TypeError, ValueError):
            continue
        if d < day and close > 0 and (prior is None or d > prior[0]):
            prior = (d, close)
    if prior is None or (day - prior[0]).days > MAX_PRIOR_GAP_DAYS:
        return None
    return {"date": prior[0].isoformat(), "close": prior[1], "source": f"yahoo_chart {ysym} daily bars"}


def fix_text(text: str, quotes: dict[str, dict] | None = None, fetch=None, now: datetime | None = None,
             timeout: float = 25.0, bars_fn=None) -> Result:
    """Compare the numbers in `text` with fresh quotes. Returns the fixed text. Never raises, never refuses.

    quotes: a ready {SYMBOL: parse_quote()} map (tests). fetch: a function(symbols, timeout) -> (map, note)."""
    t0 = time.monotonic()
    res = Result(text=text)
    try:
        claims = find_claims(text)
        wanted = sorted({c.sym for c in claims} | {"SPY"})
        res.symbols = wanted
        note = ""
        if quotes is None:
            quotes, note = (fetch or fetch_quotes)(wanted, timeout)
        res.note = note
        lines = text.split("\n")
        edits: dict[int, list[tuple[int, int, str]]] = {}
        marked: set[tuple[int, int]] = set()
        priors: dict[str, dict | None] = res.priors
        bad = quotecheck.screen({s: _check_view(q) for s, q in quotes.items()})
        for c in claims:
            q = quotes.get(c.sym)
            why = bad.get(c.sym)
            at_close = bool(q and q.get("close") and _matches_close(c, q["close"]))
            if q and not why and not at_close and c.price is not None and c.sym not in BARE_PRICE_OK \
                    and abs(q["price"] / c.price[2] - 1) > MAX_PRICE_JUMP:
                why = (f"bad quote: live ${q['price']:,.2f} is {abs(q['price'] / c.price[2] - 1) * 100:.0f}% from the "
                       f"written {c.price[3].strip()} (limit {MAX_PRICE_JUMP:.0%})")
            pct_only = c.price is None and c.pct is not None and c.sym not in PCT_FROM_BARS
            if q and not why and not at_close and pct_only and q.get("pct") is not None \
                    and abs(q["pct"] - c.pct[2]) > MAX_PCT_JUMP:
                why = (f"bad quote: live {q['pct']:+.1f}% is {abs(q['pct'] - c.pct[2]):.1f} points from the written "
                       f"{c.pct[3].strip('*')} (limit {MAX_PCT_JUMP:g})")
            if q and not why and not at_close and _rolled(q):
                why = f"bad quote: no day move (price {q['price']:,.2f} = prior close, 0.0%), a rolled-over row"
            if why:
                res.rejected[c.sym] = why
            if not q or why:
                if c.sym not in res.missing:
                    res.missing.append(c.sym)
                continue
            res.checked += 1
            if at_close:
                res.fresh += 1
                continue
            last_end = None
            changed = False
            if c.price is not None:
                s, e, val, raw = c.price
                if abs(val / q["price"] - 1) > PRICE_TOL:
                    new = _fmt_price(q["price"], raw)
                    edits.setdefault(c.line, []).append((s, e, new))
                    if c.label_span and q["session"] != "extended" and c.label in ("pre-market", "premarket", "after-hours", "afterhours"):
                        edits[c.line].append((c.label_span[0], c.label_span[1], ""))  # "pre-market" would now be wrong
                    res.fixes.append(Fix(c.sym, "price", raw.strip(), new, c.line + 1))
                    last_end, changed = e, True
                elif c.pct is None:
                    last_end = e
            if c.pct is not None and c.sym in PCT_FROM_BARS:
                # the % is live level / prior-session close - 1; the close comes from the daily bars, not from E*TRADE
                if c.sym not in priors:
                    priors[c.sym] = prior_close(c.sym, q, bars_fn or fetch_bars, now)
                prior = priors[c.sym]
                s, e, val, raw = c.pct
                live_pct = (q["price"] / prior["close"] - 1) * 100 if prior else None
                if live_pct is None:
                    new = "*" * (len(raw) - len(raw.lstrip("*"))) + "MISSING" + "*" * (len(raw) - len(raw.rstrip("*")))
                    stale = changed  # a % beside a replaced level is never kept
                else:
                    new = _fmt_pct(live_pct, raw)
                    stale = changed or abs(val - live_pct) > PCT_TOL
                if stale:
                    edits.setdefault(c.line, []).append((s, e, new))
                    res.fixes.append(Fix(c.sym, "pct", raw.strip("*"), new.strip("*"), c.line + 1))
                    last_end, changed = e, True
            elif c.pct is not None and q.get("pct") is not None:
                s, e, val, raw = c.pct
                if abs(val - q["pct"]) > PCT_TOL:
                    new = _fmt_pct(q["pct"], raw)
                    edits.setdefault(c.line, []).append((s, e, new))
                    res.fixes.append(Fix(c.sym, "pct", raw.strip("*"), new.strip("*"), c.line + 1))
                    last_end, changed = e, True
            if changed:
                marked.add((c.line, last_end))
            else:
                res.fresh += 1
        for n, spans in edits.items():
            line = lines[n]
            for s, e, new in sorted(spans, reverse=True):
                tail = " " + MARK if (n, e) in marked else ""
                line = line[:s] + new + tail + line[e:]
            lines[n] = line
        new_text = "\n".join(lines)
        if res.rejected:
            shown = "; ".join(f"{s} not used: {why}" for s, why in sorted(res.rejected.items()))
            res.note = f"{res.note}; {shown}" if res.note else shown
        spy = None if "SPY" in bad else quotes.get("SPY")
        if spy and spy.get("pct") is not None and disagrees(new_text, spy["pct"]):
            when = (now or _now_ct()).strftime("%H:%M CT")
            word = tape_word(spy["pct"])
            line = f"SPY {word} {abs(spy['pct']):.1f}% today at ${spy['price']:,.2f} (live, {when})"
            if f"SPY {word} {abs(spy['pct']):.1f}%" not in new_text:
                new_text = _insert_tape(new_text, line)
                res.tape_line = line
        res.text = new_text
        res.changed = new_text != text
    except Exception as exc:  # the message must go out
        res.text, res.changed, res.fixes, res.tape_line = text, False, [], None
        res.note = f"fix skipped ({type(exc).__name__})"
    res.seconds = round(time.monotonic() - t0, 2)
    return res


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    ap = argparse.ArgumentParser(description="Live fix at send: compare a message with fresh E*TRADE quotes.")
    ap.add_argument("--file", help="message file (default: stdin)")
    ap.add_argument("--json", action="store_true", help="print the result as JSON")
    ap.add_argument("--quotes-json", help="read the quote map from this JSON file instead of a live pull (tests)")
    args = ap.parse_args(argv)
    raw = open(args.file, "rb").read() if args.file else sys.stdin.buffer.read()
    text = raw.decode("utf-8-sig", errors="replace").replace("\r\n", "\n")
    quotes = json.loads(Path(args.quotes_json).read_text(encoding="utf-8")) if args.quotes_json else None
    res = fix_text(text, quotes=quotes)
    if args.json:
        print(json.dumps({"changed": res.changed, "checked": res.checked, "fresh": res.fresh, "missing": res.missing,
                          "rejected": res.rejected,
                          "fixes": [f.__dict__ for f in res.fixes], "tape_line": res.tape_line,
                          "symbols": res.symbols, "seconds": res.seconds, "note": res.note,
                          "text": res.text}, ensure_ascii=False))
    else:
        print(res.text)
        print(res.summary(), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
