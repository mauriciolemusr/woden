"""Yahoo v7 quote with the cookie + crumb (`Client.get_crumbed`). One call reads up to 100 symbols."""

from datetime import datetime, timezone

from ..errors import SourceError

SOURCE = "yahoo_quote"
URL = "https://query1.finance.yahoo.com/v7/finance/quote"
MAX_SYMBOLS = 100

# Output key -> Yahoo key. Values are passed as sent; numbers stay numbers.
FIELDS = {
    "name": "shortName",
    "exchange": "fullExchangeName",
    "marketState": "marketState",
    "price": "regularMarketPrice",
    "change": "regularMarketChange",
    "changePct": "regularMarketChangePercent",
    "open": "regularMarketOpen",
    "dayHigh": "regularMarketDayHigh",
    "dayLow": "regularMarketDayLow",
    "previousClose": "regularMarketPreviousClose",
    "volume": "regularMarketVolume",
    "avgVolume3m": "averageDailyVolume3Month",
    "avgVolume10d": "averageDailyVolume10Day",
    "bid": "bid",
    "ask": "ask",
    "bidSize": "bidSize",
    "askSize": "askSize",
    "marketCap": "marketCap",
    "sharesOutstanding": "sharesOutstanding",
    "fiftyTwoWeekHigh": "fiftyTwoWeekHigh",
    "fiftyTwoWeekLow": "fiftyTwoWeekLow",
    "fiftyDayAverage": "fiftyDayAverage",
    "twoHundredDayAverage": "twoHundredDayAverage",
    "trailingPE": "trailingPE",
    "forwardPE": "forwardPE",
    "epsTtm": "epsTrailingTwelveMonths",
    "epsForward": "epsForward",
    "priceToBook": "priceToBook",
    "dividendYield": "dividendYield",
    "preMarketPrice": "preMarketPrice",
    "postMarketPrice": "postMarketPrice",
    "delayMinutes": "exchangeDataDelayedBy",
    "quoteSource": "quoteSourceName",
}


def params(symbols: list[str]) -> dict:
    return {"symbols": ",".join(symbols)}


def check(data) -> list[dict]:
    result = (data.get("quoteResponse") or {}).get("result") if isinstance(data, dict) else None
    if not isinstance(result, list):
        raise SourceError("Yahoo quote reply has no result list (the shape changed)")
    return [r for r in result if isinstance(r, dict) and r.get("symbol")]


def iso(stamp) -> str | None:
    if isinstance(stamp, (int, float)) and stamp > 0:
        return datetime.fromtimestamp(stamp, tz=timezone.utc).isoformat(timespec="seconds")
    return None


def row(raw: dict) -> dict:
    out = {"symbol": str(raw["symbol"]).upper()}
    for key, ykey in FIELDS.items():
        out[key] = raw.get(ykey)
    out["priceTime"] = iso(raw.get("regularMarketTime"))
    out["postMarketTime"] = iso(raw.get("postMarketTime"))
    out["preMarketTime"] = iso(raw.get("preMarketTime"))
    return out
