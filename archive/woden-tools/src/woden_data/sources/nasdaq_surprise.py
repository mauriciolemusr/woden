"""Nasdaq earnings surprise per company: reported EPS against the consensus forecast, last four quarters."""

from datetime import datetime

from ..core import CacheInfo, Context
from ..errors import SourceError
from ._util import fetch_checked, parse_number

SOURCE = "nasdaq_earnings_surprise"
URL = "https://api.nasdaq.com/api/company/{symbol}/earnings-surprise"
TTL = 1800


def _date(text) -> str | None:
    try:
        return datetime.strptime(str(text).strip(), "%m/%d/%Y").date().isoformat()
    except ValueError:
        return None


def parse(data) -> list[dict]:
    """Rows newest first: fiscalQtrEnd, dateReported (ISO), epsActual, epsConsensus, surprisePct. Raise SourceError on a new shape."""
    body = data.get("data") if isinstance(data, dict) else None
    table = body.get("earningsSurpriseTable") if isinstance(body, dict) else None
    rows = table.get("rows") if isinstance(table, dict) else None
    if not isinstance(rows, list):
        raise SourceError("Nasdaq earnings surprise reply has no rows list (the shape changed)")
    out = []
    for raw in rows:
        if not isinstance(raw, dict):
            continue
        try:
            out.append(
                {
                    "fiscalQtrEnd": raw.get("fiscalQtrEnd"),
                    "dateReported": _date(raw.get("dateReported")),
                    "epsActual": parse_number(raw.get("eps")),
                    "epsConsensus": parse_number(raw.get("consensusForecast")),
                    "surprisePct": parse_number(raw.get("percentageSurprise")),
                }
            )
        except ValueError:
            continue
    out.sort(key=lambda r: r["dateReported"] or "", reverse=True)
    return out


def load(ctx: Context, symbol: str) -> tuple[list[dict], CacheInfo]:
    return fetch_checked(ctx, URL.format(symbol=symbol.lower()), None, source=SOURCE, ttl=TTL, parse=parse)
