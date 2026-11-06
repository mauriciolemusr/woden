"""Woden research validator. No model, no network. Python stdlib only.

Checks that a research file (or a fresh-eyes review file, or a draft pitch) has every required
section with real content: numbers, dates and tool asOf stamps. Exits 1 and lists what
is missing, so a thin file can never reach Mauricio.

Usage (pass native C:/ paths):
  python -I scripts/validate_research.py FILE [FILE ...]          research files
  python -I scripts/validate_research.py --review FILE              fresh-eyes review file (--critic = alias)
  python -I scripts/validate_research.py --present SYM [--research F --review-file F] [--pitch F]
        PRESENTER GATE: research PASS + verdict PLAY, review PASS + AGREE/ADJUST, both
        written after the last regular close before now (younger than 1 session).
  python -I scripts/validate_research.py --pitch FILE               draft Telegram pitch
  add --json for machine output.

TICKER-FIRST (2026-11-06, P0 item 2): a research file with a fenced ```json verdict block (design 2b) or a
'VEHICLE:' line (design 2c) is validated as a vehicle-neutral file: section 0, '## Thesis', the JSON
verdict, ONE vehicle line (SHARES n @ limit | CALL K exp | PUT K exp | NONE -- because ...). A review with
its own JSON verdict block is validated the same way. Any other file uses the 12-section option rules.
The section names below are the contract. They are copied in research_prompt.md,
skills/project/woden-ops/references/play-gate.md and scripts/critic_brief.md;
change all four together.

TOP-DOWN (2026-11-02 10:15, Mauricio "Yes and verify it and start using it today"):
  research: '## 0. Market and sector fit' comes first: Stance (PRESS/SELECTIVE/DEFEND), Sector
            (<ETF> LEADING/IMPROVING/WEAKENING/LAGGING), Side, Market fit + Sector fit (WITH/AGAINST).
            AGAINST either needs 'Reason:' or the verdict must be NO.
  review:   blind sections 0-2 (fit, live data, independent view) come first, then the comparison,
            then AGREE / ADJUST / DISAGREE with an independent probability (gap >= 15 pts explained).
  pitch:    line 1 carries the stance word and the sector label.
"""
import argparse, datetime as dt, glob, json, os, re, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import topdown_common as td  # noqa: E402  (section 0 contract, shared with gate_pitch + governance_audit)

ROOT = "C:/Users/you/AppData/Local/hermes/profiles/woden"
DAILY = ROOT + "/workspace/research/daily"

ASOF = re.compile(r"(?:asOf|as of)\s*[:=]?\s*\(?\s*(\d{4}-\d{2}-\d{2})[T ](\d{1,2}:\d{2})", re.I)
DATE = re.compile(r"\b(\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}(?:/\d{2,4})?)\b")
NUM = re.compile(r"(?<![A-Za-z])[-+]?\$?\d+(?:,\d{3})*(?:\.\d+)?%?")
PCT = re.compile(r"[-+]?\d+(?:\.\d+)?\s*%")
BIDASK = re.compile(r"\d+\.\d{2}\s*/\s*\d+\.\d{2}")
PLACEHOLDER = re.compile(r"\b(TBD|TODO|FIXME|not pulled|time[- ]?box(?:ed)?|fill in|placeholder)\b|<[A-Za-z_ ]{2,30}>|\bXX+\b", re.I)
NOT_TICKERS = set("CT ET AMC BMO IV RV RSI SMA EMA MACD ATR EPS FCF OI CEO CFO SEC IR US USA ATM OTM ITM BS ETF AH PM AM YOY QOQ TTM GAAP NO PLAY WATCH KEEP FIX KILL CALL PUT VIX VWAP BE DTE PT EW API LNG EBITDA CAPEX OK MA ID NA PE EV Q1 Q2 Q3 Q4 FY GDP CPI FOMC HV C P PDF PNG UTC EDT CDT".split())


def sections(text):
    """Split markdown on '## ' headings -> list of (heading, body)."""
    out, cur, buf = [], None, []
    for line in text.splitlines():
        if line.startswith("## "):
            if cur is not None:
                out.append((cur, "\n".join(buf)))
            cur, buf = line[3:].strip(), []
        elif cur is not None:
            buf.append(line)
    if cur is not None:
        out.append((cur, "\n".join(buf)))
    return out


def find(secs, pat):
    for h, b in secs:
        if re.search(pat, h, re.I):
            return b
    return None


def nums(s):
    return len(NUM.findall(s))


def need(errs, name, cond, msg):
    if not cond:
        errs.append(f"[{name}] {msg}")


def common(errs, name, body, min_chars=150, min_nums=3, asof=True):
    need(errs, name, len(body.strip()) >= min_chars, f"too thin ({len(body.strip())} chars, need {min_chars})")
    need(errs, name, nums(body) >= min_nums, f"needs real numbers (found {nums(body)}, need {min_nums})")
    if asof:
        need(errs, name, ASOF.search(body), "no tool asOf stamp (write 'asOf 2026-10-29T15:43 CT' or the tool's ISO asOf)")
    m = PLACEHOLDER.search(body)
    need(errs, name, not m, f"placeholder / skipped-data text: '{m.group(0) if m else ''}'")


def has(body, *pats):
    return all(re.search(p, body, re.I) for p in pats)


def label(body, lab, min_len=15):
    m = re.search(r"^\s*[-*]?\s*\**(?:" + lab + r")\**\s*:\s*(?P<v>.+)$", body, re.I | re.M)
    return bool(m and len(m.group("v").strip()) >= min_len)


def tickers_with_moves(body, sym):
    found = set()
    for line in body.splitlines():
        if not PCT.search(line):
            continue
        for t in re.findall(r"\b[A-Z]{1,5}\b", line):
            if t != sym and t not in NOT_TICKERS:
                found.add(t)
    return found


# ---------------------------------------------------------------- research file
RESEARCH_SECTIONS = [
    ("1. Regime", r"regime"),
    ("2. Fundamentals", r"fundamental"),
    ("3. Technicals", r"technical"),
    ("4. Sentiment and flow", r"sentiment"),
    ("5. News (last 5 sessions)", r"news"),
    ("6. Peers / related stocks", r"peer|related"),
    ("7. Chain (both sides, 2 expiries)", r"chain"),
    ("8. Play type", r"play type"),
    ("9. Thesis", r"^\s*\d*\.?\s*thesis"),
    ("10. Performance memory", r"performance|memory"),
    ("11. Probability", r"probab"),
    ("12. Verdict", r"verdict"),
]


