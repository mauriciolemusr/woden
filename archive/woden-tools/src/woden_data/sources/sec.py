"""SEC EDGAR: ticker -> CIK map and XBRL company facts.

The facts reply of a large company is several MB. The cache keeps only the concepts this
tool reads (`NEEDED`), so a cache entry is small. `extract` is pure: it turns the slim facts
into the values `fundamentals` prints, so the arithmetic is testable without HTTP.

Three cases beyond a plain US filer:
- A successor registrant (XOM: new holding company CIK, old CIK 34088) is merged with its
  predecessor from `PREDECESSOR_CIKS`, so the fiscal year and the quarters join up.
- Cash and debt come from the same period end, or both items say `periodMismatch: true`.
- A foreign filer (20-F / 40-F, `ifrs-full`) is read from its annual filings only.
"""

import json
from datetime import date, timedelta

from .. import config
from ..core import CacheInfo, Context
from ..errors import NotFound, SourceError, Unavailable

SOURCE = "sec_companyfacts"
TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
TICKERS_TTL = 7 * 86400
FACTS_TTL = 86400
STALE_FILING_DAYS = 200
ANNUAL_FORMS = ("10-K", "20-F", "40-F")

# Successor CIK -> predecessor CIK. SEC `submissions` has `formerNames` (names only, no CIK),
# so a successor cannot be found by a rule: add a row here when `extract` warns about it.
PREDECESSOR_CIKS = {2115436: 34088}  # ExxonMobil Holdings Corp -> Exxon Mobil Corp

