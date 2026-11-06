"""Top-down helpers shared by validate_research.py, gate_pitch.py and governance_audit.py.

No model, no network, stdlib only.

Owner words (fleet/decisions.md):
  2026-11-02 10:15 "Yes and verify it and start using it today" (top-down redesign: market stance ->
  sector/theme map -> stocks inside hunted sectors -> thesis states with/against market + sector ->
  portfolio check -> feedback).
  2026-11-02 10:10 "I don't want the language force if we don't trade every week that's fine. But there
  is always money to be made."

Vocabulary (written by scripts/regime.py into workspace/regime/regime-latest.md/.json):
  STANCE      PRESS | SELECTIVE | DEFEND
  SECTOR MAP  <ETF> LEADING | IMPROVING | WEAKENING | LAGGING
  HUNT LIST   the sectors/themes research hunts in

Fit definition (used everywhere; it only classifies, it never vetoes; AGAINST needs a stated reason):
  market fit : call  -> WITH in PRESS or SELECTIVE, AGAINST in DEFEND
               put   -> WITH in DEFEND or SELECTIVE, AGAINST in PRESS
  sector fit : call  -> WITH in LEADING or IMPROVING, AGAINST in WEAKENING or LAGGING
               put   -> WITH in WEAKENING or LAGGING, AGAINST in LEADING or IMPROVING
"""
import json, os, re

STANCES = ("PRESS", "SELECTIVE", "DEFEND")
LABELS = ("LEADING", "IMPROVING", "WEAKENING", "LAGGING")
STANCE_RX = re.compile(r"\b(PRESS|SELECTIVE|DEFEND)\b")
LABEL_RX = re.compile(r"\b(LEADING|IMPROVING|WEAKENING|LAGGING)\b")
ETF_RX = re.compile(r"\b(XL[A-Z]{1,2}|SMH|SOXX|IGV|XBI|IBB|KRE|KBE|XHB|ITB|XRT|XME|GDX|GDXJ|XOP|OIH|TAN|ICLN|URA|"
                    r"IYT|JETS|ARKK|IWM|IPO|HACK|CIBR|SKYY|BOTZ|FDN|IYR|VNQ|ITA|PPA|KWEB|FXI|EWZ|EWJ|EEM|"
                    r"BITO|IBIT|LIT|COPX|SIL|SLV|GLD|USO|UNG|DBA|MOO|PAVE|XAR|XSD|SOCL|BLOK|WCLD|FINX|IHI|IHF|PJP)\b")


# ------------------------------------------------------------------ regime-latest
def _md_sections(text):
    """Split on markdown headings of any level, or ALL-CAPS 'NAME:' lines -> {UPPER name: body}."""
    out, cur, buf = {}, "_top", []
    for line in text.splitlines():
        m = re.match(r"^\s*#{1,4}\s+(.+?)\s*$", line) or re.match(r"^\s*([A-Z][A-Z /&-]{3,30}):?\s*$", line)
        if m:
            out[cur] = "\n".join(buf)
            cur, buf = m.group(1).strip().upper(), []
        else:
            buf.append(line)
    out[cur] = "\n".join(buf)
    return out


def _sec(secs, key):
    for k, v in secs.items():
        if key in k:
            # STANCE heading can carry the value itself ("## STANCE: SELECTIVE")
            return k + "\n" + v
    return None


def _norm_stance(v):
    if isinstance(v, dict):
        for k in ("stance", "label", "value", "name"):
            if v.get(k):
                return _norm_stance(v[k])
        return None
    if isinstance(v, str):
        m = STANCE_RX.search(v.upper())
        return m.group(1) if m else None
    return None