def header_meta(text):
    sym = None
    m = re.search(r"^#\s+([A-Z][A-Z.\-]{0,6})\s*\(", text, re.M)
    if m:
        sym = m.group(1)
    w = re.search(r"^\s*[-*]?\s*\**(?:Written|Finished)\**\s*:\s*(\d{4}-\d{2}-\d{2})[ T](\d{1,2}:\d{2})\s*CT", text, re.M | re.I)
    written = dt.datetime.strptime(w.group(1) + " " + w.group(2), "%Y-%m-%d %H:%M") if w else None
    return sym, written


def check_research_legacy(text):
    errs = []
    sym, written = header_meta(text)
    need(errs, "header", sym, "first heading must be '# SYM (Company) ...'")
    need(errs, "header", written, "needs 'Written: YYYY-MM-DD HH:MM CT'")
    need(errs, "header", re.search(r"market\s*(state)?\s*:\s*(pre|open|closed|after)", text, re.I), "needs 'Market: pre|open|closed|after-hours'")
    e0, s0 = td.check_section0(text)
    secs = sections(text)
    get = {n: find(secs, p) for n, p in RESEARCH_SECTIONS}
    for n, b in get.items():
        need(errs, n, b is not None, "section missing (heading '## " + n + "')")
    sym = sym or "?"

    b = get["1. Regime"]
    if b is not None:
        common(errs, "1. Regime", b, 150, 4)
        need(errs, "1. Regime", has(b, r"\bSPY\b", r"\bQQQ\b"), "needs SPY and QQQ vs their SMAs")
        need(errs, "1. Regime", has(b, r"\bVIX\b"), "needs VIX")
        need(errs, "1. Regime", re.search(r"regime-latest", b, re.I), "must cite workspace/regime/regime-latest.md (or say 'regime-latest.md MISSING')")
        need(errs, "1. Regime", re.search(r"sector|XL[A-Z]|SMH", b, re.I), "needs the sector ETF state")

    b = get["2. Fundamentals"]
    if b is not None:
        common(errs, "2. Fundamentals", b, 150, 3)
        need(errs, "2. Fundamentals", re.search(r"woden-data fundamentals|sec_companyfacts|10-Q|10-K", b, re.I), "needs woden-data fundamentals (SEC facts) output")
        need(errs, "2. Fundamentals", label(b, r"(Key metric|Market is pricing)"), "needs 'Key metric:' (for earnings: the metric the market is pricing this week)")

    b = get["3. Technicals"]
    if b is not None:
        common(errs, "3. Technicals", b, 200, 8)
        for t, p in [("SMA20", r"SMA\s?20"), ("SMA50", r"SMA\s?50"), ("SMA200", r"SMA\s?200"), ("RSI", r"\bRSI"),
                     ("MACD", r"MACD"), ("ext_atr (ATR from SMA20)", r"ext_atr|ATR (?:above|below|from|over)|\bATR\b.*SMA\s?20"),
                     ("support", r"support"), ("resistance", r"resistance"), ("volume", r"volume|vol ratio"),
                     ("chart read (woden-data chart PNG)", r"chart")]:
            need(errs, "3. Technicals", re.search(p, b, re.I), f"needs {t}")

    b = get["4. Sentiment and flow"]
    if b is not None:
        common(errs, "4. Sentiment and flow", b, 150, 4)
        need(errs, "4. Sentiment and flow", re.search(r"stocktwits|apewisdom|reddit|woden-data sentiment", b, re.I), "needs woden-data sentiment (StockTwits/ApeWisdom/Reddit)")
        need(errs, "4. Sentiment and flow", re.search(r"\bOI\b|open interest|unusual|vol/OI|skew", b, re.I), "needs options flow (OI, volume vs OI, skew)")
        need(errs, "4. Sentiment and flow", re.search(r"insider", b, re.I), "needs the insider table (woden.db insider_filings)")

    b = get["5. News (last 5 sessions)"]
    if b is not None:
        common(errs, "5. News (last 5 sessions)", b, 200, 5, asof=False)
        dated = [l for l in b.splitlines() if DATE.search(l) and len(l.strip()) > 20]
        need(errs, "5. News (last 5 sessions)", len(dated) >= 5, f"needs 5 dated session lines (found {len(dated)})")
        moves = [l for l in dated if PCT.search(l)]
        need(errs, "5. News (last 5 sessions)", len(moves) >= 4, f"each session line needs the day's % move + the reason (found {len(moves)} with a %)")

    b = get["6. Peers / related stocks"]
    if b is not None:
        common(errs, "6. Peers / related stocks", b, 150, 4, asof=False)
        peers = tickers_with_moves(b, sym)
        need(errs, "6. Peers / related stocks", len(peers) >= 2, f"needs 2+ peer tickers with % moves (found {sorted(peers)})")
        need(errs, "6. Peers / related stocks", re.search(r"react|catalyst|report|same", b, re.I), "needs how peers reacted to the same catalyst this week")

    b = get["7. Chain (both sides, 2 expiries)"]
    if b is not None:
        common(errs, "7. Chain (both sides, 2 expiries)", b, 300, 12)
        need(errs, "7. Chain (both sides, 2 expiries)", has(b, r"\bcalls?\b|\d\s?C\b", r"\bputs?\b|\d\s?P\b"), "needs BOTH calls and puts")
        exps = set(re.findall(r"\b\d{4}-\d{2}-\d{2}\b", b)) | set(m.lower() for m in re.findall(r"\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s?\d{1,2}\b", b))
        need(errs, "7. Chain (both sides, 2 expiries)", len(exps) >= 2, "needs 2 expiries")
        for t, p in [("IV", r"\bIV\b"), ("realized vol (RV)", r"\bRV|realized"), ("implied move", r"implied move"),
                     ("historical moves", r"histor"), ("breakeven", r"breakeven|break-even|\bBE\b"),
                     ("typical move", r"typical|avg move|average move|avg \|move"), ("theta/day", r"theta")]:
            need(errs, "7. Chain (both sides, 2 expiries)", re.search(p, b, re.I), f"needs {t}")
        need(errs, "7. Chain (both sides, 2 expiries)", len(BIDASK.findall(b)) >= 2, "needs live bid/ask quotes (e.g. 4.15/4.75)")

    b = get["8. Play type"]
    if b is not None:
        common(errs, "8. Play type", b, 100, 2, asof=False)
        need(errs, "8. Play type", re.search(r"run-?up|hold-?through|swing|drift|reversal", b, re.I), "name the type: run-up / hold-through / swing / drift / reversal")
        need(errs, "8. Play type", label(b, "Evidence", 20), "needs 'Evidence:' with numbers")

    b = get["9. Thesis"]
    if b is not None:
        common(errs, "9. Thesis", b, 120, 1, asof=False)
        for lab in ("Catalyst", "Proof metric", "Invalidation"):
            need(errs, "9. Thesis", label(b, lab), f"needs '{lab}:'")
        need(errs, "9. Thesis", DATE.search(b), "the catalyst needs a date")

    b = get["10. Performance memory"]
    if b is not None:
        common(errs, "10. Performance memory", b, 120, 2, asof=False)
        need(errs, "10. Performance memory", re.search(r"perf-digest", b, re.I), "must cite workspace/data/perf-digest.md rows (or say 'perf-digest.md MISSING')")
        if re.search(r"perf-digest\.md\s+MISSING", b, re.I):
            need(errs, "10. Performance memory", re.search(r"setup_scorecard|pick_outcomes", b, re.I), "perf-digest missing: use setup_scorecard.md / woden.db pick_outcomes rows instead")
        need(errs, "10. Performance memory", re.search(r"\bn\s*=\s*\d+", b), "needs sample sizes (n=)")

    b = get["11. Probability"]
    if b is not None:
        common(errs, "11. Probability", b, 120, 1, asof=False)
        need(errs, "11. Probability", re.search(r"Probability\**\s*:\s*~?\s*\d{1,3}\s*%", b, re.I), "needs 'Probability: NN%' (a number, not 'medium')")
        need(errs, "11. Probability", label(b, "For", 20), "needs 'For:' reasons")
        need(errs, "11. Probability", label(b, "Against", 30), "needs 'Against:' (the honest case against)")
        need(errs, "11. Probability", not re.search(r"\b(medium|high|low)\s+conviction\b", b, re.I), "state a probability, not 'medium conviction'")

    b = get["12. Verdict"]
    if b is not None:
        common(errs, "12. Verdict", b, 60, 1, asof=False)
        m = re.search(r"Verdict\**\s*:\s*\**\s*(PLAY|WATCH|NO)\b", b)
        need(errs, "12. Verdict", m, "needs 'Verdict: PLAY|WATCH|NO'")
        v = m.group(1) if m else None
        if v == "PLAY":
            need(errs, "12. Verdict", re.search(r"\d+(\.\d+)?\s?(C|P|call|put)\b", b, re.I) and re.search(r"\b\d{4}-\d{2}-\d{2}\b|(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s?\d{1,2}", b), "PLAY needs the exact contract (strike + C/P + expiry)")
            need(errs, "12. Verdict", label(b, "Limit", 3) and not re.search(r"limit[^\n]*\bat (the )?ask\b", b, re.I), "PLAY needs 'Limit:' at mid or lower (never at the ask)")
            need(errs, "12. Verdict", label(b, "Stop", 10), "PLAY needs 'Stop:' logic (level + $ loss)")
            need(errs, "12. Verdict", label(b, "Exit", 10), "PLAY needs 'Exit:' plan (target from chart / event timing)")
            need(errs, "12. Verdict", not re.search(r"straddle|strangle", b, re.I), "single-leg calls/puts only")
        if v == "NO":
            need(errs, "12. Verdict", label(b, "Why", 30), "NO needs 'Why:' (data says no, here's why)")
        if v == "WATCH":
            need(errs, "12. Verdict", label(b, "Becomes a play if", 15), "WATCH needs 'Becomes a play if:' (a thesis condition, not a news chase)")
    vm = re.search(r"Verdict\**\s*:\s*\**\s*(PLAY|WATCH|NO)\b", get["12. Verdict"] or "")
    if s0 is not None and vm and vm.group(1) == "NO":
        # going against without a reason is allowed only when the verdict already is NO
        e0 = [x for x in e0 if "needs 'Reason:'" not in x]
    if s0 is not None:
        need(errs, "0. Market and sector fit", len(s0["body"].strip()) >= 80, "too thin (state stance, sector label, side, fit and the evidence)")
    errs = e0 + errs
    stamps = set(ASOF.findall(text))
    need(errs, "global", len(stamps) >= 5, f"needs 5+ distinct tool asOf stamps across the file (found {len(stamps)})")
    verdict = None
    if get["12. Verdict"]:
        m = re.search(r"Verdict\**\s*:\s*\**\s*(PLAY|WATCH|NO)\b", get["12. Verdict"])
        verdict = m.group(1) if m else None
    fit = {k: s0.get(k) for k in ("stance", "label", "etf", "side", "market_fit", "sector_fit", "against")} if s0 else None
    return errs, {"symbol": sym, "written": written, "verdict": verdict, "fit": fit}