CASH = ("CashAndCashEquivalentsAtCarryingValue", "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents")
LONG_DEBT = "LongTermDebt"
LONG_DEBT_NONCURRENT = "LongTermDebtNoncurrent"
LONG_DEBT_CURRENT = "LongTermDebtCurrent"
LONG_DEBT_LEASE = "LongTermDebtAndCapitalLeaseObligations"  # XOM tags its long-term debt with this
DEBT_CURRENT = "DebtCurrent"
LONG_DEBT_ALL = "LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities"  # CVX
LONG_NOTES = "LongTermNotesPayable"  # GME
SHORT_DEBT = ("ShortTermBorrowings", "CommercialPaper")
REVENUE = ("RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "SalesRevenueNet")
SHARES = "EntityCommonStockSharesOutstanding"
NET_INCOME = ("NetIncomeLoss", "ProfitLoss")
OPERATING_CASH_FLOW = (
    "NetCashProvidedByUsedInOperatingActivities",
    "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations",
)
CAPEX = ("PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets")

# Debt recipes: (concepts that add up). The recipe whose newest period end is latest wins; a tie goes to the earlier recipe.
DEBT_RECIPES = (
    (LONG_DEBT,), (LONG_DEBT_NONCURRENT, LONG_DEBT_CURRENT), (LONG_DEBT_LEASE, DEBT_CURRENT), (LONG_DEBT_ALL,), (LONG_NOTES,),
)

IFRS = "ifrs-full:"
IFRS_CASH = (IFRS + "CashAndCashEquivalents",)
IFRS_REVENUE = (IFRS + "Revenue",)
IFRS_NET_INCOME = (IFRS + "ProfitLossAttributableToOwnersOfParent", IFRS + "ProfitLoss")
IFRS_OPERATING_CASH_FLOW = (IFRS + "CashFlowsFromUsedInOperatingActivities",)
IFRS_CAPEX = (IFRS + "PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities",)
IFRS_DEBT_RECIPES = (
    (IFRS + "Borrowings",),
    (IFRS + "LongtermBorrowings", IFRS + "CurrentPortionOfLongtermBorrowings"),
)
IFRS_NEEDED = (
    *IFRS_CASH, *IFRS_REVENUE, *IFRS_NET_INCOME, *IFRS_OPERATING_CASH_FLOW, *IFRS_CAPEX,
    *(n for recipe in IFRS_DEBT_RECIPES for n in recipe),
)

US_GAAP_NEEDED = (
    *CASH, LONG_DEBT, LONG_DEBT_NONCURRENT, LONG_DEBT_CURRENT, LONG_DEBT_LEASE, DEBT_CURRENT, LONG_DEBT_ALL, LONG_NOTES, *SHORT_DEBT, *REVENUE,
    *NET_INCOME, *OPERATING_CASH_FLOW, *CAPEX,
)
KEEP = ("start", "end", "val", "accn", "form", "filed")


# ---- loading -------------------------------------------------------------------------


def _stored(ctx: Context, key: str, ttl: float):
    if ctx.no_cache:
        return None
    return ctx.cache.get_response(key, ttl, ctx.now())


def load_cik(ctx: Context, symbol: str) -> tuple[int | None, CacheInfo]:
    """Return (CIK or None when the symbol is not in the SEC ticker file, cache info)."""
    mapping, info = load_ticker_map(ctx)
    return mapping.get(symbol.replace(".", "-")), info


def load_ticker_map(ctx: Context) -> tuple[dict[str, int], CacheInfo]:
    """Return ({TICKER: CIK}, cache info) from the SEC ticker file."""
    key = "sec_tickers_map"
    hit = _stored(ctx, key, TICKERS_TTL)
    if hit is not None:
        mapping, info = json.loads(hit[0]), CacheInfo(True, hit[1])
    else:
        raw = ctx.http.get(TICKERS_URL)
        if not isinstance(raw, dict) or not raw:
            raise SourceError("SEC ticker file has a different shape")
        mapping = {}
        for row in raw.values():
            if not isinstance(row, dict) or "ticker" not in row or "cik_str" not in row:
                raise SourceError("SEC ticker file has a different shape")
            mapping.setdefault(str(row["ticker"]).upper(), int(row["cik_str"]))
        fetched = ctx.now()
        ctx.cache.put_response(key, SOURCE, json.dumps(mapping), fetched)
        info = CacheInfo(False, fetched)
    return mapping, info


def _slim_entries(units: dict, unit: str, annual_only: bool = False) -> list[dict]:
    out = []
    for entry in units.get(unit) or []:
        if not isinstance(entry, dict) or "end" not in entry or not isinstance(entry.get("val"), (int, float)):
            continue
        row = {k: entry.get(k) for k in KEEP}
        if row["end"] and row["filed"] and row["accn"] and row["form"]:
            if annual_only and not str(row["form"]).startswith(ANNUAL_FORMS):
                continue
            out.append(row)
    return out


def _ifrs_unit(ifrs: dict) -> str | None:
    """One currency for a whole foreign filer: USD when the filer reports revenue and cash in USD, else its main currency."""
    def units_of(name):
        node = ifrs.get(name.removeprefix(IFRS))
        units = node.get("units") if isinstance(node, dict) else None
        return {u: len(v) for u, v in units.items() if isinstance(v, list) and len(u) == 3 and u.isalpha()} if isinstance(units, dict) else {}

    revenue, cash = units_of(IFRS_REVENUE[0]), units_of(IFRS_CASH[0])
    if "USD" in revenue and "USD" in cash:
        return "USD"
    return max(revenue, key=revenue.get) if revenue else (max(cash, key=cash.get) if cash else None)


def _slim_ifrs(ifrs: dict) -> tuple[dict, str | None]:
    unit = _ifrs_unit(ifrs)
    out: dict = {}
    for name in IFRS_NEEDED if unit else ():
        node = ifrs.get(name.removeprefix(IFRS))
        if isinstance(node, dict) and isinstance(node.get("units"), dict):
            entries = _slim_entries(node["units"], unit, annual_only=True)
            if entries:
                out[name] = entries
    return out, unit


def _slim(raw) -> dict:
    facts = raw.get("facts") if isinstance(raw, dict) else None
    if not isinstance(facts, dict):
        raise SourceError("SEC company facts have a different shape")
    gaap = facts.get("us-gaap") if isinstance(facts.get("us-gaap"), dict) else {}
    dei = facts.get("dei") if isinstance(facts.get("dei"), dict) else {}
    ifrs_raw = facts.get("ifrs-full") if isinstance(facts.get("ifrs-full"), dict) else {}
    ifrs, ifrs_unit = _slim_ifrs(ifrs_raw)
    slim = {
        "entityName": raw.get("entityName"), "hasUsGaap": bool(gaap), "hasIfrs": bool(ifrs_raw),
        "usGaap": {}, "ifrs": ifrs, "ifrsUnit": ifrs_unit, "dei": {},
    }
    for name in US_GAAP_NEEDED:
        node = gaap.get(name)
        if isinstance(node, dict) and isinstance(node.get("units"), dict):
            entries = _slim_entries(node["units"], "USD")
            if entries:
                slim["usGaap"][name] = entries
    node = dei.get(SHARES)
    if isinstance(node, dict) and isinstance(node.get("units"), dict):
        entries = _slim_entries(node["units"], "shares")
        if entries:
            slim["dei"][SHARES] = entries
    return slim


def load_facts(ctx: Context, cik: int) -> tuple[dict | None, CacheInfo | None]:
    """Return (slim facts, cache info). (None, None) when the CIK has no company facts (HTTP 404)."""
    key = f"sec_facts_slim4:{cik:010d}"
    hit = _stored(ctx, key, FACTS_TTL)
    if hit is not None:
        return json.loads(hit[0]), CacheInfo(True, hit[1])
    try:
        raw = ctx.http.get(FACTS_URL.format(cik=cik))
    except NotFound:
        return None, None
    slim = _slim(raw)
    fetched = ctx.now()
    ctx.cache.put_response(key, SOURCE, json.dumps(slim), fetched)
    return slim, CacheInfo(False, fetched)


# ---- cache-only backup (`fundamentals --force-fallback`) ---------------------------------
# These read the stored replies of any age and never call the network. A missing entry is an error.

ANY_AGE = 10**9  # seconds; about 31 years


def _cached_any(ctx: Context, key: str, what: str):
    hit = ctx.cache.get_response(key, ANY_AGE, ctx.now())
    if hit is None:
        raise Unavailable(f"no backup source: {what} is not in the local cache (run the command once without --force-fallback)")
    return json.loads(hit[0]), CacheInfo(True, hit[1])


def cached_cik(ctx: Context, symbol: str) -> tuple[int | None, CacheInfo]:
    mapping, info = _cached_any(ctx, "sec_tickers_map", "the SEC ticker file")
    return mapping.get(symbol.replace(".", "-")), info


def cached_company(ctx: Context, cik: int) -> tuple[dict | None, CacheInfo, list[int]]:
    """Like `load_company`, from the cache only. Return (slim, cache info, predecessor CIKs used)."""
    slim, info = _cached_any(ctx, f"sec_facts_slim4:{cik:010d}", f"the SEC company facts of CIK {cik}")
    old_cik = PREDECESSOR_CIKS.get(cik)
    if old_cik is None:
        return slim, info, []
    try:
        old, _ = _cached_any(ctx, f"sec_facts_slim4:{old_cik:010d}", f"the SEC company facts of CIK {old_cik}")
    except Unavailable:
        return slim, info, []
    return merge_slim(slim, old), info, [old_cik]


def _merge_entries(first: list[dict], second: list[dict]) -> list[dict]:
    seen, out = set(), []
    for e in [*first, *second]:
        key = (e["start"], e["end"], e["val"], e["accn"])
        if key not in seen:
            seen.add(key)
            out.append(e)
    return out


def merge_slim(slim: dict | None, old: dict) -> dict:
    """Join the facts of a successor registrant (`slim`, may be None) with its predecessor (`old`). Same concept: entries are united."""
    if slim is None:
        return {**old, "mergedFrom": []}
    merged = {**slim}
    for section in ("usGaap", "ifrs", "dei"):
        node = {**(slim.get(section) or {})}
        for name, entries in (old.get(section) or {}).items():
            node[name] = _merge_entries(node.get(name, []), entries)
        merged[section] = node
    merged["hasUsGaap"] = bool(slim.get("hasUsGaap") or old.get("hasUsGaap"))
    return merged


def load_company(ctx: Context, cik: int) -> tuple[dict | None, CacheInfo | None, list[int]]:
    """Facts of `cik`, joined with its predecessor from `PREDECESSOR_CIKS`. Return (slim, cache info, predecessor CIKs used)."""
    slim, info = load_facts(ctx, cik)
    old_cik = PREDECESSOR_CIKS.get(cik)
    if old_cik is None:
        return slim, info, []
    old, old_info = load_facts(ctx, old_cik)
    if old is None:
        return slim, info, []
    return merge_slim(slim, old), info or old_info, [old_cik]


# ---- extraction (pure) ---------------------------------------------------------------


def _d(text: str) -> date:
    return date.fromisoformat(text)


def latest(entries: list[dict]) -> dict:
    """Latest by period end, then by filed date."""
    return max(entries, key=lambda e: (e["end"], e["filed"]))


def _item(value, unit: str, concept: str, entry: dict, **more) -> dict:
    return {
        "value": value,
        "unit": unit,
        "periodEnd": entry["end"],
        "filed": entry["filed"],
        "form": entry["form"],
        "accession": entry["accn"],
        "concept": concept,
        "source": SOURCE,
        **more,
    }


def _c(name: str) -> str:
    """The concept label: a name with a taxonomy prefix stays as it is; a bare name is us-gaap."""
    return name if ":" in name else f"us-gaap:{name}"


def _stale(field: str, item: dict, today: date, warnings: list[str]) -> None:
    age = (today - _d(item["filed"])).days
    item["asOf"] = item["periodEnd"]
    item["stale"] = age > STALE_FILING_DAYS
    if item["stale"]:
        warnings.append(f"stale data: {field} comes from a filing of {item['filed']} ({age} days old)")


def pick_cash(gaap: dict, warnings: list[str], names: tuple = CASH, end: str | None = None) -> dict | None:
    """Latest cash. With `end`, only a value for that period end counts (the same-period rule)."""
    present = [n for n in names if n in gaap and (end is None or _at(gaap[n], end))]
    if not present:
        if end is None:
            warnings.append("cash: no cash concept in the SEC facts; set to null")
        return None
    # The concept with the newest period end wins; a tie goes to the earlier name in `names`.
    pick = (lambda n: latest(gaap[n])) if end is None else (lambda n: _at(gaap[n], end))
    name = max(present, key=lambda n: (pick(n)["end"], -names.index(n)))
    entry = pick(name)
    if name == CASH[1]:
        warnings.append("cash: the value includes restricted cash (the filing has no plain cash-and-equivalents value for this date)")
    return _item(entry["val"], "USD", _c(name), entry)


def _at(entries: list[dict] | None, end: str) -> dict | None:
    """The entry for this period end (latest filed when a filing restated it)."""
    found = [e for e in entries or [] if e["end"] == end]
    return max(found, key=lambda e: e["filed"]) if found else None


def build_debt(
    gaap: dict, warnings: list[str], recipes: tuple = DEBT_RECIPES, shorts: tuple = SHORT_DEBT, anchor: str | None = None
) -> dict | None:
    """Total debt from the latest period end that a debt recipe has. With `anchor`, only that period end counts."""
    options = []
    for rank, recipe in enumerate(recipes):
        if recipe[0] in gaap and (anchor is None or _at(gaap[recipe[0]], anchor)):
            end = latest(gaap[recipe[0]])["end"] if anchor is None else anchor
            options.append((end, rank, list(recipe)))
    if not options:
        if anchor is None:
            warnings.append("debt: no long-term debt concept in the SEC facts; set to null (not 0)")
        return None
    anchor, _, names = max(options, key=lambda o: (o[0], -o[1]))
    parts = []
    for name in names:
        entry = _at(gaap.get(name), anchor)
        if entry is None:
            warnings.append(f"debt: {name} has no value for {anchor}; total may be understated")
            continue
        parts.append((name, entry))
    for name in shorts:
        if name not in gaap:
            continue
        entry = _at(gaap[name], anchor)
        if entry is None:
            warnings.append(f"debt: {name} latest value is for {latest(gaap[name])['end']}, not {anchor}; not added")
            continue
        parts.append((name, entry))
    if not parts:
        warnings.append("debt: no concept has a value for the latest period end; set to null (not 0)")
        return None
    total = sum(entry["val"] for _, entry in parts)
    newest = max((e for _, e in parts), key=lambda e: e["filed"])
    return _item(
        total,
        "USD",
        "+".join(_c(n) for n, _ in parts),
        newest,
        parts=[{"concept": _c(n), "value": e["val"], "accession": e["accn"], "filed": e["filed"]} for n, e in parts],
    )


def align_cash_debt(
    gaap: dict, cash: dict | None, debt: dict | None, cash_names: tuple, debt_args: dict, warnings: list[str]
) -> tuple[dict | None, dict | None]:
    """Cash and debt must describe the same period end. Try cash at the debt date, then debt at the cash date, else flag both."""
    if cash is None or debt is None:
        return cash, debt
    if cash["periodEnd"] != debt["periodEnd"]:
        same_cash = pick_cash(gaap, [], cash_names, end=debt["periodEnd"])
        if same_cash is not None:
            warnings.append(
                f"cash: showing the value for {debt['periodEnd']} to match debt (cash for {cash['periodEnd']} was a different date)"
            )
            cash = same_cash
        else:
            found: list[str] = []
            same_debt = build_debt(gaap, found, anchor=cash["periodEnd"], **debt_args)
            if same_debt is not None:
                warnings.append(
                    f"debt: showing the value for {same_debt['periodEnd']} to match cash (the other debt date was {debt['periodEnd']})"
                )
                debt = same_debt
                warnings.extend(found)
    if cash["periodEnd"] != debt["periodEnd"]:
        ends = {"cash": cash["periodEnd"], "debt": debt["periodEnd"]}
        for item in (cash, debt):
            item["periodMismatch"] = True
            item["periodEnds"] = ends
        warnings.append(
            f"cash and debt: no common period end; cash is for {ends['cash']}, debt is for {ends['debt']} (periodMismatch: true)"
        )
        return cash, debt
    for item in (cash, debt):
        item["periodMismatch"] = False
    return cash, debt


def build_shares(dei: dict, warnings: list[str]) -> dict | None:
    entries = dei.get(SHARES)
    if not entries:
        warnings.append("sharesOutstanding: no cover-page share count in the SEC facts; set to null")
        return None
    best = latest(entries)
    same = {e["val"] for e in entries if e["end"] == best["end"] and e["filed"] == best["filed"]}
    if len(same) > 1:
        warnings.append(
            f"sharesOutstanding: {len(same)} different values for {best['end']} (share classes?); showing one"
        )
    return _item(best["val"], "shares", f"dei:{SHARES}", best)


def _near(a: date, b: date, days: int = 7) -> bool:
    return abs((a - b).days) <= days


def _ttm(entries: list[dict]) -> tuple[str, dict] | None:
    """Return (basis, parts) for one revenue concept. None when it has no full fiscal year."""
    years = [
        e for e in entries
        if e["start"] and e["form"].startswith(ANNUAL_FORMS) and 350 <= (_d(e["end"]) - _d(e["start"])).days <= 380
    ]
    if not years:
        return None
    fy = latest(years)
    ytd_list = [
        e for e in entries
        if e["start"] and e["form"].startswith("10-Q") and e["end"] > fy["end"]
        and 0 <= (_d(e["start"]) - _d(fy["end"])).days <= 7
    ]
    if not ytd_list:
        return "FY", {"fy": fy}  # the last report is the annual one: the year is the trailing twelve months
    ytd = latest(ytd_list)
    prior_list = [
        e for e in entries
        if e["start"] and e["form"].startswith("10-Q")
        and _near(_d(e["start"]), _d(ytd["start"]) - timedelta(days=365))
        and _near(_d(e["end"]), _d(ytd["end"]) - timedelta(days=365))
    ]
    if not prior_list:
        return "FY?", {"fy": fy, "ytd": ytd}  # a quarter is newer, but the year-ago value is missing
    return "TTM", {"fy": fy, "ytd": ytd, "priorYtd": max(prior_list, key=lambda e: e["filed"])}


def _period(entry: dict) -> dict:
    return {"start": entry["start"], "end": entry["end"], "value": entry["val"], "accession": entry["accn"]}


def _flow(name: str, entries: list[dict], label: str = "revenueTtm") -> tuple[dict, list[str]] | None:
    built = _ttm(entries)
    if built is None:
        return None
    basis, parts = built
    concept = _c(name)
    periods = {k: _period(v) for k, v in parts.items()}
    if basis == "TTM":
        value = parts["fy"]["val"] + parts["ytd"]["val"] - parts["priorYtd"]["val"]
        return _item(value, "USD", concept, parts["ytd"], basis="TTM", periods=periods), []
    warnings = []
    if basis == "FY?":
        warnings.append(
            f"{label}: the year-ago year-to-date value is missing; showing the last fiscal year (basis FY)"
        )
    return _item(parts["fy"]["val"], "USD", concept, parts["fy"], basis="FY", periods=periods), warnings


def build_flow(gaap: dict, names: tuple, label: str, what: str, warnings: list[str]) -> dict | None:
    """TTM of a flow concept (income statement or cash flow). The newest period end wins; a tie goes to the earlier name."""
    built = [(name, got) for name in names if (got := _flow(name, gaap.get(name, []), label)) is not None]
    if not built:
        warnings.append(f"{label}: no annual {what} concept in the SEC facts; set to null")
        return None
    name, (item, found) = max(built, key=lambda b: (b[1][0]["periodEnd"], -names.index(b[0])))
    warnings.extend(found)
    return item


def build_revenue(gaap: dict, warnings: list[str]) -> dict | None:
    return build_flow(gaap, REVENUE, "revenueTtm", "revenue", warnings)


def build_free_cash_flow(ocf: dict | None, capex: dict | None, warnings: list[str]) -> dict | None:
    """Operating cash flow minus capex, only when both TTM values cover the same period. Never guessed."""
    if ocf is None:
        warnings.append("freeCashFlowTtm: no operating cash flow; set to null")
        return None
    if capex is None:
        warnings.append("freeCashFlowTtm: no capex concept in the SEC facts; set to null (operating cash flow is NOT free cash flow)")
        return None
    if ocf["periodEnd"] != capex["periodEnd"] or ocf["basis"] != capex["basis"]:
        warnings.append(
            f"freeCashFlowTtm: operating cash flow ({ocf['basis']} to {ocf['periodEnd']}) and capex "
            f"({capex['basis']} to {capex['periodEnd']}) cover different periods; set to null"
        )
        return None
    return {
        "value": ocf["value"] - capex["value"],
        "unit": "USD",
        "periodEnd": ocf["periodEnd"],
        "filed": max(ocf["filed"], capex["filed"]),
        "form": ocf["form"],
        "accession": ocf["accession"],
        "concept": f"{ocf['concept']} - {capex['concept']}",
        "formula": "operatingCashFlowTtm - capexTtm",
        "basis": ocf["basis"],
        "source": SOURCE,
    }


def _gaap_profile() -> dict:
    return {
        "cash": CASH, "debt": {"recipes": DEBT_RECIPES, "shorts": SHORT_DEBT}, "revenue": REVENUE,
        "netIncome": NET_INCOME, "ocf": OPERATING_CASH_FLOW, "capex": CAPEX,
    }


def _ifrs_profile() -> dict:
    return {
        "cash": IFRS_CASH, "debt": {"recipes": IFRS_DEBT_RECIPES, "shorts": ()}, "revenue": IFRS_REVENUE,
        "netIncome": IFRS_NET_INCOME, "ocf": IFRS_OPERATING_CASH_FLOW, "capex": IFRS_CAPEX,
    }


def is_foreign(slim: dict) -> bool:
    """A filer with IFRS facts and no US GAAP facts (20-F / 40-F)."""
    return bool(slim.get("hasIfrs")) and not slim.get("hasUsGaap")


def _no_annual_warning(slim: dict) -> list[str]:
    """A US GAAP filer with no annual report in its facts is probably a successor registrant."""
    gaap = slim.get("usGaap") or {}
    if slim.get("mergedFrom") or not gaap:
        return []
    if any(e["form"].startswith(ANNUAL_FORMS) for entries in gaap.values() for e in entries):
        return []
    return [
        "no annual report (10-K) in the SEC facts: this may be a successor registrant; "
        "add its predecessor CIK to PREDECESSOR_CIKS in sources/sec.py"
    ]


def extract(slim: dict, today: date) -> tuple[dict, list[str]]:
    """Return ({cash, debt, sharesOutstanding, revenueTtm, netIncomeTtm, operatingCashFlowTtm, capexTtm, freeCashFlowTtm}, warnings)."""
    warnings: list[str] = []
    foreign = is_foreign(slim)
    gaap = (slim.get("ifrs") or {}) if foreign else slim["usGaap"]
    dei = slim["dei"]
    profile = _ifrs_profile() if foreign else _gaap_profile()
    ocf = build_flow(gaap, profile["ocf"], "operatingCashFlowTtm", "operating cash flow", warnings)
    capex = build_flow(gaap, profile["capex"], "capexTtm", "capex", warnings)
    cash = pick_cash(gaap, warnings, profile["cash"])
    debt = build_debt(gaap, warnings, **profile["debt"])
    cash, debt = align_cash_debt(gaap, cash, debt, profile["cash"], profile["debt"], warnings)
    values = {
        "cash": cash,
        "debt": debt,
        "sharesOutstanding": build_shares(dei, warnings),
        "revenueTtm": build_flow(gaap, profile["revenue"], "revenueTtm", "revenue", warnings),
        "netIncomeTtm": build_flow(gaap, profile["netIncome"], "netIncomeTtm", "net income", warnings),
        "operatingCashFlowTtm": ocf,
        "capexTtm": capex,
        "freeCashFlowTtm": build_free_cash_flow(ocf, capex, warnings),
    }
    if foreign:
        unit = slim.get("ifrsUnit")
        for item in values.values():
            if item is not None and item["unit"] == "USD":
                item["unit"] = unit
        warnings.append(
            f"foreign filer (IFRS, 20-F / 40-F): annual figures in {unit}; shares are the ordinary-share count, not ADS"
        )
    else:
        warnings.extend(_no_annual_warning(slim))
    for field, item in values.items():
        if item is not None:
            _stale(field, item, today, warnings)
    return values, warnings


def not_applicable_reason(slim: dict | None) -> str | None:
    if slim is None or not (slim.get("hasUsGaap") or slim.get("hasIfrs")):
        return "no SEC company facts (fund or not an SEC operating company)"
    return None


def foreign_without_values_reason(slim: dict, values: dict) -> str | None:
    """A foreign filer whose annual IFRS facts give nothing is not applicable (with the reason)."""
    if is_foreign(slim) and all(item is None for item in values.values()):
        return "foreign filer (20-F / 40-F, IFRS): no usable annual facts in the SEC company facts"
    return None


def config_check() -> None:
    config.sec_contact()  # raises the config error (exit 9) when no contact is set