def parse_regime(root):
    """Return {'stance', 'sectors': {ETF: LABEL}, 'hunt': [..], 'asof', 'source', 'problems': [..]}.
    JSON first (regime-latest.json), the .md as fallback. Never raises."""
    rdir = root.rstrip("/") + "/workspace/regime"
    out = {"stance": None, "sectors": {}, "hunt": [], "asof": None, "source": None, "problems": []}
    jf, mf = rdir + "/regime-latest.json", rdir + "/regime-latest.md"
    j = None
    if os.path.isfile(jf):
        try:
            j = json.load(open(jf, encoding="utf-8"))
        except Exception as e:
            out["problems"].append("regime-latest.json unreadable: %r" % e)
    if isinstance(j, dict):
        out["asof"] = j.get("asOfCT") or j.get("asOf") or j.get("runAt")
        for k in ("stance", "marketStance", "market_stance", "STANCE"):
            if k in j:
                out["stance"] = _norm_stance(j[k])
                if out["stance"]:
                    out["source"] = "json"
                    break
        sm = None
        for k in ("sectorMap", "sector_map", "sectorLabels", "SECTOR MAP", "sectorsMap"):
            if k in j:
                sm = j[k]
                break
        if sm is None and isinstance(j.get("sectors"), list) and any(isinstance(s, dict) and LABEL_RX.search(str(s.get("label", ""))) for s in j["sectors"]):
            sm = j["sectors"]
        if isinstance(sm, dict):
            for etf, v in sm.items():
                lab = v if isinstance(v, str) else (v or {}).get("label") if isinstance(v, dict) else None
                m = LABEL_RX.search(str(lab or "").upper())
                if m:
                    out["sectors"][etf.upper()] = m.group(1)
        elif isinstance(sm, list):
            for s in sm:
                if not isinstance(s, dict):
                    continue
                etf = s.get("etf") or s.get("ETF") or s.get("symbol")
                m = LABEL_RX.search(str(s.get("label") or s.get("state") or "").upper())
                if etf and m:
                    out["sectors"][str(etf).upper()] = m.group(1)
        for k in ("huntList", "hunt_list", "hunt", "HUNT LIST"):
            if isinstance(j.get(k), (list, dict)):
                v = j[k]
                if isinstance(v, dict):  # regime.py layout: {'calls': [...], 'puts': [...], 'turning': [...]}
                    out["hunt"] = [f"{side}:{e}" for side in ("calls", "puts", "turning") for e in (v.get(side) or [])]
                else:
                    out["hunt"] = [str(x.get("etf") or x.get("theme") or x) if isinstance(x, dict) else str(x) for x in v]
                break
    if (not out["stance"] or not out["sectors"]) and os.path.isfile(mf):
        text = open(mf, encoding="utf-8", errors="replace").read()
        secs = _md_sections(text)
        if not out["stance"]:
            b = _sec(secs, "STANCE")
            m = STANCE_RX.search(b or "")
            if m:
                out["stance"], out["source"] = m.group(1), "md"
        if not out["sectors"]:
            b = _sec(secs, "SECTOR MAP") or ""
            for line in b.splitlines():
                e, lab = ETF_RX.search(line), LABEL_RX.search(line)
                if e and lab:
                    out["sectors"].setdefault(e.group(1), lab.group(1))
        if not out["hunt"]:
            b = _sec(secs, "HUNT") or ""
            out["hunt"] = [l.strip(" -*\t") for l in b.splitlines() if l.strip(" -*\t")][:12]
        if not out["asof"]:
            m = re.search(r"as of\s+([0-9-]{10}[ T][0-9:]{4,5}[^\n)]*)", text, re.I)
            out["asof"] = m.group(1).strip() if m else None
    if not out["stance"]:
        out["problems"].append("regime-latest has no STANCE (PRESS/SELECTIVE/DEFEND)")
    if not out["sectors"]:
        out["problems"].append("regime-latest has no SECTOR MAP labels")
    return out


# ------------------------------------------------------------------ fit math
def expected_fit(side, stance=None, label=None):
    """-> (market_fit, sector_fit) as 'WITH'/'AGAINST'/None."""
    side = (side or "").lower()
    mk = sc = None
    if side in ("call", "put") and stance in STANCES:
        if side == "call":
            mk = "AGAINST" if stance == "DEFEND" else "WITH"
        else:
            mk = "AGAINST" if stance == "PRESS" else "WITH"
    if side in ("call", "put") and label in LABELS:
        up = label in ("LEADING", "IMPROVING")
        sc = "WITH" if (up == (side == "call")) else "AGAINST"
    return mk, sc