# ---------------------------------------------------------------- ticker-first (vehicle-neutral) files
# 2026-11-06 (P0 item 2; design explore-B-design-2026-11-05.md 2a/2b/2c): one file per ticker. It carries
# a thesis, a machine verdict (fenced JSON block, 2b) and ONE vehicle line (2c). The same gate then
# serves shares (EQ) and options (OPTN). A file WITHOUT the JSON block and the VEHICLE line is still
# validated by the 12-section option rules above (unchanged).
FENCE = re.compile(r"```[ \t]*json[ \t]*\n(.*?)```", re.S | re.I)
VEHICLE_LINE = re.compile(r"^\s*[-*]?\s*\**VEHICLE\**\s*:\s*\**\s*(SHARES|CALL|PUT|NONE)\b(?P<rest>.*)$", re.I | re.M)
ISO_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
V2_STATUS = ("ACT_NOW", "ARMED", "NO")
V2_DIRECTION = ("LONG", "SHORT", "NONE")
V2_HORIZON = ("days", "weeks", "months", "quarters")
STATUS_TO_VERDICT = {"ACT_NOW": "PLAY", "ARMED": "WATCH", "NO": "NO"}


def verdict_block(text):
    """First fenced json block that has a "direction" key -> (dict or None, error or None)."""
    for m in FENCE.finditer(text):
        raw = m.group(1)
        if not re.search(r'"direction"', raw):
            continue
        try:
            obj = json.loads(raw)
        except ValueError as e:
            return None, "verdict JSON block does not parse: %s" % str(e)[:80]
        if not isinstance(obj, dict):
            return None, "verdict JSON block must be an object"
        return obj, None
    return None, None


def is_v2(text):
    obj, err = verdict_block(text)
    return obj is not None or err is not None or bool(VEHICLE_LINE.search(text))


def _is_num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def check_verdict_json(v, sym):
    """Design 2b schema. Returns a list of error strings."""
    errs = []
    n = "verdict JSON"
    for k in ("sym", "direction", "conviction_pct", "horizon", "entry_zone", "invalidation", "targets",
              "expected_move_pct", "catalysts", "status"):
        need(errs, n, k in v, "missing key '%s'" % k)
    if errs:
        return errs
    need(errs, n, str(v["sym"]).upper() == (sym or "?"), "sym %r != the file's symbol %r" % (v["sym"], sym))
    need(errs, n, v["direction"] in V2_DIRECTION, "direction must be one of %s" % "/".join(V2_DIRECTION))
    need(errs, n, _is_num(v["conviction_pct"]) and 0 <= v["conviction_pct"] <= 100, "conviction_pct must be a number 0-100")
    h = v["horizon"]
    need(errs, n, isinstance(h, dict) and h.get("type") in V2_HORIZON and isinstance(h.get("target_date"), str)
         and ISO_DAY.match(h["target_date"]) and isinstance(h.get("why"), str) and len(h["why"].strip()) >= 15,
         "horizon needs type (%s), target_date YYYY-MM-DD and why (15+ chars)" % "/".join(V2_HORIZON))
    z = v["entry_zone"]
    need(errs, n, isinstance(z, list) and len(z) == 2 and all(_is_num(x) and x > 0 for x in z) and z[0] <= z[1],
         "entry_zone must be [low, high] positive numbers")
    inv = v["invalidation"]
    need(errs, n, isinstance(inv, dict) and any(isinstance(x, (str, int, float)) and str(x).strip() for x in inv.values()),
         "invalidation must be an object with at least one level or fundamental condition")
    t = v["targets"]
    need(errs, n, isinstance(t, list) and all(_is_num(x) and x > 0 for x in t) and (v["direction"] == "NONE" or len(t) >= 1),
         "targets must be a list of positive numbers (1+ unless direction is NONE)")
    need(errs, n, _is_num(v["expected_move_pct"]), "expected_move_pct must be a number")
    c = v["catalysts"]
    need(errs, n, isinstance(c, list) and all(isinstance(x, dict) and isinstance(x.get("date"), str) and ISO_DAY.match(x["date"])
                                              and str(x.get("what", "")).strip() for x in c),
         "catalysts must be a list of {date YYYY-MM-DD, what}")
    need(errs, n, v["status"] in V2_STATUS, "status must be one of %s" % "/".join(V2_STATUS))
    if v["status"] == "ARMED":
        tr = v.get("trigger")
        need(errs, n, isinstance(tr, dict) and tr.get("type") and _is_num(tr.get("level")),
             "ARMED needs a machine 'trigger' {type, level} (no trigger = it is a NO)")
    return errs


def parse_vehicle(text):
    """The ONE vehicle line (design 2c). Returns (vehicle dict or None, errors).

    VEHICLE: SHARES 1 @ 95.50 -- because <reason>
    VEHICLE: CALL 142 2026-12-18 [x2] [@ 4.10] -- because <reason>
    VEHICLE: PUT 90 2026-12-18 -- because <reason>
    VEHICLE: NONE -- because <reason>
    """
    m = VEHICLE_LINE.search(text)
    if not m:
        return None, ["[vehicle] needs one line 'VEHICLE: SHARES n @ limit | CALL K exp | PUT K exp | NONE -- because <the 2-3 inputs that decided>'"]
    kind, rest = m.group(1).upper(), m.group("rest")
    errs, veh = [], None
    because = re.search(r"\bbecause\b\s*(.*)$", rest, re.I)
    if not because or len(because.group(1).strip()) < 15:
        errs.append("[vehicle] the line needs 'because <15+ chars>' (the inputs that decided the vehicle)")
    head = rest[: because.start()] if because else rest
    head = head.strip(" \t-—–:|")
    if kind == "SHARES":
        s = re.match(r"^(\d+)\s*(?:sh(?:ares?)?)?\s*@\s*\$?(\d+(?:\.\d+)?)\b", head, re.I)
        if not s or int(s.group(1)) < 1 or float(s.group(2)) <= 0:
            errs.append("[vehicle] SHARES needs a whole share count and a limit: 'SHARES 1 @ 95.50'")
        else:
            veh = {"type": "EQ", "qty": int(s.group(1)), "limit": float(s.group(2))}
    elif kind in ("CALL", "PUT"):
        s = re.match(r"^\$?(\d+(?:\.\d+)?)\s+(\d{4}-\d{2}-\d{2})(?:\s*[x×]\s*(\d+))?(?:\s*@\s*\$?(\d+(?:\.\d+)?))?\s*$", head, re.I)
        if not s or float(s.group(1)) <= 0:
            errs.append("[vehicle] %s needs strike and expiry as 'CALL 142 2026-12-18' (optional 'x2', '@ limit')" % kind)
        else:
            veh = {"type": "OPTN", "right": kind, "strike": float(s.group(1)), "expiry": s.group(2),
                   "qty": int(s.group(3) or 1)}
            if s.group(4):
                veh["limit"] = float(s.group(4))
    else:
        veh = {"type": "NONE"}
    return (veh if not errs else None), errs