# ------------------------------------------------------------------ section 0 of a research file
SEC0_HEAD = re.compile(r"^##\s*0\.?\s*Market and sector fit\s*$", re.I | re.M)


def _lab(body, name):
    m = re.search(r"^\s*[-*]?\s*\**(?:" + name + r")\**\s*:\s*(?P<v>.+)$", body, re.I | re.M)
    return m.group("v").strip() if m else None


def section0(text):
    """Parse '## 0. Market and sector fit'. Returns dict or None when the section is absent."""
    m = SEC0_HEAD.search(text)
    if not m:
        return None
    rest = text[m.end():]
    n = re.search(r"^##\s", rest, re.M)
    body = rest[: n.start()] if n else rest
    stance_v = _lab(body, "Stance|Market stance") or ""
    sector_v = _lab(body, "Sector|Sector label|Theme") or ""
    side_v = _lab(body, "Side") or ""
    mfit_v = _lab(body, "Market fit") or ""
    sfit_v = _lab(body, "Sector fit") or ""
    reason_v = _lab(body, "Reason|Reason if against|Why against") or ""
    st = STANCE_RX.search(stance_v.upper())
    lb = LABEL_RX.search(sector_v.upper())
    etf = ETF_RX.search(sector_v.upper())
    sd = re.search(r"\b(call|put)s?\b", side_v, re.I)
    mf = re.search(r"\b(WITH|AGAINST)\b", mfit_v, re.I)
    sf = re.search(r"\b(WITH|AGAINST)\b", sfit_v, re.I)
    return {
        "body": body,
        "first": m.start() < (re.search(r"^##\s*1\.", text, re.M).start() if re.search(r"^##\s*1\.", text, re.M) else 10 ** 9),
        "stance": st.group(1) if st else None,
        "label": lb.group(1) if lb else None,
        "etf": etf.group(1) if etf else None,
        "side": sd.group(1).lower() if sd else None,
        "market_fit": mf.group(1).upper() if mf else None,
        "sector_fit": sf.group(1).upper() if sf else None,
        "reason": reason_v,
    }


def reason_ok(reason):
    r = (reason or "").strip()
    return len(r) >= 25 and not re.fullmatch(r"(n/?a|none|-+|\(.*\))", r, re.I)


def check_section0(text):
    """-> (errors list, parsed dict or None). Shared contract for validator, gate and audit."""
    errs = []
    s = section0(text)
    if s is None:
        return ["[0. Market and sector fit] section missing (heading '## 0. Market and sector fit', placed before '## 1.')"], None
    if not s["first"]:
        errs.append("[0. Market and sector fit] must come before every other section")
    if not s["stance"]:
        errs.append("[0. Market and sector fit] needs 'Stance: PRESS|SELECTIVE|DEFEND' (from regime-latest)")
    if not s["label"]:
        errs.append("[0. Market and sector fit] needs 'Sector: <ETF> LEADING|IMPROVING|WEAKENING|LAGGING'")
    if not s["side"]:
        errs.append("[0. Market and sector fit] needs 'Side: call|put' (the side this thesis takes or tested)")
    if not s["market_fit"]:
        errs.append("[0. Market and sector fit] needs 'Market fit: WITH|AGAINST'")
    if not s["sector_fit"]:
        errs.append("[0. Market and sector fit] needs 'Sector fit: WITH|AGAINST'")
    em, es = expected_fit(s["side"], s["stance"], s["label"])
    if em and s["market_fit"] and em != s["market_fit"]:
        errs.append("[0. Market and sector fit] a %s in %s is %s the market, not %s" % (s["side"], s["stance"], em, s["market_fit"]))
    if es and s["sector_fit"] and es != s["sector_fit"]:
        errs.append("[0. Market and sector fit] a %s in a %s sector is %s the sector, not %s" % (s["side"], s["label"], es, s["sector_fit"]))
    against = "AGAINST" in (s["market_fit"], s["sector_fit"], em, es)
    s["against"] = against
    if against and not reason_ok(s["reason"]):
        errs.append("[0. Market and sector fit] goes AGAINST the market or sector: needs 'Reason:' (25+ chars, the evidence that beats the stance/label), else the verdict is NO")
    return errs, s