def check_research_v2(text):
    errs = []
    sym, written = header_meta(text)
    need(errs, "header", sym, "first heading must be '# SYM (Company) ...'")
    need(errs, "header", written, "needs 'Written: YYYY-MM-DD HH:MM CT'")
    need(errs, "header", re.search(r"market\s*(state)?\s*:\s*(pre|open|closed|after)", text, re.I), "needs 'Market: pre|open|closed|after-hours'")
    e0, s0 = td.check_section0(text)
    secs = sections(text)
    vjson, jerr = verdict_block(text)
    if jerr:
        errs.append("[verdict JSON] " + jerr)
    elif vjson is None:
        errs.append("[verdict JSON] needs the machine verdict: a fenced ```json block (design 2b: sym, direction, conviction_pct, horizon, entry_zone, invalidation, targets, expected_move_pct, catalysts, status)")
    else:
        errs += check_verdict_json(vjson, sym)
    veh, verrs = parse_vehicle(text)
    errs += verrs
    b = find(secs, r"^\s*(\d+\.?\s*)?thesis")
    need(errs, "Thesis", b is not None, "section missing (heading '## Thesis')")
    if b is not None:
        common(errs, "Thesis", b, 200, 2, asof=False)
        for lab in ("Catalyst", "Invalidation"):
            need(errs, "Thesis", label(b, lab), "needs '%s:'" % lab)
        need(errs, "Thesis", label(b, "Against", 30), "needs 'Against:' (the honest case against, 30+ chars)")
        need(errs, "Thesis", DATE.search(b), "the catalyst needs a date")
    stamps = set(ASOF.findall(text))
    need(errs, "global", len(stamps) >= 3, "needs 3+ distinct tool asOf stamps across the file (found %d)" % len(stamps))
    # cross checks: verdict JSON <-> vehicle <-> section 0
    if isinstance(vjson, dict) and not jerr:
        d, st = vjson.get("direction"), vjson.get("status")
        vt = (veh or {}).get("type")
        if veh:
            if st == "ACT_NOW":
                need(errs, "vehicle", vt != "NONE" and d != "NONE", "status ACT_NOW needs a direction and a vehicle (not NONE)")
            if st == "NO":
                need(errs, "vehicle", vt == "NONE", "status NO needs 'VEHICLE: NONE'")
            if vt == "EQ":
                need(errs, "vehicle", d == "LONG", "SHARES needs direction LONG (cash account: no shorting; a bearish view is PUT or NONE)")
            if vt == "OPTN":
                need(errs, "vehicle", (veh["right"] == "CALL") == (d == "LONG") and d in ("LONG", "SHORT"),
                     "CALL needs direction LONG and PUT needs direction SHORT")
            if d == "NONE":
                need(errs, "vehicle", vt == "NONE", "direction NONE needs 'VEHICLE: NONE'")
        if s0 is not None and s0.get("side") and d in ("LONG", "SHORT"):
            need(errs, "0. Market and sector fit", (s0["side"] == "call") == (d == "LONG"),
                 "Side %s does not match direction %s (write 'Side: call' for a long thesis, 'put' for a short one; for shares add '(long)')" % (s0["side"], d))
        if st == "NO" and s0 is not None:
            e0 = [x for x in e0 if "needs 'Reason:'" not in x]
    if s0 is not None:
        need(errs, "0. Market and sector fit", len(s0["body"].strip()) >= 80, "too thin (state stance, sector label, side, fit and the evidence)")
    errs = e0 + errs
    fit = {k: s0.get(k) for k in ("stance", "label", "etf", "side", "market_fit", "sector_fit", "against")} if s0 else None
    status = vjson.get("status") if isinstance(vjson, dict) else None
    return errs, {"symbol": sym, "written": written, "verdict": STATUS_TO_VERDICT.get(status), "fit": fit,
                  "vehicle": veh, "format": "v2", "status": status,
                  "direction": vjson.get("direction") if isinstance(vjson, dict) else None}


def check_research(text):
    """Dispatch: a ticker-first file (JSON verdict block or VEHICLE line) or the 12-section option file."""
    if is_v2(text):
        return check_research_v2(text)
    errs, meta = check_research_legacy(text)
    meta["format"] = "legacy"
    meta["vehicle"] = None
    return errs, meta


# ---------------------------------------------------------------- fresh-eyes review file
# Mauricio 2026-11-02 10:20: "it should be like a non biased new Frey eyes review".
# Blind first (sections 0-2 from live data, research file unopened), then compare (3), then
# AGREE / ADJUST / DISAGREE with an independent probability (4). KEEP/FIX/KILL is retired.
REVIEW_SECTIONS = [
    ("0. Market and sector fit (blind)", r"^\s*0\.?\s*market and sector"),
    ("1. Live data (blind)", r"^\s*1\.?\s*live"),
    ("2. Independent view (blind)", r"^\s*2\.?\s*independent"),
    ("3. Comparison with the research file", r"^\s*3\.?\s*compar"),
    ("4. Verdict", r"^\s*4\.?\s*verdict"),
]
REVIEW_VERDICT = re.compile(r"Verdict\**\s*:\s*\**\s*(AGREE|ADJUST|DISAGREE)\b")
OLD_CRITIC_WORDS = re.compile(r"\b(KEEP|FIX|KILL)\b|(?i:\battack(?:ing|ed|s)?\b|try to (?:break|kill))")
MIN_REVIEW_MIN = 8


def tm(s):
    return dt.datetime.strptime(s, "%Y-%m-%d %H:%M")


def pct(body, lab):
    m = re.search(r"^\s*[-*]?\s*\**" + lab + r"\**\s*:\s*~?\s*(\d{1,3})\s*%", body, re.I | re.M)
    return int(m.group(1)) if m else None


def check_critic_legacy(text):
    """Validates a fresh-eyes REVIEW file (name kept so older callers still work)."""
    errs = []
    sym, _ = header_meta(text)
    need(errs, "header", sym, "first heading must be '# SYM (Company) review ...'")
    st = re.search(r"Started\**\s*:\s*(\d{4}-\d{2}-\d{2})[ T](\d{1,2}:\d{2})\s*CT", text, re.I)
    fi = re.search(r"Finished\**\s*:\s*(\d{4}-\d{2}-\d{2})[ T](\d{1,2}:\d{2})\s*CT", text, re.I)
    need(errs, "header", st and fi, "needs 'Started: YYYY-MM-DD HH:MM CT' and 'Finished: ... CT'")
    finished = None
    if st and fi:
        a, finished = tm(st.group(1) + " " + st.group(2)), tm(fi.group(1) + " " + fi.group(2))
        mins = (finished - a).total_seconds() / 60
        need(errs, "header", mins >= MIN_REVIEW_MIN, f"review worked {mins:.0f} min; the brief requires {MIN_REVIEW_MIN}+ min of real work (never FAST)")
    need(errs, "header", re.search(r"Research file\**\s*:\s*\S+\.md", text, re.I), "needs 'Research file: <path>'")
    need(errs, "header", not re.search(r"\bFAST\b|under \d+ min", text), "'FAST' / time-boxed reviews are not allowed")
    secs = sections(text)
    get = {n: find(secs, p) for n, p in REVIEW_SECTIONS}
    for n, b in get.items():
        need(errs, n, b is not None, "section missing (heading '## " + n + "')")
    heads = [h for h, _ in secs]
    order = []
    for n, p in REVIEW_SECTIONS:
        idx = next((i for i, h in enumerate(heads) if re.search(p, h, re.I)), None)
        order.append(idx)
    if all(i is not None for i in order):
        need(errs, "order", order == sorted(order) and order[0] == 0, "blind sections 0-2 must come first, then 3. Comparison, then 4. Verdict")
    b = get["0. Market and sector fit (blind)"]
    if b is not None:
        common(errs, "0. Market and sector fit (blind)", b, 100, 1, asof=False)
        need(errs, "0. Market and sector fit (blind)", td.STANCE_RX.search(b), "needs the stance word (PRESS/SELECTIVE/DEFEND)")
        need(errs, "0. Market and sector fit (blind)", td.LABEL_RX.search(b), "needs the sector label (LEADING/IMPROVING/WEAKENING/LAGGING)")
        need(errs, "0. Market and sector fit (blind)", re.search(r"\b(WITH|AGAINST)\b", b), "needs WITH/AGAINST for market and sector")
    b = get["1. Live data (blind)"]
    if b is not None:
        common(errs, "1. Live data (blind)", b, 200, 8)
        need(errs, "1. Live data (blind)", re.search(r"5-?min|5m", b, re.I), "needs 5-minute bars (VWAP, opening range, last bar)")
        need(errs, "1. Live data (blind)", re.search(r"chain", b, re.I) and len(BIDASK.findall(b)) >= 2, "needs the live chain with bid/ask, both sides")
        need(errs, "1. Live data (blind)", has(b, r"\bcalls?\b|\d\s?C\b", r"\bputs?\b|\d\s?P\b"), "needs BOTH calls and puts")
        need(errs, "1. Live data (blind)", len(set(ASOF.findall(b))) >= 2, "needs 2+ asOf stamps (chain and bars)")
        need(errs, "1. Live data (blind)", len(tickers_with_moves(b, sym or "?")) >= 2, "needs 2+ peers with % moves")
    b = get["2. Independent view (blind)"]
    if b is not None:
        common(errs, "2. Independent view (blind)", b, 200, 6, asof=False)
        need(errs, "2. Independent view (blind)", label(b, "Direction", 3) and re.search(r"Direction\**\s*:\s*\**\s*(call|put|none)", b, re.I), "needs 'Direction: call|put|none'")
        need(errs, "2. Independent view (blind)", pct(b, "Probability") is not None, "needs its own 'Probability: NN%'")
        for lab in ("Play type", "Best contract", "Invalidation"):
            need(errs, "2. Independent view (blind)", label(b, lab, 4), f"needs '{lab}:'")
        need(errs, "2. Independent view (blind)", re.search(r"flat", b, re.I) and re.search(r"\+\s?1\s?(σ|sigma|sd)", b, re.I) and re.search(r"[-−]\s?1\s?(σ|sigma|sd)", b, re.I), "needs flat, +1 sigma and -1 sigma scenario pricing")
        need(errs, "2. Independent view (blind)", re.search(r"\bIV\b", b) and re.search(r"\$\s?[-+]?\d", b), "scenario pricing needs the IV assumption and $ P/L")
        need(errs, "2. Independent view (blind)", re.search(r"perf-digest|setup_scorecard|pick_outcomes", b, re.I) and re.search(r"\bn\s*=\s*\d+", b), "needs perf-digest rows with n=")
    b = get["3. Comparison with the research file"]
    if b is not None:
        common(errs, "3. Comparison with the research file", b, 200, 3, asof=False)
        need(errs, "3. Comparison with the research file", re.search(r"\bagree", b, re.I) or re.search(r"\bdiffer", b, re.I), "state item by item where the views AGREE and DIFFER")
        need(errs, "3. Comparison with the research file", re.search(r"market fit|stance", b, re.I) and re.search(r"sector", b, re.I), "must compare the market and sector fit")
    b = get["4. Verdict"]
    verdict = None
    if b is not None:
        m = REVIEW_VERDICT.search(b)
        need(errs, "4. Verdict", m, "needs 'Verdict: AGREE|ADJUST|DISAGREE'")
        verdict = m.group(1) if m else None
        own, theirs = pct(b, "Probability"), pct(b, "Research probability")
        need(errs, "4. Verdict", own is not None, "needs its independent 'Probability: NN%'")
        need(errs, "4. Verdict", theirs is not None, "needs 'Research probability: NN%' (the first pass's number)")
        if own is not None and theirs is not None and abs(own - theirs) >= 15:
            need(errs, "4. Verdict", label(b, "Gap", 40), f"probabilities differ by {abs(own - theirs)} points: 'Gap:' must explain it with data (40+ chars)")
        if verdict == "ADJUST":
            need(errs, "4. Verdict", re.search(r"\d+(\.\d+)?\s?(C|P|call|put)\b", b, re.I) and label(b, "Limit", 3), "ADJUST needs the exact contract and 'Limit:'")
        need(errs, "4. Verdict", label(b, "Why", 30), "needs 'Why:'")
    need(errs, "tone", not OLD_CRITIC_WORDS.search(text), "neutral review: no KEEP/FIX/KILL verdicts and no 'attack'/'try to kill' wording")
    return errs, {"symbol": sym, "written": finished, "verdict": verdict}


def check_review_v2(text):
    """Ticker-first fresh-eyes review: blind sections 0-2 (section 2 holds the same JSON verdict + its own
    VEHICLE line), then the comparison, then AGREE / ADJUST / DISAGREE with an independent probability."""
    errs = []
    sym, _ = header_meta(text)
    need(errs, "header", sym, "first heading must be '# SYM (Company) review ...'")
    st = re.search(r"Started\**\s*:\s*(\d{4}-\d{2}-\d{2})[ T](\d{1,2}:\d{2})\s*CT", text, re.I)
    fi = re.search(r"Finished\**\s*:\s*(\d{4}-\d{2}-\d{2})[ T](\d{1,2}:\d{2})\s*CT", text, re.I)
    need(errs, "header", st and fi, "needs 'Started: YYYY-MM-DD HH:MM CT' and 'Finished: ... CT'")
    finished = None
    if st and fi:
        a, finished = tm(st.group(1) + " " + st.group(2)), tm(fi.group(1) + " " + fi.group(2))
        mins = (finished - a).total_seconds() / 60
        need(errs, "header", mins >= MIN_REVIEW_MIN, f"review worked {mins:.0f} min; the brief requires {MIN_REVIEW_MIN}+ min of real work (never FAST)")
    need(errs, "header", re.search(r"Research file\**\s*:\s*\S+\.md", text, re.I), "needs 'Research file: <path>'")
    need(errs, "header", not re.search(r"\bFAST\b|under \d+ min", text), "'FAST' / time-boxed reviews are not allowed")
    secs = sections(text)
    get = {n: find(secs, p) for n, p in REVIEW_SECTIONS}
    for n, b in get.items():
        need(errs, n, b is not None, "section missing (heading '## " + n + "')")
    heads = [h for h, _ in secs]
    order = [next((i for i, h in enumerate(heads) if re.search(p, h, re.I)), None) for _, p in REVIEW_SECTIONS]
    if all(i is not None for i in order):
        need(errs, "order", order == sorted(order) and order[0] == 0, "blind sections 0-2 must come first, then 3. Comparison, then 4. Verdict")
    b = get["0. Market and sector fit (blind)"]
    if b is not None:
        common(errs, "0. Market and sector fit (blind)", b, 100, 1, asof=False)
        need(errs, "0. Market and sector fit (blind)", td.STANCE_RX.search(b), "needs the stance word (PRESS/SELECTIVE/DEFEND)")
        need(errs, "0. Market and sector fit (blind)", td.LABEL_RX.search(b), "needs the sector label (LEADING/IMPROVING/WEAKENING/LAGGING)")
        need(errs, "0. Market and sector fit (blind)", re.search(r"\b(WITH|AGAINST)\b", b), "needs WITH/AGAINST for market and sector")
    b = get["1. Live data (blind)"]
    if b is not None:
        common(errs, "1. Live data (blind)", b, 200, 6)
        need(errs, "1. Live data (blind)", re.search(r"5-?min|5m", b, re.I), "needs 5-minute bars (VWAP, opening range, last bar)")
        need(errs, "1. Live data (blind)", len(BIDASK.findall(b)) >= 1, "needs the live bid/ask of the stock (e.g. 95.40/95.46)")
        need(errs, "1. Live data (blind)", len(set(ASOF.findall(b))) >= 2, "needs 2+ asOf stamps (quote and bars)")
        need(errs, "1. Live data (blind)", len(tickers_with_moves(b, sym or "?")) >= 2, "needs 2+ peers with % moves")
    b = get["2. Independent view (blind)"]
    if b is not None:
        common(errs, "2. Independent view (blind)", b, 200, 6, asof=False)
        own_vjson, jerr = verdict_block(b)
        if jerr:
            errs.append("[2. Independent view (blind)] " + jerr)
        elif own_vjson is None:
            errs.append("[2. Independent view (blind)] needs its OWN verdict as a fenced ```json block (same schema as the research file)")
        else:
            errs += ["[2. Independent view (blind)] " + x for x in check_verdict_json(own_vjson, sym)]
        _, verrs = parse_vehicle(b)
        errs += ["[2. Independent view (blind)] " + x for x in verrs]
        need(errs, "2. Independent view (blind)", pct(b, "Probability") is not None, "needs its own 'Probability: NN%'")
        need(errs, "2. Independent view (blind)", label(b, "Invalidation", 4), "needs 'Invalidation:'")
        need(errs, "2. Independent view (blind)", re.search(r"\$\s?[-+]?\d", b), "needs the $ loss at the invalidation level")
        need(errs, "2. Independent view (blind)", re.search(r"perf-digest|setup_scorecard|pick_outcomes", b, re.I) and re.search(r"\bn\s*=\s*\d+", b), "needs perf-digest rows with n=")
    b = get["3. Comparison with the research file"]
    if b is not None:
        common(errs, "3. Comparison with the research file", b, 200, 3, asof=False)
        need(errs, "3. Comparison with the research file", re.search(r"\bagree", b, re.I) or re.search(r"\bdiffer", b, re.I), "state item by item where the views AGREE and DIFFER")
        need(errs, "3. Comparison with the research file", re.search(r"market fit|stance", b, re.I) and re.search(r"sector", b, re.I), "must compare the market and sector fit")
        need(errs, "3. Comparison with the research file", re.search(r"vehicle", b, re.I), "must compare the VEHICLE choice (shares / call / put / none)")
    b = get["4. Verdict"]
    verdict = None
    if b is not None:
        m = REVIEW_VERDICT.search(b)
        need(errs, "4. Verdict", m, "needs 'Verdict: AGREE|ADJUST|DISAGREE'")
        verdict = m.group(1) if m else None
        own, theirs = pct(b, "Probability"), pct(b, "Research probability")
        need(errs, "4. Verdict", own is not None, "needs its independent 'Probability: NN%'")
        need(errs, "4. Verdict", theirs is not None, "needs 'Research probability: NN%' (the first pass's number)")
        if own is not None and theirs is not None and abs(own - theirs) >= 15:
            need(errs, "4. Verdict", label(b, "Gap", 40), f"probabilities differ by {abs(own - theirs)} points: 'Gap:' must explain it with data (40+ chars)")
        if verdict == "ADJUST":
            _, verrs = parse_vehicle(b)
            errs += ["[4. Verdict] ADJUST needs the exact vehicle line: " + x for x in verrs]
        need(errs, "4. Verdict", label(b, "Why", 30), "needs 'Why:'")
    need(errs, "tone", not OLD_CRITIC_WORDS.search(text), "neutral review: no KEEP/FIX/KILL verdicts and no 'attack'/'try to kill' wording")
    own_veh, _ = parse_vehicle(get["2. Independent view (blind)"] or "")
    return errs, {"symbol": sym, "written": finished, "verdict": verdict, "format": "v2", "vehicle": own_veh}


def check_critic(text):
    """A review with its own JSON verdict block is ticker-first (v2); any other review uses the option rules."""
    obj, err = verdict_block(text)
    if obj is not None or err is not None:
        return check_review_v2(text)
    return check_critic_legacy(text)


check_review = check_critic


# ---------------------------------------------------------------- pitch
def check_pitch(text):
    errs = []
    lines = [l for l in text.strip().splitlines() if l.strip()]
    first = lines[0] if lines else ""
    need(errs, "pitch", td.STANCE_RX.search(first.upper()) and td.LABEL_RX.search(first.upper()),
         "line 1 must carry the market stance + sector label, e.g. 'SELECTIVE | XLV LEADING | with market + sector'")
    need(errs, "pitch", re.search(r"\b(with|against)\b", first, re.I), "line 1 must say with/against (market + sector)")
    if re.search(r"\bagainst\b", first, re.I):
        need(errs, "pitch", re.search(r"\b(because|reason|since)\b|:", first, re.I), "line 1 goes against: give the reason on that line")
    need(errs, "pitch", len(lines) <= 12, f"{len(lines)} lines; keep it to about 6-9 lines")
    for t, p in [("ticker (Company)", r"\b[A-Z]{1,6}\s*\([A-Z][^)]+\)"), ("live price + CT time", r"\$\d+(\.\d+)?[^\n]*\d{1,2}:\d{2}\s*CT"),
                 ("contract", r"\d+(\.\d+)?\s?(C|P|call|put)\b"), ("bid/ask", BIDASK.pattern), ("cost", r"cost|~\$\d"),
                 ("earnings date", r"earnings|reports?"), ("probability %", r"\d{1,3}\s*%\s*(chance|prob|odds)|(prob\w*|odds)\s*:?\s*~?\d{1,3}\s*%"),
                 ("Why:", r"^\W*why\b"), ("Risk:", r"^\W*risk\b"), ("Stop:", r"^\W*stop\b")]:
        need(errs, "pitch", re.search(p, text, re.I | re.M), f"needs {t}")
    need(errs, "pitch", re.search(r"yes\s*/\s*no\s*\??\s*$", text.strip(), re.I), "must end with a yes/no question")
    need(errs, "pitch", not re.search(r"\b(medium|high|low)\s+conviction\b", text, re.I), "use a probability, not 'medium conviction'")
    need(errs, "pitch", not re.search(r"straddle|strangle", text, re.I), "single-leg calls/puts only")
    need(errs, "pitch", not re.search(r"\bat (the )?ask\b|market order", text, re.I), "never buy at the ask / market: limit at or below mid")
    return errs


# ---------------------------------------------------------------- presenter gate
def last_close_before(now):
    """Most recent regular close (15:00 CT, weekday) strictly before now. Holidays not modelled."""
    d = now.replace(hour=15, minute=0, second=0, microsecond=0)
    if d >= now:
        d -= dt.timedelta(days=1)
    while d.weekday() >= 5:
        d -= dt.timedelta(days=1)
    return d


def newest(paths):
    paths = [p for p in paths if os.path.isfile(p)]
    return max(paths, key=os.path.getmtime) if paths else None


def locate(sym, now):
    days = sorted(glob.glob(DAILY + "/20*"), reverse=True)[:3]
    res, cri = [], []
    for d in days:
        for p in glob.glob(f"{d}/{sym}*.md"):
            b = os.path.basename(p)
            if re.fullmatch(rf"{re.escape(sym)}-(review|critic)(-\d{{4}})?\.md", b):
                cri.append(p)
            elif re.fullmatch(rf"{re.escape(sym)}(-\d{{4}})?\.md", b):
                res.append(p)
    return newest(res), newest(cri)


def present(sym, rpath, cpath, ppath, now):
    errs = []
    if not rpath or not cpath:
        a, b = locate(sym, now)
        rpath, cpath = rpath or a, cpath or b
    cutoff = last_close_before(now)
    out = {"symbol": sym, "research": rpath, "critic": cpath, "session_cutoff": cutoff.strftime("%Y-%m-%d %H:%M CT")}
    if not rpath:
        errs.append("[gate] no research file <SYM>.md in the last 3 day folders: dispatch research first")
    else:
        e, meta = check_research(open(rpath, encoding="utf-8").read())
        errs += [f"[research] {x}" for x in e]
        if meta["verdict"] != "PLAY":
            errs.append(f"[gate] research verdict is {meta['verdict']}, not PLAY: nothing to present")
        if meta["written"] and meta["written"] < cutoff:
            errs.append(f"[gate] research written {meta['written']:%Y-%m-%d %H:%M} CT is older than 1 session (cutoff {cutoff:%Y-%m-%d %H:%M} CT): re-research")
    if not cpath:
        errs.append("[gate] no review file <SYM>-review.md: dispatch the fresh-eyes review (scripts/critic_brief.md)")
    else:
        e, meta = check_critic(open(cpath, encoding="utf-8").read())
        errs += [f"[review] {x}" for x in e]
        if meta["verdict"] not in ("AGREE", "ADJUST"):
            errs.append(f"[gate] review verdict is {meta['verdict']}: do not present")
        if meta["written"] and meta["written"] < cutoff:
            errs.append(f"[gate] review finished {meta['written']:%Y-%m-%d %H:%M} CT is older than 1 session (cutoff {cutoff:%Y-%m-%d %H:%M} CT): re-run the review")
    if ppath:
        errs += check_pitch(open(ppath, encoding="utf-8").read())
    return errs, out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="*")
    ap.add_argument("--review", "--critic", dest="critic", action="store_true", help="validate the files as fresh-eyes review files (--critic = old alias)")
    ap.add_argument("--present", metavar="SYM")
    ap.add_argument("--research", dest="rpath")
    ap.add_argument("--review-file", "--critic-file", dest="cpath")
    ap.add_argument("--pitch", metavar="FILE")
    ap.add_argument("--now", help="override clock, 'YYYY-MM-DD HH:MM' CT (tests)")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    now = tm(a.now) if a.now else dt.datetime.now()
    results, bad = [], False
    if a.present:
        errs, info = present(a.present.upper(), a.rpath, a.cpath, a.pitch, now)
        results.append({"mode": "present", **info, "ok": not errs, "missing": errs})
    elif a.pitch and not a.files:
        errs = check_pitch(open(a.pitch, encoding="utf-8").read())
        results.append({"mode": "pitch", "file": a.pitch, "ok": not errs, "missing": errs})
    for f in a.files:
        if not os.path.isfile(f):
            results.append({"file": f, "ok": False, "missing": ["file not found"]}); continue
        text = open(f, encoding="utf-8", errors="replace").read()
        errs, meta = (check_critic if a.critic else check_research)(text)
        results.append({"mode": "review" if a.critic else "research", "file": f, "verdict": meta["verdict"], "ok": not errs, "missing": errs,
                        "format": meta.get("format", "legacy"), "vehicle": meta.get("vehicle"), "status": meta.get("status")})
    for r in results:
        bad |= not r["ok"]
    if a.json:
        print(json.dumps(results, indent=1, default=str))
    else:
        for r in results:
            tag = ("PRESENT-OK" if r["ok"] else "BLOCKED") if r.get("mode") == "present" else ("PASS" if r["ok"] else "FAIL")
            print(f"{tag} {r.get('file') or r.get('symbol')}" + (f" (verdict {r['verdict']})" if r.get("verdict") else ""))
            if r.get("mode") == "present":
                print(f"  research: {r.get('research')}\n  review:   {r.get('critic')}\n  session cutoff: {r.get('session_cutoff')}")
            for m in r["missing"]:
                print("  - " + m)
    if not results:
        ap.print_help()
        sys.exit(2)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
