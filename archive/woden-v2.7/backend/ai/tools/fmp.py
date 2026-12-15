"""
Woden Trading Assistant - FMP (Financial Modeling Prep) Tool Definitions

Claude tool_use schemas and executors for market research via FMP API.
Replaces the previous Finnhub-based research tools with richer data:
  - Company news, profile, financials, SEC filings, insider transactions
  - Historical OHLCV prices (fixes previous 403 errors)
  - Earnings calendar and historical earnings
  - Analyst estimates, recommendations/grades, price targets
  - Pre-computed technical indicators (RSI, SMA, EMA, MACD, etc.)
  - Sector performance, stock screener, dividends calendar

Requires FMP_API_KEY to be set in environment/config.
"""

import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from backend.config import config

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Safe numeric converters (Fix 6)
# ---------------------------------------------------------------------------

def _safe_float(val: Any) -> float | None:
    """Convert a value to float, returning None on failure."""
    if val is None:
        return None
    try:
        return float(val)
    except (ValueError, TypeError):
        return None


def _safe_pct(val: Any) -> float | None:
    """Convert a percent value to float, returning None on failure."""
    return _safe_float(val)


# ---------------------------------------------------------------------------
# Stdlib TTL cache (Fix 7 — no cachetools dependency)
# ---------------------------------------------------------------------------

_cache: dict[str, tuple[Any, float]] = {}  # key -> (result, expires_at)


def _get_cached(key: str) -> Any:
    """Return cached value or None if missing/expired."""
    if key in _cache:
        result, expires_at = _cache[key]
        if time.time() < expires_at:
            return result
        del _cache[key]
    return None


def _set_cached(key: str, value: Any, ttl_seconds: int) -> None:
    """Store a value with TTL."""
    _cache[key] = (value, time.time() + ttl_seconds)

# ---------------------------------------------------------------------------
# Shared HTTP client
# ---------------------------------------------------------------------------

FMP_BASE_URL = "https://financialmodelingprep.com/stable"

_http_client: httpx.AsyncClient | None = None
_api_key: str | None = None


def _get_http_client() -> httpx.AsyncClient:
    """Get or create the shared async HTTP client."""
    global _http_client, _api_key
    if _http_client is None:
        _api_key = config.get("fmp.api_key")
        if not _api_key:
            raise RuntimeError(
                "FMP_API_KEY not configured. Set it in Settings > Connections."
            )
        _http_client = httpx.AsyncClient(
            base_url=FMP_BASE_URL,
            timeout=30.0,
        )
    return _http_client


def reset_http_client() -> None:
    """Reset the HTTP client so the next call picks up a new API key."""
    global _http_client, _api_key
    _http_client = None
    _api_key = None


async def _fmp_get(path: str, params: dict | None = None) -> Any:
    """Make a GET request to the FMP API and return parsed JSON."""
    client = _get_http_client()
    resp = await client.get(path, params={**(params or {}), "apikey": _api_key})
    resp.raise_for_status()
    return resp.json()


# ---------------------------------------------------------------------------
# Tool schemas (Claude tool_use format)
# ---------------------------------------------------------------------------

GET_COMPANY_NEWS_SCHEMA: dict[str, Any] = {
    "name": "get_company_news",
    "description": (
        "Get recent news articles for a specific company. "
        "Returns headline, summary, source, URL, and date for each article."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "ticker": {
                "type": "string",
                "description": "Stock ticker symbol (e.g. AAPL)",
            },
            "limit": {
                "type": "integer",
                "description": "Number of articles to return (default 15, max 50)",
            },
        },
        "required": ["ticker"],
    },
}

GET_COMPANY_PROFILE_SCHEMA: dict[str, Any] = {
    "name": "get_company_profile",
    "description": (
        "Get company fundamentals: sector, industry, market cap, IPO date, "
        "outstanding shares, CEO, description, price, beta, and more."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "ticker": {
                "type": "string",
                "description": "Stock ticker symbol (e.g. AAPL)",
            },
        },
        "required": ["ticker"],
    },
}

GET_EARNINGS_CALENDAR_SCHEMA: dict[str, Any] = {
    "name": "get_earnings_calendar",
    "description": (
        "Get upcoming earnings dates across all companies, or filter by date range. "
        "Shows company name, date, EPS estimates, and fiscal quarter."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "from_date": {
                "type": "string",
                "description": "Start date YYYY-MM-DD (default: today)",
            },
            "to_date": {
                "type": "string",
                "description": "End date YYYY-MM-DD (default: 30 days from now)",
            },
        },
        "required": [],
    },
}

GET_MARKET_NEWS_SCHEMA: dict[str, Any] = {
    "name": "get_market_news",
    "description": (
        "Get latest broad market and financial news. "
        "Returns headlines, summaries, sources, and URLs."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "limit": {
                "type": "integer",
                "description": "Number of articles to return (default 15, max 50)",
            },
        },
        "required": [],
    },
}

GET_BASIC_FINANCIALS_SCHEMA: dict[str, Any] = {
    "name": "get_basic_financials",
    "description": (
        "Get fundamental financial metrics for a company: P/E, P/B, ROE, "
        "debt ratios, margins, dividend yield, beta, EPS, revenue per share, "
        "free cash flow, book value, and more. Uses TTM (trailing twelve months)."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "ticker": {
                "type": "string",
                "description": "Stock ticker symbol (e.g. AAPL)",
            },
        },
        "required": ["ticker"],
    },
}

GET_SEC_FILINGS_SCHEMA: dict[str, Any] = {
    "name": "get_sec_filings",
    "description": (
        "Get recent SEC filings (10-Q, 10-K, 8-K, etc.) for a company. "
        "Returns filing type, date, and URL for each filing."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "ticker": {
                "type": "string",
                "description": "Stock ticker symbol (e.g. AAPL)",
            },
            "limit": {
                "type": "integer",
                "description": "Number of filings to return (default 20, max 100)",
            },
        },
        "required": ["ticker"],
    },
}

GET_INSIDER_TRANSACTIONS_SCHEMA: dict[str, Any] = {
    "name": "get_insider_transactions",
    "description": (
        "Search recent insider trading transactions for a company. "
        "Returns individual Form 4 filings: who traded, buy/sell, shares, price, date."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "ticker": {
                "type": "string",
                "description": "Stock ticker symbol (e.g. AAPL)",
            },
            "limit": {
                "type": "integer",
                "description": "Number of transactions to return (default 20, max 100)",
            },
        },
        "required": ["ticker"],
    },
}

GET_HISTORICAL_PRICES_SCHEMA: dict[str, Any] = {
    "name": "get_historical_prices",
    "description": (
        "Get historical OHLCV (open, high, low, close, volume) daily price data "
        "for a stock. Use for charting trends and computing indicators."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "ticker": {
                "type": "string",
                "description": "Stock ticker symbol (e.g. AAPL)",
            },
            "from_date": {
                "type": "string",
                "description": "Start date YYYY-MM-DD (default: 90 days ago)",
            },
            "to_date": {
                "type": "string",
                "description": "End date YYYY-MM-DD (default: today)",
            },
        },
        "required": ["ticker"],
    },
}

GET_COMPANY_EARNINGS_SCHEMA: dict[str, Any] = {
    "name": "get_company_earnings",
    "description": (
        "Get historical quarterly earnings for a company: "
        "actual vs estimated EPS, revenue, and surprise percentages."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "ticker": {
                "type": "string",
                "description": "Stock ticker symbol (e.g. AAPL)",
            },
        },
        "required": ["ticker"],
    },
}

GET_ANALYST_RECOMMENDATIONS_SCHEMA: dict[str, Any] = {
    "name": "get_analyst_recommendations",
    "description": (
        "Get analyst grade changes (upgrades/downgrades) for a company. "
        "Shows which firm changed their rating, from what to what, and when."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "ticker": {
                "type": "string",
                "description": "Stock ticker symbol (e.g. AAPL)",
            },
            "limit": {
                "type": "integer",
                "description": "Number of grade changes to return (default 10)",
            },
        },
        "required": ["ticker"],
    },
}

GET_PRICE_TARGET_SCHEMA: dict[str, Any] = {
    "name": "get_price_target",
    "description": (
        "Get analyst price target consensus for a company: "
        "average, median, high, and low price targets."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "ticker": {
                "type": "string",
                "description": "Stock ticker symbol (e.g. AAPL)",
            },
        },
        "required": ["ticker"],
    },
}

GET_TECHNICAL_INDICATORS_SCHEMA: dict[str, Any] = {
    "name": "get_technical_indicators",
    "description": (
        "Get pre-computed technical indicator values for a stock. "
        "Supports RSI, SMA, EMA. Returns recent values for the indicator."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "ticker": {
                "type": "string",
                "description": "Stock ticker symbol (e.g. AAPL)",
            },
            "indicator": {
                "type": "string",
                "enum": ["rsi", "sma", "ema"],
                "description": "Technical indicator to compute (default: rsi)",
            },
            "period": {
                "type": "integer",
                "description": "Period length (default: 14 for RSI, 20 for SMA/EMA)",
            },
            "timeframe": {
                "type": "string",
                "enum": ["1day", "4hour", "1hour", "30min", "15min", "5min"],
                "description": "Candle timeframe (default: 1day)",
            },
        },
        "required": ["ticker"],
    },
}

GET_SECTOR_PERFORMANCE_SCHEMA: dict[str, Any] = {
    "name": "get_sector_performance",
    "description": (
        "Get S&P 500 sector performance snapshot. "
        "Shows percentage change for each sector (Technology, Healthcare, etc.)."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "date": {
                "type": "string",
                "description": "Date for snapshot (YYYY-MM-DD). Defaults to today.",
            },
        },
        "required": [],
    },
}

GET_STOCK_SCREENER_SCHEMA: dict[str, Any] = {
    "name": "get_stock_screener",
    "description": (
        "Screen stocks by criteria: market cap range, price range, volume, "
        "beta, sector, country, exchange, and more. Returns matching companies."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "market_cap_more_than": {
                "type": "number",
                "description": "Minimum market cap in USD (e.g. 1000000000 for $1B)",
            },
            "market_cap_lower_than": {
                "type": "number",
                "description": "Maximum market cap in USD",
            },
            "price_more_than": {
                "type": "number",
                "description": "Minimum stock price",
            },
            "price_lower_than": {
                "type": "number",
                "description": "Maximum stock price",
            },
            "volume_more_than": {
                "type": "number",
                "description": "Minimum daily volume",
            },
            "beta_more_than": {
                "type": "number",
                "description": "Minimum beta",
            },
            "beta_lower_than": {
                "type": "number",
                "description": "Maximum beta",
            },
            "sector": {
                "type": "string",
                "description": "Sector filter (e.g. Technology, Healthcare, Energy)",
            },
            "country": {
                "type": "string",
                "description": "Country filter (e.g. US, CA, GB)",
            },
            "exchange": {
                "type": "string",
                "description": "Exchange filter (e.g. NYSE, NASDAQ)",
            },
            "limit": {
                "type": "integer",
                "description": "Max results to return (default 20, max 100)",
            },
        },
        "required": [],
    },
}

GET_DIVIDENDS_CALENDAR_SCHEMA: dict[str, Any] = {
    "name": "get_dividends_calendar",
    "description": (
        "Get upcoming or historical dividend dates for a company: "
        "ex-date, payment date, record date, dividend amount, and yield."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "ticker": {
                "type": "string",
                "description": "Stock ticker symbol (e.g. AAPL)",
            },
        },
        "required": ["ticker"],
    },
}

GET_FINANCIAL_STATEMENTS_SCHEMA: dict[str, Any] = {
    "name": "get_financial_statements",
    "description": (
        "Get full financial statements for a company: income statement, "
        "balance sheet, or cash flow statement. Returns annual or quarterly data."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "ticker": {
                "type": "string",
                "description": "Stock ticker symbol (e.g. AAPL)",
            },
            "statement_type": {
                "type": "string",
                "enum": ["income", "balance", "cashflow"],
                "description": "Type of financial statement (default: income)",
            },
            "period": {
                "type": "string",
                "enum": ["annual", "quarter"],
                "description": "Reporting period (default: annual)",
            },
            "limit": {
                "type": "integer",
                "description": "Number of periods to return (default 4)",
            },
        },
        "required": ["ticker"],
    },
}

GET_MARKET_MOVERS_SCHEMA: dict[str, Any] = {
    "name": "get_market_movers",
    "description": (
        "Get today's biggest market movers: top gainers, losers, or most active stocks. "
        "Useful for daily momentum scanning."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "category": {
                "type": "string",
                "enum": ["gainers", "losers", "actives"],
                "description": "Type of movers to fetch (default: gainers)",
            },
        },
        "required": [],
    },
}

GET_ECONOMIC_CALENDAR_SCHEMA: dict[str, Any] = {
    "name": "get_economic_calendar",
    "description": (
        "Get upcoming macro-economic events: GDP releases, CPI, FOMC, jobs data, etc. "
        "Returns event name, date, forecast, previous, and actual values."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "from_date": {
                "type": "string",
                "description": "Start date YYYY-MM-DD (default: today)",
            },
            "to_date": {
                "type": "string",
                "description": "End date YYYY-MM-DD (default: 14 days from now)",
            },
        },
        "required": [],
    },
}

GET_FMP_QUOTE_SCHEMA: dict[str, Any] = {
    "name": "get_fmp_quote",
    "description": (
        "Get a real-time stock quote from FMP (no broker connection needed). "
        "Returns price, change, volume, market cap, PE, EPS, 52-week range."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "ticker": {
                "type": "string",
                "description": "Stock ticker symbol (e.g. AAPL)",
            },
        },
        "required": ["ticker"],
    },
}

GET_STOCK_PEERS_SCHEMA: dict[str, Any] = {
    "name": "get_stock_peers",
    "description": (
        "Get peer companies for a given stock. "
        "Returns a list of ticker symbols in the same sector/industry."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "ticker": {
                "type": "string",
                "description": "Stock ticker symbol (e.g. AAPL)",
            },
        },
        "required": ["ticker"],
    },
}

SEARCH_SYMBOL_SCHEMA: dict[str, Any] = {
    "name": "search_symbol",
    "description": (
        "Search for stock ticker symbols by company name or keyword. "
        "Useful for finding the right ticker when you only know the company name."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "Search query (company name or partial ticker)",
            },
            "limit": {
                "type": "integer",
                "description": "Max results to return (default 10)",
            },
        },
        "required": ["query"],
    },
}

GET_FINANCIAL_GROWTH_SCHEMA: dict[str, Any] = {
    "name": "get_financial_growth",
    "description": (
        "Get financial growth rates for a company: revenue growth, EPS growth, "
        "net income growth, operating income growth, and more. "
        "Annual or quarterly periods."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "ticker": {
                "type": "string",
                "description": "Stock ticker symbol (e.g. AAPL)",
            },
            "period": {
                "type": "string",
                "enum": ["annual", "quarter"],
                "description": "Growth period (default: annual)",
            },
            "limit": {
                "type": "integer",
                "description": "Number of periods to return (default 4)",
            },
        },
        "required": ["ticker"],
    },
}

GET_INTRADAY_PRICES_SCHEMA: dict[str, Any] = {
    "name": "get_intraday_prices",
    "description": (
        "Get intraday OHLCV price candles for a stock. "
        "Supports 1min, 5min, 15min, 30min, 1hour, 4hour timeframes. "
        "Useful for short-term technical analysis."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "ticker": {
                "type": "string",
                "description": "Stock ticker symbol (e.g. AAPL)",
            },
            "timeframe": {
                "type": "string",
                "enum": ["1min", "5min", "15min", "30min", "1hour", "4hour"],
                "description": "Candle timeframe (default: 5min)",
            },
            "from_date": {
                "type": "string",
                "description": "Start date YYYY-MM-DD (default: today)",
            },
            "to_date": {
                "type": "string",
                "description": "End date YYYY-MM-DD (default: today)",
            },
        },
        "required": ["ticker"],
    },
}

GET_PRESS_RELEASES_SCHEMA: dict[str, Any] = {
    "name": "get_press_releases",
    "description": (
        "Get recent press releases for a company. "
        "Returns title, date, and text of corporate announcements."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "ticker": {
                "type": "string",
                "description": "Stock ticker symbol (e.g. AAPL)",
            },
            "limit": {
                "type": "integer",
                "description": "Number of press releases to return (default 10)",
            },
        },
        "required": ["ticker"],
    },
}

GET_FINANCIAL_SCORES_SCHEMA: dict[str, Any] = {
    "name": "get_financial_scores",
    "description": (
        "Get financial health scores for a company: Altman Z-Score, "
        "Piotroski F-Score, and other quantitative health metrics. "
        "Useful for screening fundamentally healthy companies."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "ticker": {
                "type": "string",
                "description": "Stock ticker symbol (e.g. AAPL)",
            },
        },
        "required": ["ticker"],
    },
}

GET_INDUSTRY_PERFORMANCE_SCHEMA: dict[str, Any] = {
    "name": "get_industry_performance",
    "description": (
        "Get industry-level performance snapshot. More granular than sector performance — "
        "shows percentage change for specific industries (e.g. Semiconductors, Biotechnology, "
        "Software). Useful for spotting rotation within sectors."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "date": {
                "type": "string",
                "description": "Date YYYY-MM-DD (default: latest available)",
            },
        },
        "required": [],
    },
}

GET_TREASURY_RATES_SCHEMA: dict[str, Any] = {
    "name": "get_treasury_rates",
    "description": (
        "Get current US Treasury rates across maturities (1mo, 3mo, 6mo, 1yr, 2yr, 5yr, "
        "10yr, 30yr). Essential for macro analysis, yield curve assessment, and "
        "equity risk premium calculations."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "from_date": {
                "type": "string",
                "description": "Start date YYYY-MM-DD (default: today)",
            },
            "to_date": {
                "type": "string",
                "description": "End date YYYY-MM-DD (default: today)",
            },
        },
        "required": [],
    },
}

GET_REVENUE_SEGMENTATION_SCHEMA: dict[str, Any] = {
    "name": "get_revenue_segmentation",
    "description": (
        "Get revenue breakdown by product line and/or geographic region for a company. "
        "Shows what % of revenue comes from each business segment or country/region. "
        "Essential for understanding business mix and geographic exposure."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "ticker": {
                "type": "string",
                "description": "Stock ticker symbol (e.g. AAPL)",
            },
            "segment_type": {
                "type": "string",
                "enum": ["product", "geographic"],
                "description": "Type of segmentation (default: product)",
            },
        },
        "required": ["ticker"],
    },
}

GET_INCOME_STATEMENT_SCHEMA: dict[str, Any] = {
    "name": "get_income_statement",
    "description": (
        "Get income statement data for a company. Returns revenue, gross profit, "
        "operating income, net income, EPS, and more. Annual or quarterly."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "ticker": {
                "type": "string",
                "description": "Stock ticker symbol (e.g. AAPL)",
            },
            "period": {
                "type": "string",
                "enum": ["annual", "quarter"],
                "description": "Reporting period (default: annual)",
            },
            "limit": {
                "type": "integer",
                "description": "Number of periods to return (default 4)",
            },
        },
        "required": ["ticker"],
    },
}

GET_INSTITUTIONAL_OWNERSHIP_SCHEMA: dict[str, Any] = {
    "name": "get_institutional_ownership",
    "description": (
        "Get top institutional holders of a stock. Shows fund name, shares held, "
        "portfolio weight, and change from prior quarter. Top 15 holders."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "ticker": {
                "type": "string",
                "description": "Stock ticker symbol (e.g. AAPL)",
            },
        },
        "required": ["ticker"],
    },
}

GET_UPGRADES_DOWNGRADES_SCHEMA: dict[str, Any] = {
    "name": "get_upgrades_downgrades",
    "description": (
        "Get recent analyst upgrades and downgrades for a stock. "
        "Alias for get_analyst_recommendations — returns grade changes."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "ticker": {
                "type": "string",
                "description": "Stock ticker symbol (e.g. AAPL)",
            },
            "limit": {
                "type": "integer",
                "description": "Number of grade changes to return (default 10)",
            },
        },
        "required": ["ticker"],
    },
}

GET_EARNINGS_SURPRISES_SCHEMA: dict[str, Any] = {
    "name": "get_earnings_surprises",
    "description": (
        "Get historical earnings surprises (beat/miss) for a company. "
        "Shows actual vs estimated EPS and the surprise percentage for recent quarters."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "ticker": {
                "type": "string",
                "description": "Stock ticker symbol (e.g. AAPL)",
            },
        },
        "required": ["ticker"],
    },
}

GET_SHORT_INTEREST_SCHEMA: dict[str, Any] = {
    "name": "get_short_interest",
    "description": (
        "Get short interest data for a stock: short float percentage, "
        "shares shorted, days to cover. Useful for squeeze potential analysis."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "ticker": {
                "type": "string",
                "description": "Stock ticker symbol (e.g. AAPL)",
            },
        },
        "required": ["ticker"],
    },
}

GET_ETF_HOLDINGS_SCHEMA: dict[str, Any] = {
    "name": "get_etf_holdings",
    "description": (
        "Get the full holdings list for an ETF. Shows each stock held, "
        "its weight percentage, and shares held. Useful for understanding "
        "fund composition and sector exposure (e.g. SPY, QQQ, XLK)."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "ticker": {
                "type": "string",
                "description": "ETF ticker symbol (e.g. SPY, QQQ, XLK)",
            },
        },
        "required": ["ticker"],
    },
}

GET_IPO_CALENDAR_SCHEMA: dict[str, Any] = {
    "name": "get_ipo_calendar",
    "description": (
        "Get upcoming and recent IPO listings. Returns company name, symbol, "
        "expected date, price range, and exchange. Useful for spotting new names early."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "from_date": {
                "type": "string",
                "description": "Start date YYYY-MM-DD (default: today)",
            },
            "to_date": {
                "type": "string",
                "description": "End date YYYY-MM-DD (default: 30 days from now)",
            },
        },
        "required": [],
    },
}

GET_INDEX_QUOTE_SCHEMA: dict[str, Any] = {
    "name": "get_index_quote",
    "description": (
        "Get real-time quote for a major market index. "
        "Supports S&P 500 (^GSPC), Nasdaq (^IXIC), Dow Jones (^DJI), "
        "Russell 2000 (^RUT), VIX (^VIX), and others. "
        "Returns price, change, and percentage change."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "symbol": {
                "type": "string",
                "description": "Index symbol (e.g. ^GSPC, ^IXIC, ^DJI, ^RUT, ^VIX)",
            },
        },
        "required": ["symbol"],
    },
}

FMP_TOOL_SCHEMAS = [
    GET_COMPANY_NEWS_SCHEMA,
    GET_COMPANY_PROFILE_SCHEMA,
    GET_EARNINGS_CALENDAR_SCHEMA,
    GET_MARKET_NEWS_SCHEMA,
    GET_BASIC_FINANCIALS_SCHEMA,
    GET_SEC_FILINGS_SCHEMA,
    GET_INSIDER_TRANSACTIONS_SCHEMA,
    GET_HISTORICAL_PRICES_SCHEMA,
    GET_COMPANY_EARNINGS_SCHEMA,
    GET_ANALYST_RECOMMENDATIONS_SCHEMA,
    GET_PRICE_TARGET_SCHEMA,
    GET_TECHNICAL_INDICATORS_SCHEMA,
    GET_SECTOR_PERFORMANCE_SCHEMA,
    GET_STOCK_SCREENER_SCHEMA,
    GET_DIVIDENDS_CALENDAR_SCHEMA,
    GET_MARKET_MOVERS_SCHEMA,
    GET_ECONOMIC_CALENDAR_SCHEMA,
    GET_FMP_QUOTE_SCHEMA,
    GET_STOCK_PEERS_SCHEMA,
    SEARCH_SYMBOL_SCHEMA,
    GET_FINANCIAL_GROWTH_SCHEMA,
    GET_INTRADAY_PRICES_SCHEMA,
    GET_PRESS_RELEASES_SCHEMA,
    GET_FINANCIAL_SCORES_SCHEMA,
    GET_INDUSTRY_PERFORMANCE_SCHEMA,
    GET_TREASURY_RATES_SCHEMA,
    GET_REVENUE_SEGMENTATION_SCHEMA,
    GET_ETF_HOLDINGS_SCHEMA,
    GET_IPO_CALENDAR_SCHEMA,
    GET_INDEX_QUOTE_SCHEMA,
    GET_INCOME_STATEMENT_SCHEMA,
    GET_INSTITUTIONAL_OWNERSHIP_SCHEMA,
    # GET_UPGRADES_DOWNGRADES_SCHEMA — retired: duplicate of get_analyst_recommendations
    GET_EARNINGS_SURPRISES_SCHEMA,
    GET_SHORT_INTEREST_SCHEMA,
    # GET_FINANCIAL_STATEMENTS_SCHEMA — retired: use get_income_statement (more specific)
]

# ---------------------------------------------------------------------------
# Executors
# ---------------------------------------------------------------------------


async def execute_get_company_news(input: dict) -> dict:
    """Fetch recent news for a company via FMP."""
    ticker = input["ticker"].upper().strip()
    limit = min(input.get("limit", 15), 50)

    try:
        data = await _fmp_get("/news/stock", params={"symbols": ticker, "limit": limit})
    except Exception as e:
        logger.error(f"FMP company news failed for {ticker}: {e}")
        return {"error": f"Failed to fetch news for {ticker}: {e}"}

    if not data:
        return {"symbol": ticker, "count": 0, "articles": []}

    results = []
    for article in data[:limit]:
        results.append({
            "headline": article.get("title", ""),
            "summary": (article.get("text", "") or "")[:300],
            "source": article.get("site", ""),
            "url": article.get("url", ""),
            "date": article.get("publishedDate", ""),
            "symbol": article.get("symbol", ticker),
        })

    return {"symbol": ticker, "count": len(results), "articles": results}


async def execute_get_company_profile(input: dict) -> dict:
    """Fetch company profile via FMP."""
    ticker = input["ticker"].upper().strip()

    try:
        data = await _fmp_get("/profile", params={"symbol": ticker})
    except Exception as e:
        logger.error(f"FMP profile failed for {ticker}: {e}")
        return {"error": f"Failed to fetch profile for {ticker}: {e}"}

    if not data:
        return {"error": f"No profile data found for {ticker}"}

    p = data[0] if isinstance(data, list) else data
    return {
        "symbol": ticker,
        "name": p.get("companyName", ""),
        "sector": p.get("sector", ""),
        "industry": p.get("industry", ""),
        "country": p.get("country", ""),
        "exchange": p.get("exchangeShortName", ""),
        "ipo_date": p.get("ipoDate", ""),
        "market_cap": p.get("mktCap", 0),
        "price": p.get("price", 0),
        "beta": p.get("beta"),
        "shares_outstanding": p.get("volAvg", 0),
        "ceo": p.get("ceo", ""),
        "description": (p.get("description", "") or "")[:500],
        "url": p.get("website", ""),
        "image": p.get("image", ""),
        "full_time_employees": p.get("fullTimeEmployees"),
        "dcf": p.get("dcf"),
    }


async def execute_get_earnings_calendar(input: dict) -> dict:
    """Fetch upcoming earnings calendar via FMP."""
    now = datetime.now(timezone.utc)
    from_date = input.get("from_date", now.strftime("%Y-%m-%d"))
    to_date = input.get("to_date", (now + timedelta(days=30)).strftime("%Y-%m-%d"))

    try:
        data = await _fmp_get(
            "/earnings-calendar",
            params={"from": from_date, "to": to_date},
        )
    except Exception as e:
        logger.error(f"FMP earnings calendar failed: {e}")
        return {"error": f"Failed to fetch earnings calendar: {e}"}

    if not data:
        return {"count": 0, "earnings": []}

    results = []
    for entry in data[:30]:
        results.append({
            "symbol": entry.get("symbol", ""),
            "date": entry.get("date", ""),
            "eps_estimated": entry.get("epsEstimated"),
            "eps_actual": entry.get("eps"),
            "revenue_estimated": entry.get("revenueEstimated"),
            "revenue_actual": entry.get("revenue"),
            "fiscal_period": entry.get("fiscalDateEnding", ""),
        })

    return {"count": len(results), "from": from_date, "to": to_date, "earnings": results}


async def execute_get_market_news(input: dict) -> dict:
    """Fetch latest broad market news via FMP. Cached 15min."""
    limit = min(input.get("limit", 15), 50)

    cache_key = f"market_news:{limit}"
    cached = _get_cached(cache_key)
    if cached is not None:
        return cached

    try:
        data = await _fmp_get("/news/stock-latest", params={"limit": limit})
    except Exception as e:
        logger.error(f"FMP market news failed: {e}")
        return {"error": f"Failed to fetch market news: {e}"}

    if not data:
        return {"count": 0, "articles": []}

    results = []
    for article in data[:limit]:
        results.append({
            "headline": article.get("title", ""),
            "summary": (article.get("text", "") or "")[:300],
            "source": article.get("site", ""),
            "url": article.get("url", ""),
            "date": article.get("publishedDate", ""),
            "symbol": article.get("symbol", ""),
        })

    result = {"count": len(results), "articles": results}
    _set_cached(cache_key, result, ttl_seconds=900)  # 15min TTL
    return result


async def execute_get_basic_financials(input: dict) -> dict:
    """Fetch fundamental financial metrics via FMP (TTM ratios + key metrics)."""
    ticker = input["ticker"].upper().strip()

    try:
        ratios, metrics = await _fmp_get(
            "/ratios-ttm", params={"symbol": ticker}
        ), None
        metrics = await _fmp_get("/key-metrics-ttm", params={"symbol": ticker})
    except Exception as e:
        logger.error(f"FMP financials failed for {ticker}: {e}")
        return {"error": f"Failed to fetch financials for {ticker}: {e}"}

    r = (ratios[0] if isinstance(ratios, list) and ratios else {}) if ratios else {}
    m = (metrics[0] if isinstance(metrics, list) and metrics else {}) if metrics else {}

    if not r and not m:
        return {"error": f"No financial data found for {ticker}"}

    return {
        "symbol": ticker,
        "metrics": {
            "pe_ttm": r.get("peRatioTTM"),
            "pb_ttm": r.get("priceToBookRatioTTM"),
            "ps_ttm": r.get("priceToSalesRatioTTM"),
            "peg_ttm": r.get("pegRatioTTM"),
            "roe_ttm": r.get("returnOnEquityTTM"),
            "roa_ttm": r.get("returnOnAssetsTTM"),
            "current_ratio_ttm": r.get("currentRatioTTM"),
            "debt_equity_ttm": r.get("debtEquityRatioTTM"),
            "gross_margin_ttm": r.get("grossProfitMarginTTM"),
            "operating_margin_ttm": r.get("operatingProfitMarginTTM"),
            "net_margin_ttm": r.get("netProfitMarginTTM"),
            "dividend_yield_ttm": r.get("dividendYielTTM"),
            "payout_ratio_ttm": r.get("payoutRatioTTM"),
            "ev_to_ebitda": m.get("enterpriseValueOverEBITDATTM"),
            "market_cap": m.get("marketCapTTM"),
            "eps_ttm": m.get("netIncomePerShareTTM"),
            "revenue_per_share_ttm": m.get("revenuePerShareTTM"),
            "free_cash_flow_per_share_ttm": m.get("freeCashFlowPerShareTTM"),
            "book_value_per_share_ttm": m.get("bookValuePerShareTTM"),
            "pe_ratio_ttm": m.get("peRatioTTM"),
        },
    }


async def execute_get_sec_filings(input: dict) -> dict:
    """Fetch recent SEC filings via FMP."""
    ticker = input["ticker"].upper().strip()
    limit = min(input.get("limit", 20), 100)

    now = datetime.now(timezone.utc)
    from_date = (now - timedelta(days=365)).strftime("%Y-%m-%d")
    to_date = now.strftime("%Y-%m-%d")

    try:
        data = await _fmp_get(
            "/sec-filings-search/symbol",
            params={
                "symbol": ticker,
                "from": from_date,
                "to": to_date,
                "limit": limit,
            },
        )
    except Exception as e:
        logger.error(f"FMP SEC filings failed for {ticker}: {e}")
        return {"error": f"Failed to fetch filings for {ticker}: {e}"}

    if not data:
        return {"symbol": ticker, "count": 0, "filings": []}

    results = []
    for filing in data[:limit]:
        results.append({
            "form": filing.get("formType") or filing.get("type", ""),
            "filed_date": filing.get("filingDate") or filing.get("fillingDate", ""),
            "accepted_date": filing.get("acceptedDate", ""),
            "cik": filing.get("cik", ""),
            "url": filing.get("finalLink", ""),
        })

    return {"symbol": ticker, "count": len(results), "filings": results}


async def execute_get_insider_transactions(input: dict) -> dict:
    """Fetch recent insider trades via FMP search endpoint."""
    ticker = input["ticker"].upper().strip()
    limit = min(input.get("limit", 20), 100)

    try:
        data = await _fmp_get(
            "/insider-trading/search",
            params={"symbol": ticker, "limit": limit},
        )
    except Exception as e:
        logger.error(f"FMP insider transactions failed for {ticker}: {e}")
        return {"error": f"Failed to fetch insider transactions for {ticker}: {e}"}

    if not data:
        return {"symbol": ticker, "transactions": [], "count": 0}

    transactions = []
    for t in data:
        transactions.append({
            "date": t.get("filingDate", t.get("transactionDate", "")),
            "insider": t.get("reportingName", "Unknown"),
            "role": t.get("typeOfOwner", ""),
            "type": t.get("transactionType", ""),
            "shares": t.get("securitiesTransacted", 0),
            "price": t.get("price", 0),
            "value": round((t.get("securitiesTransacted", 0) or 0) * (t.get("price", 0) or 0), 2),
        })

    return {
        "symbol": ticker,
        "count": len(transactions),
        "transactions": transactions,
    }


async def execute_get_historical_prices(input: dict) -> dict:
    """Fetch historical OHLCV daily prices via FMP."""
    ticker = input["ticker"].upper().strip()

    now = datetime.now(timezone.utc)
    from_date = input.get("from_date", (now - timedelta(days=90)).strftime("%Y-%m-%d"))
    to_date = input.get("to_date", now.strftime("%Y-%m-%d"))

    try:
        data = await _fmp_get(
            "/historical-price-eod/full",
            params={"symbol": ticker, "from": from_date, "to": to_date},
        )
    except Exception as e:
        logger.error(f"FMP historical prices failed for {ticker}: {e}")
        return {"error": f"Failed to fetch prices for {ticker}: {e}"}

    # FMP returns { "symbol": "AAPL", "historical": [...] }
    historical = data.get("historical", []) if isinstance(data, dict) else data
    if not historical:
        return {"error": f"No price data found for {ticker}"}

    # Return in chronological order (FMP returns newest first)
    candles = []
    for bar in reversed(historical):
        candles.append({
            "date": bar.get("date", ""),
            "open": bar.get("open"),
            "high": bar.get("high"),
            "low": bar.get("low"),
            "close": bar.get("close"),
            "volume": bar.get("volume"),
            "change_percent": bar.get("changePercent"),
        })

    return {
        "symbol": ticker,
        "from": from_date,
        "to": to_date,
        "count": len(candles),
        "candles": candles,
    }


async def execute_get_company_earnings(input: dict) -> dict:
    """Fetch historical quarterly earnings via FMP."""
    ticker = input["ticker"].upper().strip()

    try:
        data = await _fmp_get("/earnings", params={"symbol": ticker})
    except Exception as e:
        logger.error(f"FMP earnings failed for {ticker}: {e}")
        return {"error": f"Failed to fetch earnings for {ticker}: {e}"}

    if not data:
        return {"error": f"No earnings data found for {ticker}"}

    results = []
    for entry in data[:12]:
        results.append({
            "date": entry.get("date", ""),
            "symbol": entry.get("symbol", ticker),
            "eps_actual": entry.get("eps"),
            "eps_estimated": entry.get("epsEstimated"),
            "revenue_actual": entry.get("revenue"),
            "revenue_estimated": entry.get("revenueEstimated"),
            "fiscal_period": entry.get("fiscalDateEnding", ""),
        })

    return {"symbol": ticker, "count": len(results), "earnings": results}


async def execute_get_analyst_recommendations(input: dict) -> dict:
    """Fetch analyst grade changes (upgrades/downgrades) via FMP."""
    ticker = input["ticker"].upper().strip()
    limit = min(input.get("limit", 10), 50)

    try:
        data = await _fmp_get("/grades", params={"symbol": ticker, "limit": limit})
    except Exception as e:
        logger.error(f"FMP analyst grades failed for {ticker}: {e}")
        return {"error": f"Failed to fetch recommendations for {ticker}: {e}"}

    if not data:
        return {"error": f"No analyst recommendations found for {ticker}"}

    results = []
    for entry in data[:limit]:
        results.append({
            "date": entry.get("date", ""),
            "grading_company": entry.get("gradingCompany", ""),
            "previous_grade": entry.get("previousGrade", ""),
            "new_grade": entry.get("newGrade", ""),
            "action": entry.get("action", ""),
        })

    # Also fetch the consensus summary
    try:
        consensus = await _fmp_get("/grades-consensus", params={"symbol": ticker})
        consensus_data = (
            consensus[0] if isinstance(consensus, list) and consensus else consensus
        )
    except Exception:
        consensus_data = None

    result: dict[str, Any] = {
        "symbol": ticker,
        "count": len(results),
        "grades": results,
    }

    if consensus_data and isinstance(consensus_data, dict):
        result["consensus"] = {
            "buy": consensus_data.get("buy", 0),
            "hold": consensus_data.get("hold", 0),
            "sell": consensus_data.get("sell", 0),
            "strong_buy": consensus_data.get("strongBuy", 0),
            "strong_sell": consensus_data.get("strongSell", 0),
            "consensus": consensus_data.get("consensus", ""),
        }

    return result


async def execute_get_price_target(input: dict) -> dict:
    """Fetch analyst price target consensus via FMP."""
    ticker = input["ticker"].upper().strip()

    try:
        data = await _fmp_get(
            "/price-target-summary", params={"symbol": ticker}
        )
    except Exception as e:
        logger.error(f"FMP price target failed for {ticker}: {e}")
        return {"error": f"Failed to fetch price target for {ticker}: {e}"}

    if not data:
        return {"error": f"No price target data found for {ticker}"}

    pt = data[0] if isinstance(data, list) else data
    return {
        "symbol": ticker,
        "target_high": pt.get("targetHigh"),
        "target_low": pt.get("targetLow"),
        "target_average": pt.get("targetConsensus"),
        "target_median": pt.get("targetMedian"),
        "last_month_avg": pt.get("lastMonthAvgPriceTarget"),
        "last_quarter_avg": pt.get("lastQuarterAvgPriceTarget"),
    }


async def execute_get_technical_indicators(input: dict) -> dict:
    """Fetch pre-computed technical indicator values via FMP. Cached 5min."""
    ticker = input["ticker"].upper().strip()
    indicator = input.get("indicator", "rsi").lower()
    timeframe = input.get("timeframe", "1day")

    # Default periods by indicator type
    default_periods = {"rsi": 14, "sma": 20, "ema": 20}
    period = input.get("period", default_periods.get(indicator, 14))

    cache_key = f"tech:{ticker}:{indicator}:{period}:{timeframe}"
    cached = _get_cached(cache_key)
    if cached is not None:
        return cached

    try:
        data = await _fmp_get(
            f"/technical-indicators/{indicator}",
            params={
                "symbol": ticker,
                "periodLength": period,
                "timeframe": timeframe,
            },
        )
    except Exception as e:
        logger.error(f"FMP technical indicator {indicator} failed for {ticker}: {e}")
        return {"error": f"Failed to fetch {indicator} for {ticker}: {e}"}

    if not data:
        return {"error": f"No {indicator} data found for {ticker}"}

    # Return the most recent values (FMP returns newest first)
    results = []
    for bar in data[:20]:
        entry: dict[str, Any] = {
            "date": bar.get("date", ""),
            "close": bar.get("close"),
        }
        # The indicator value key matches the indicator name
        entry[indicator] = bar.get(indicator)
        results.append(entry)

    result = {
        "symbol": ticker,
        "indicator": indicator,
        "period": period,
        "timeframe": timeframe,
        "count": len(results),
        "values": results,
    }
    _set_cached(cache_key, result, ttl_seconds=300)  # 5min TTL
    return result


async def execute_get_sector_performance(input: dict) -> dict:
    """Fetch S&P 500 sector performance snapshot via FMP (cached 1h).

    Falls back to recent trading days if today's data has null percentages
    (common during market hours).
    """
    requested_date = input.get("date")
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    date = requested_date or today
    cache_key = f"sector_perf:{date}"
    cached = _get_cached(cache_key)
    if cached is not None:
        return cached

    # Try requested date, then fall back up to 5 prior days
    dates_to_try = [date]
    if not requested_date:
        # Auto-fallback: try previous trading days
        from datetime import timedelta
        base = datetime.now(timezone.utc).date()
        for i in range(1, 6):
            prev = base - timedelta(days=i)
            dates_to_try.append(prev.strftime("%Y-%m-%d"))

    for try_date in dates_to_try:
        try:
            data = await _fmp_get("/sector-performance-snapshot", params={"date": try_date})
        except Exception as e:
            logger.error(f"FMP sector performance failed for {try_date}: {e}")
            continue

        if not data:
            continue

        results = []
        for sector in data:
            results.append({
                "sector": sector.get("sector", ""),
                "change_percent": sector.get("changesPercentage"),
            })

        # Skip dates where all percentages are null
        if all(r["change_percent"] is None for r in results):
            continue

        result = {"count": len(results), "sectors": results, "as_of": try_date}
        _set_cached(cache_key, result, ttl_seconds=3600)
        return result

    err = {"error": "Sector performance data unavailable. No recent trading day data found."}
    _set_cached(cache_key, err, ttl_seconds=300)
    return err


async def execute_get_stock_screener(input: dict) -> dict:
    """Screen stocks by various criteria via FMP."""
    limit = min(input.get("limit", 20), 100)

    params: dict[str, Any] = {"limit": limit}
    param_map = {
        "market_cap_more_than": "marketCapMoreThan",
        "market_cap_lower_than": "marketCapLowerThan",
        "price_more_than": "priceMoreThan",
        "price_lower_than": "priceLowerThan",
        "volume_more_than": "volumeMoreThan",
        "beta_more_than": "betaMoreThan",
        "beta_lower_than": "betaLowerThan",
        "sector": "sector",
        "country": "country",
        "exchange": "exchange",
    }

    for our_key, fmp_key in param_map.items():
        val = input.get(our_key)
        if val is not None:
            params[fmp_key] = val

    try:
        data = await _fmp_get("/company-screener", params=params)
    except Exception as e:
        logger.error(f"FMP stock screener failed: {e}")
        return {"error": f"Failed to run stock screener: {e}"}

    if not data:
        return {"count": 0, "results": []}

    results = []
    for company in data[:limit]:
        results.append({
            "symbol": company.get("symbol", ""),
            "name": company.get("companyName", ""),
            "market_cap": company.get("marketCap"),
            "price": company.get("price"),
            "beta": company.get("beta"),
            "volume": company.get("volAvg"),
            "sector": company.get("sector", ""),
            "industry": company.get("industry", ""),
            "country": company.get("country", ""),
            "exchange": company.get("exchangeShortName", ""),
        })

    return {"count": len(results), "results": results}


async def execute_get_dividends_calendar(input: dict) -> dict:
    """Fetch dividend history for a company via FMP."""
    ticker = input["ticker"].upper().strip()

    try:
        data = await _fmp_get("/dividends", params={"symbol": ticker})
    except Exception as e:
        logger.error(f"FMP dividends failed for {ticker}: {e}")
        return {"error": f"Failed to fetch dividends for {ticker}: {e}"}

    if not data:
        return {"symbol": ticker, "count": 0, "dividends": []}

    results = []
    for div in data[:12]:
        results.append({
            "date": div.get("date", ""),
            "ex_date": div.get("date", ""),
            "payment_date": div.get("paymentDate", ""),
            "record_date": div.get("recordDate", ""),
            "declaration_date": div.get("declarationDate", ""),
            "dividend": div.get("dividend"),
            "adj_dividend": div.get("adjDividend"),
        })

    return {"symbol": ticker, "count": len(results), "dividends": results}


async def execute_get_financial_statements(input: dict) -> dict:
    """Fetch full financial statements via FMP."""
    ticker = input["ticker"].upper().strip()
    stmt_type = input.get("statement_type", "income")
    period = input.get("period", "annual")
    limit = min(input.get("limit", 4), 20)

    endpoint_map = {
        "income": "/income-statement",
        "balance": "/balance-sheet-statement",
        "cashflow": "/cash-flow-statement",
    }
    endpoint = endpoint_map.get(stmt_type, "/income-statement")

    try:
        data = await _fmp_get(
            endpoint,
            params={"symbol": ticker, "period": period, "limit": limit},
        )
    except Exception as e:
        logger.error(f"FMP {stmt_type} statement failed for {ticker}: {e}")
        return {"error": f"Failed to fetch {stmt_type} statement for {ticker}: {e}"}

    if not data:
        return {"error": f"No {stmt_type} statement data found for {ticker}"}

    return {
        "symbol": ticker,
        "statement_type": stmt_type,
        "period": period,
        "count": len(data),
        "statements": data[:limit],
    }


async def execute_get_market_movers(input: dict) -> dict:
    """Fetch biggest gainers, losers, or most active stocks via FMP."""
    category = input.get("category", "gainers")

    endpoint_map = {
        "gainers": "/biggest-gainers",
        "losers": "/biggest-losers",
        "actives": "/most-actives",
    }
    endpoint = endpoint_map.get(category, "/biggest-gainers")

    try:
        data = await _fmp_get(endpoint)
    except Exception as e:
        logger.error(f"FMP market movers ({category}) failed: {e}")
        return {"error": f"Failed to fetch {category}: {e}"}

    if not data:
        return {"category": category, "count": 0, "results": []}

    results = []
    for stock in data[:20]:
        results.append({
            "symbol": stock.get("symbol", ""),
            "name": stock.get("name", ""),
            "price": stock.get("price"),
            "change": stock.get("change"),
            "change_percent": stock.get("changesPercentage"),
        })

    return {"category": category, "count": len(results), "results": results}


async def execute_get_economic_calendar(input: dict) -> dict:
    """Fetch upcoming macro-economic events via FMP."""
    now = datetime.now(timezone.utc)
    from_date = input.get("from_date", now.strftime("%Y-%m-%d"))
    to_date = input.get("to_date", (now + timedelta(days=14)).strftime("%Y-%m-%d"))

    try:
        data = await _fmp_get(
            "/economic-calendar",
            params={"from": from_date, "to": to_date},
        )
    except Exception as e:
        logger.error(f"FMP economic calendar failed: {e}")
        return {"error": f"Failed to fetch economic calendar: {e}"}

    if not data:
        return {"count": 0, "from": from_date, "to": to_date, "events": []}

    results = []
    for event in data[:30]:
        results.append({
            "event": event.get("event", ""),
            "date": event.get("date", ""),
            "country": event.get("country", ""),
            "actual": event.get("actual"),
            "previous": event.get("previous"),
            "forecast": event.get("estimate"),
            "impact": event.get("impact", ""),
        })

    return {"count": len(results), "from": from_date, "to": to_date, "events": results}


async def execute_get_fmp_quote(input: dict) -> dict:
    """Fetch a real-time stock quote via FMP (no broker needed). Cached 60s."""
    ticker = input["ticker"].upper().strip()

    # Check sentinel cache first (Phase 3b)
    try:
        from backend.heartbeat.sentinel import get_cached_quote
        cached_quote = get_cached_quote(ticker)
        if cached_quote is not None:
            return cached_quote
    except (ImportError, Exception):
        pass

    cache_key = f"quote:{ticker}"
    cached = _get_cached(cache_key)
    if cached is not None:
        return cached

    try:
        data = await _fmp_get("/quote", params={"symbol": ticker})
    except Exception as e:
        logger.error(f"FMP quote failed for {ticker}: {e}")
        return {"error": f"Failed to fetch quote for {ticker}: {e}"}

    if not data:
        return {"error": f"No quote data found for {ticker}"}

    q = data[0] if isinstance(data, list) else data
    result = {
        "symbol": ticker,
        "price": _safe_float(q.get("price")),
        "change": _safe_float(q.get("change")),
        "change_percent": _safe_pct(q.get("changesPercentage")),
        "day_low": _safe_float(q.get("dayLow")),
        "day_high": _safe_float(q.get("dayHigh")),
        "year_low": _safe_float(q.get("yearLow")),
        "year_high": _safe_float(q.get("yearHigh")),
        "volume": _safe_float(q.get("volume")),
        "avg_volume": _safe_float(q.get("avgVolume")),
        "market_cap": _safe_float(q.get("marketCap")),
        "pe": _safe_float(q.get("pe")),
        "eps": _safe_float(q.get("eps")),
        "open": _safe_float(q.get("open")),
        "previous_close": _safe_float(q.get("previousClose")),
        "timestamp": q.get("timestamp"),
    }
    _set_cached(cache_key, result, ttl_seconds=60)
    return result


async def execute_get_stock_peers(input: dict) -> dict:
    """Fetch peer companies via FMP (cached 24h)."""
    ticker = input["ticker"].upper().strip()
    cache_key = f"peers:{ticker}"
    cached = _get_cached(cache_key)
    if cached is not None:
        return cached

    try:
        data = await _fmp_get("/stock-peers", params={"symbol": ticker})
    except Exception as e:
        logger.error(f"FMP stock peers failed for {ticker}: {e}")
        return {"error": f"Failed to fetch peers for {ticker}: {e}"}

    if not data:
        return {"error": f"No peer data found for {ticker}"}

    peers: list = []
    if isinstance(data, list) and data:
        first = data[0]
        if isinstance(first, str):
            # Shape A: ["MSFT", "GOOGL", ...] — flat list of tickers
            peers = data
        elif isinstance(first, dict):
            # Shape B: [{"symbol": "AAPL", "peersList": [...]}] — legacy wrapper
            peers = first.get("peersList") or first.get("peers") or []
            if not peers:
                # Shape C: [{"symbol": "MSFT"}, {"symbol": "GOOGL"}, ...] — list of peer objects
                peers = [
                    item["symbol"] for item in data
                    if isinstance(item, dict) and item.get("symbol") and item["symbol"] != ticker
                ]
    elif isinstance(data, dict):
        # Shape D: {"symbol": "AAPL", "peersList": [...]} — single object (not in array)
        peers = data.get("peersList") or data.get("peers") or []
    result = {"symbol": ticker, "peers": peers}
    _set_cached(cache_key, result, ttl_seconds=86400)  # 24h TTL
    return result


async def execute_search_symbol(input: dict) -> dict:
    """Search for ticker symbols by name or keyword via FMP."""
    query = input["query"].strip()
    limit = min(input.get("limit", 10), 30)

    try:
        data = await _fmp_get(
            "/search-name", params={"query": query, "limit": limit}
        )
    except Exception as e:
        logger.error(f"FMP symbol search failed for '{query}': {e}")
        return {"error": f"Failed to search for '{query}': {e}"}

    if not data:
        return {"query": query, "count": 0, "results": []}

    results = []
    for item in data[:limit]:
        results.append({
            "symbol": item.get("symbol", ""),
            "name": item.get("name", ""),
            "exchange": item.get("stockExchange", ""),
            "currency": item.get("currency", ""),
        })

    return {"query": query, "count": len(results), "results": results}


async def execute_get_financial_growth(input: dict) -> dict:
    """Fetch financial growth rates via FMP."""
    ticker = input["ticker"].upper().strip()
    period = input.get("period", "annual")
    limit = min(input.get("limit", 4), 20)

    try:
        data = await _fmp_get(
            "/financial-growth",
            params={"symbol": ticker, "period": period, "limit": limit},
        )
    except Exception as e:
        logger.error(f"FMP financial growth failed for {ticker}: {e}")
        return {"error": f"Failed to fetch growth data for {ticker}: {e}"}

    if not data:
        return {"error": f"No financial growth data found for {ticker}"}

    results = []
    for entry in data[:limit]:
        results.append({
            "date": entry.get("date", ""),
            "period": entry.get("period", ""),
            "revenue_growth": entry.get("revenueGrowth"),
            "net_income_growth": entry.get("netIncomeGrowth"),
            "eps_growth": entry.get("epsgrowth"),
            "operating_income_growth": entry.get("operatingIncomeGrowth"),
            "gross_profit_growth": entry.get("grossProfitGrowth"),
            "free_cash_flow_growth": entry.get("freeCashFlowGrowth"),
            "debt_growth": entry.get("debtGrowth"),
            "dividend_growth": entry.get("dividendsperShareGrowth"),
        })

    return {
        "symbol": ticker,
        "period": period,
        "count": len(results),
        "growth": results,
    }


async def execute_get_intraday_prices(input: dict) -> dict:
    """Fetch intraday OHLCV candles via FMP."""
    ticker = input["ticker"].upper().strip()
    timeframe = input.get("timeframe", "5min")

    now = datetime.now(timezone.utc)
    from_date = input.get("from_date", now.strftime("%Y-%m-%d"))
    to_date = input.get("to_date", now.strftime("%Y-%m-%d"))

    try:
        data = await _fmp_get(
            f"/historical-chart/{timeframe}",
            params={"symbol": ticker, "from": from_date, "to": to_date},
        )
    except Exception as e:
        logger.error(f"FMP intraday prices failed for {ticker}: {e}")
        return {"error": f"Failed to fetch intraday prices for {ticker}: {e}"}

    if not data:
        return {"error": f"No intraday data found for {ticker}"}

    # Return in chronological order (FMP returns newest first)
    candles = []
    for bar in reversed(data[:200]):
        candles.append({
            "date": bar.get("date", ""),
            "open": bar.get("open"),
            "high": bar.get("high"),
            "low": bar.get("low"),
            "close": bar.get("close"),
            "volume": bar.get("volume"),
        })

    return {
        "symbol": ticker,
        "timeframe": timeframe,
        "count": len(candles),
        "candles": candles,
    }


async def execute_get_press_releases(input: dict) -> dict:
    """Fetch recent press releases for a company via FMP."""
    ticker = input["ticker"].upper().strip()
    limit = min(input.get("limit", 10), 30)

    try:
        data = await _fmp_get(
            "/news/press-releases",
            params={"symbols": ticker, "limit": limit},
        )
    except Exception as e:
        logger.error(f"FMP press releases failed for {ticker}: {e}")
        return {"error": f"Failed to fetch press releases for {ticker}: {e}"}

    if not data:
        return {"symbol": ticker, "count": 0, "releases": []}

    results = []
    for release in data[:limit]:
        text = release.get("text", "") or ""
        if len(text) > 500:
            text = text[:500] + "..."
        results.append({
            "title": release.get("title", ""),
            "date": release.get("date", ""),
            "text": text,
            "symbol": release.get("symbol", ticker),
        })

    return {"symbol": ticker, "count": len(results), "releases": results}


async def execute_get_financial_scores(input: dict) -> dict:
    """Fetch financial health scores (Z-Score, Piotroski) via FMP."""
    ticker = input["ticker"].upper().strip()

    try:
        data = await _fmp_get("/financial-scores", params={"symbol": ticker})
    except Exception as e:
        logger.error(f"FMP financial scores failed for {ticker}: {e}")
        return {"error": f"Failed to fetch financial scores for {ticker}: {e}"}

    if not data:
        return {"error": f"No financial scores found for {ticker}"}

    scores = data[0] if isinstance(data, list) else data
    return {
        "symbol": ticker,
        "altman_z_score": scores.get("altmanZScore"),
        "piotroski_score": scores.get("piotroskiScore"),
        "working_capital": scores.get("workingCapital"),
        "total_assets": scores.get("totalAssets"),
        "retained_earnings": scores.get("retainedEarnings"),
        "ebit": scores.get("ebit"),
        "market_cap": scores.get("marketCap"),
        "total_liabilities": scores.get("totalLiabilities"),
        "revenue": scores.get("revenue"),
    }


async def execute_get_industry_performance(input: dict) -> dict:
    """Fetch industry-level performance snapshot via FMP (cached 1h)."""
    date = input.get("date") or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    cache_key = f"industry_perf:{date}"
    cached = _get_cached(cache_key)
    if cached is not None:
        return cached
    params: dict[str, Any] = {"date": date}

    try:
        data = await _fmp_get("/industry-performance-snapshot", params=params)
    except Exception as e:
        logger.error(f"FMP industry performance failed: {e}")
        return {"error": f"Failed to fetch industry performance: {e}"}

    if not data:
        return {"error": "No industry performance data available for this date"}

    results = []
    for industry in data[:50]:
        results.append({
            "industry": industry.get("industry", ""),
            "change_percent": industry.get("changesPercentage"),
        })

    # Guard against all-null data (same as sector performance)
    if results and all(r["change_percent"] is None for r in results):
        err = {"error": "Industry performance data unavailable. Try during market hours or after close."}
        _set_cached(cache_key, err, ttl_seconds=300)
        return err

    # Sort by absolute change to show biggest movers first
    results.sort(key=lambda x: abs(x.get("change_percent") or 0), reverse=True)
    result = {"count": len(results), "industries": results}
    _set_cached(cache_key, result, ttl_seconds=3600)  # 1h TTL
    return result


async def execute_get_treasury_rates(input: dict) -> dict:
    """Fetch US Treasury rates via FMP."""
    now = datetime.now(timezone.utc)
    from_date = input.get("from_date", now.strftime("%Y-%m-%d"))
    to_date = input.get("to_date", now.strftime("%Y-%m-%d"))

    try:
        data = await _fmp_get(
            "/treasury-rates",
            params={"from": from_date, "to": to_date},
        )
    except Exception as e:
        logger.error(f"FMP treasury rates failed: {e}")
        return {"error": f"Failed to fetch treasury rates: {e}"}

    if not data:
        return {"error": "No treasury rate data available"}

    entry = data[0] if isinstance(data, list) else data
    return {
        "date": entry.get("date", ""),
        "month_1": entry.get("month1"),
        "month_3": entry.get("month3"),
        "month_6": entry.get("month6"),
        "year_1": entry.get("year1"),
        "year_2": entry.get("year2"),
        "year_5": entry.get("year5"),
        "year_10": entry.get("year10"),
        "year_30": entry.get("year30"),
    }


async def execute_get_revenue_segmentation(input: dict) -> dict:
    """Fetch revenue segmentation (product or geographic) via FMP."""
    ticker = input["ticker"].upper().strip()
    seg_type = input.get("segment_type", "product")

    endpoint = (
        "/revenue-product-segmentation"
        if seg_type == "product"
        else "/revenue-geographic-segmentation"
    )

    try:
        data = await _fmp_get(endpoint, params={"symbol": ticker})
    except Exception as e:
        logger.error(f"FMP revenue segmentation failed for {ticker}: {e}")
        return {"error": f"Failed to fetch revenue segmentation for {ticker}: {e}"}

    if not data:
        return {"error": f"No revenue segmentation data found for {ticker}"}

    # FMP returns a list of dicts, each containing a date and segment breakdown
    results = []
    for period in data[:4]:
        if isinstance(period, dict):
            results.append(period)

    return {
        "symbol": ticker,
        "segment_type": seg_type,
        "count": len(results),
        "segments": results,
    }


async def execute_get_etf_holdings(input: dict) -> dict:
    """Fetch ETF holdings via FMP."""
    ticker = input["ticker"].upper().strip()

    try:
        data = await _fmp_get("/etf/holdings", params={"symbol": ticker})
    except Exception as e:
        logger.error(f"FMP ETF holdings failed for {ticker}: {e}")
        return {"error": f"Failed to fetch holdings for {ticker}: {e}"}

    if not data:
        return {"error": f"No holdings data found for {ticker}"}

    results = []
    for holding in data[:30]:
        results.append({
            "asset": holding.get("asset", ""),
            "name": holding.get("name", ""),
            "weight": holding.get("weightPercentage"),
            "shares": holding.get("sharesNumber"),
            "market_value": holding.get("marketValue"),
        })

    return {"symbol": ticker, "count": len(results), "holdings": results}


async def execute_get_ipo_calendar(input: dict) -> dict:
    """Fetch upcoming and recent IPOs via FMP."""
    now = datetime.now(timezone.utc)
    from_date = input.get("from_date", now.strftime("%Y-%m-%d"))
    to_date = input.get("to_date", (now + timedelta(days=30)).strftime("%Y-%m-%d"))

    try:
        data = await _fmp_get(
            "/ipos-calendar",
            params={"from": from_date, "to": to_date},
        )
    except Exception as e:
        logger.error(f"FMP IPO calendar failed: {e}")
        return {"error": f"Failed to fetch IPO calendar: {e}"}

    if not data:
        return {"count": 0, "from": from_date, "to": to_date, "ipos": []}

    results = []
    for ipo in data[:20]:
        results.append({
            "symbol": ipo.get("symbol", ""),
            "company": ipo.get("company", ""),
            "date": ipo.get("date", ""),
            "exchange": ipo.get("exchange", ""),
            "price_range": ipo.get("priceRange", ""),
            "shares_offered": ipo.get("shares"),
            "market_cap": ipo.get("marketCap"),
        })

    return {"count": len(results), "from": from_date, "to": to_date, "ipos": results}


async def execute_get_index_quote(input: dict) -> dict:
    """Fetch a real-time quote for a market index via FMP."""
    symbol = input["symbol"].strip()

    try:
        data = await _fmp_get("/quote", params={"symbol": symbol})
    except Exception as e:
        logger.error(f"FMP index quote failed for {symbol}: {e}")
        return {"error": f"Failed to fetch index quote for {symbol}: {e}"}

    if not data:
        return {"error": f"No quote data found for {symbol}"}

    q = data[0] if isinstance(data, list) else data
    return {
        "symbol": symbol,
        "name": q.get("name", ""),
        "price": q.get("price"),
        "change": q.get("change"),
        "change_percent": q.get("changesPercentage"),
        "day_low": q.get("dayLow"),
        "day_high": q.get("dayHigh"),
        "year_low": q.get("yearLow"),
        "year_high": q.get("yearHigh"),
        "previous_close": q.get("previousClose"),
        "timestamp": q.get("timestamp"),
    }


# ---------------------------------------------------------------------------
# Phase 2: Raven options flow tool
# ---------------------------------------------------------------------------

GET_RAVEN_OPTIONS_FLOW_SCHEMA: dict[str, Any] = {
    "name": "get_raven_options_flow",
    "description": (
        "Options flow analysis for ravens. Accepts explicit symbols (max 5), "
        "fetches option expiry dates and chains for nearest 2 expiries. "
        "Returns put/call ratio, unusual activity, top strikes, avg IV. "
        "NO position linkage — ravens provide the symbols."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "symbols": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Tickers to scan (max 5). Required.",
            },
            "vol_oi_threshold": {
                "type": "number",
                "description": "Min volume/OI ratio to flag unusual (default: 3.0)",
            },
            "min_volume": {
                "type": "integer",
                "description": "Min absolute volume to consider (default: 50)",
            },
        },
        "required": ["symbols"],
    },
}


async def execute_get_raven_options_flow(input: dict) -> dict:
    """Options flow analysis for ravens — FMP-based, no broker needed."""
    symbols = [s.upper().strip() for s in input.get("symbols", [])][:5]
    vol_oi_threshold = float(input.get("vol_oi_threshold", 3.0))
    min_volume = int(input.get("min_volume", 50))

    if not symbols:
        return {"error": "symbols array is required (max 5 tickers)"}

    results = {}
    for symbol in symbols:
        try:
            # Get expiry dates
            expiries_data = await _fmp_get(
                "/options/expiration-dates", params={"symbol": symbol}
            )
            if not expiries_data:
                results[symbol] = {"error": "No option expiries found"}
                continue

            # Take nearest 2 expiries
            expiry_dates = expiries_data[:2] if isinstance(expiries_data, list) else []
            if not expiry_dates:
                results[symbol] = {"error": "No expiry dates returned"}
                continue

            all_unusual = []
            total_call_vol = 0
            total_put_vol = 0
            iv_values = []
            top_strikes = []

            for expiry in expiry_dates:
                try:
                    chain = await _fmp_get(
                        "/options/chain",
                        params={"symbol": symbol, "expiration": expiry},
                    )
                    if not chain:
                        continue

                    for opt in chain:
                        vol = opt.get("volume") or 0
                        oi = opt.get("openInterest") or 0
                        iv = opt.get("impliedVolatility")
                        side = opt.get("side", "").lower()

                        if side == "call":
                            total_call_vol += vol
                        elif side == "put":
                            total_put_vol += vol

                        if iv is not None:
                            iv_values.append(float(iv))

                        if vol >= min_volume and oi > 10:
                            ratio = vol / oi
                            if ratio >= vol_oi_threshold:
                                all_unusual.append({
                                    "strike": opt.get("strike"),
                                    "expiry": expiry,
                                    "side": side,
                                    "volume": vol,
                                    "oi": oi,
                                    "vol_oi_ratio": round(ratio, 2),
                                    "iv": round(float(iv), 4) if iv else None,
                                    "last_price": opt.get("lastPrice"),
                                })

                        if vol > 0:
                            top_strikes.append({
                                "strike": opt.get("strike"),
                                "expiry": expiry,
                                "side": side,
                                "volume": vol,
                            })
                except Exception:
                    continue

            # Sort unusual by vol_oi_ratio
            all_unusual.sort(key=lambda x: -x.get("vol_oi_ratio", 0))
            top_strikes.sort(key=lambda x: -x.get("volume", 0))

            total_vol = total_call_vol + total_put_vol
            results[symbol] = {
                "put_call_ratio": round(total_put_vol / total_call_vol, 2) if total_call_vol > 0 else None,
                "unusual_activity": all_unusual[:10],
                "top_strikes": top_strikes[:5],
                "avg_iv": round(sum(iv_values) / len(iv_values), 4) if iv_values else None,
                "screened_contracts": total_vol,
                "expiries_checked": expiry_dates,
            }

        except Exception as e:
            results[symbol] = {"error": str(e)[:200]}

    return {"symbols": symbols, "results": results}


FMP_TOOL_SCHEMAS.append(GET_RAVEN_OPTIONS_FLOW_SCHEMA)


# ---------------------------------------------------------------------------
# Phase 0.5: 5 new FMP executors (previously broken stubs)
# ---------------------------------------------------------------------------


async def execute_get_income_statement(input: dict) -> dict:
    """Fetch income statement data via FMP."""
    ticker = input["ticker"].upper().strip()
    period = input.get("period", "annual")
    limit = min(input.get("limit", 4), 20)

    try:
        data = await _fmp_get(
            "/income-statement",
            params={"symbol": ticker, "period": period, "limit": limit},
        )
    except Exception as e:
        logger.error(f"FMP income statement failed for {ticker}: {e}")
        return {"error": f"Failed to fetch income statement for {ticker}: {e}"}

    if not data:
        return {"error": f"No income statement data found for {ticker}"}

    return {
        "symbol": ticker,
        "period": period,
        "count": len(data),
        "statements": data[:limit],
    }


async def execute_get_institutional_ownership(input: dict) -> dict:
    """Fetch top institutional holders via FMP."""
    ticker = input["ticker"].upper().strip()

    try:
        data = await _fmp_get(
            "/institutional-holder", params={"symbol": ticker}
        )
    except Exception as e:
        logger.error(f"FMP institutional ownership failed for {ticker}: {e}")
        return {"error": f"Failed to fetch institutional holders for {ticker}: {e}"}

    if not data:
        return {"error": f"No institutional ownership data found for {ticker}"}

    results = []
    for holder in data[:15]:
        results.append({
            "holder": holder.get("holder", ""),
            "shares": holder.get("shares"),
            "date_reported": holder.get("dateReported", ""),
            "change": holder.get("change"),
            "change_percent": holder.get("changeInSharesPercentage"),
        })

    return {"symbol": ticker, "count": len(results), "holders": results}


async def execute_get_upgrades_downgrades(input: dict) -> dict:
    """Alias for get_analyst_recommendations."""
    return await execute_get_analyst_recommendations(input)


async def execute_get_earnings_surprises(input: dict) -> dict:
    """Fetch historical earnings surprises via FMP."""
    ticker = input["ticker"].upper().strip()

    try:
        data = await _fmp_get(
            "/earnings-surprises", params={"symbol": ticker}
        )
    except Exception as e:
        logger.error(f"FMP earnings surprises failed for {ticker}: {e}")
        return {"error": f"Failed to fetch earnings surprises for {ticker}: {e}"}

    if not data:
        return {"error": f"No earnings surprises data found for {ticker}"}

    results = []
    for entry in data[:8]:
        results.append({
            "date": entry.get("date", ""),
            "eps_actual": entry.get("actualEarningResult"),
            "eps_estimated": entry.get("estimatedEarning"),
            "surprise": entry.get("earningsSurprise"),
        })

    return {"symbol": ticker, "count": len(results), "surprises": results}


async def execute_get_short_interest(input: dict) -> dict:
    """Fetch short interest data via FMP financial-scores fallback."""
    ticker = input["ticker"].upper().strip()

    # Try dedicated short-float endpoint first
    try:
        data = await _fmp_get(
            "/short-interest", params={"symbol": ticker}
        )
        if data:
            entry = data[0] if isinstance(data, list) else data
            return {
                "symbol": ticker,
                "short_interest": entry.get("shortInterest"),
                "short_percent_float": entry.get("shortPercentFloat"),
                "short_percent_outstanding": entry.get("shortPercentOutstanding"),
                "days_to_cover": entry.get("daysToCover"),
                "date": entry.get("date", ""),
            }
    except Exception:
        pass

    # Fallback to financial-scores (has some short data)
    try:
        data = await _fmp_get("/financial-scores", params={"symbol": ticker})
        if data:
            scores = data[0] if isinstance(data, list) else data
            return {
                "symbol": ticker,
                "short_interest": None,
                "short_percent_float": None,
                "note": "Short interest data unavailable. Financial scores returned as fallback.",
                "altman_z_score": scores.get("altmanZScore"),
                "piotroski_score": scores.get("piotroskiScore"),
            }
    except Exception as e:
        return {"error": f"Failed to fetch short interest for {ticker}: {e}"}

    return {"error": f"No short interest data available for {ticker}"}


# ---------------------------------------------------------------------------
# scan_watchlist_insiders — Fix 10c
# ---------------------------------------------------------------------------

SCAN_WATCHLIST_INSIDERS_SCHEMA: dict[str, Any] = {
    "name": "scan_watchlist_insiders",
    "description": (
        "Scan all watchlist tickers for recent insider buying activity in one call. "
        "Returns a ranked list of tickers with significant insider purchases (>$100K). "
        "More efficient than calling get_insider_transactions for each ticker individually."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "min_value": {
                "type": "number",
                "description": "Minimum insider transaction value to include in USD (default: 100000)",
            },
        },
        "required": [],
    },
}


def _parse_tickers_from_watchlist(text: str) -> list[str]:
    """Extract tickers from watchlist.md — matches **TICKER** or ## TICKER patterns."""
    import re
    patterns = [
        r'\*\*([A-Z]{1,5})(?:\s+\([^)]+\))?\s*(?:—|\*\*)',  # **DDOG (Datadog) —
        r'^##\s+([A-Z]{1,5})\b',                              # ## TICKER
        r'^\s*[-*]\s+([A-Z]{1,5})\b',                         # - AAPL or * AAPL (bullet list)
    ]
    tickers: list[str] = []
    for pat in patterns:
        tickers.extend(re.findall(pat, text, re.MULTILINE))
    # Deduplicate preserving order
    seen: set[str] = set()
    result: list[str] = []
    for t in tickers:
        if t not in seen:
            seen.add(t)
            result.append(t)
    return result


async def execute_scan_watchlist_insiders(input: dict) -> dict:
    """Scan watchlist tickers for significant insider buying."""
    min_value = float(input.get("min_value", 100_000))

    # Load watchlist tickers
    try:
        from pathlib import Path
        wl_path = Path(__file__).parent.parent.parent.parent / "data" / "woden_memory" / "watchlist.md"
        if not wl_path.exists():
            return {"error": "watchlist.md not found — add tickers to your watchlist first"}
        tickers = _parse_tickers_from_watchlist(wl_path.read_text(encoding="utf-8"))
    except Exception as e:
        return {"error": f"Failed to load watchlist: {e}"}

    if not tickers:
        return {"tickers_scanned": 0, "signals": [], "message": "No tickers found in watchlist.md"}

    signals: list[dict] = []
    errors: list[str] = []

    for ticker in tickers[:20]:  # cap at 20
        try:
            data = await _fmp_get("/insider-trading/search", params={"symbol": ticker, "limit": 10})
            if not data:
                continue
            for t in data:
                shares = t.get("securitiesTransacted", 0) or 0
                price = t.get("price", 0) or 0
                value = shares * price
                tx_type = (t.get("transactionType", "") or "").lower()
                if value >= min_value and "buy" in tx_type:
                    signals.append({
                        "ticker": ticker,
                        "insider": t.get("reportingName", "Unknown"),
                        "role": t.get("typeOfOwner", ""),
                        "date": t.get("filingDate", t.get("transactionDate", "")),
                        "shares": shares,
                        "price": price,
                        "value": round(value, 2),
                        "transaction_type": t.get("transactionType", ""),
                    })
        except Exception as e:
            errors.append(f"{ticker}: {e}")

    # Sort by value descending
    signals.sort(key=lambda x: x.get("value", 0), reverse=True)

    return {
        "tickers_scanned": len(tickers),
        "signals": signals[:20],
        "signal_count": len(signals),
        "min_value_filter": min_value,
        "errors": errors if errors else None,
    }


FMP_TOOL_SCHEMAS.append(SCAN_WATCHLIST_INSIDERS_SCHEMA)


# ---------------------------------------------------------------------------
# Executor map
# ---------------------------------------------------------------------------

FMP_TOOL_EXECUTORS: dict[str, Any] = {
    "get_company_news": execute_get_company_news,
    "get_company_profile": execute_get_company_profile,
    "get_earnings_calendar": execute_get_earnings_calendar,
    "get_market_news": execute_get_market_news,
    "get_basic_financials": execute_get_basic_financials,
    "get_sec_filings": execute_get_sec_filings,
    "get_insider_transactions": execute_get_insider_transactions,
    "get_historical_prices": execute_get_historical_prices,
    "get_company_earnings": execute_get_company_earnings,
    "get_analyst_recommendations": execute_get_analyst_recommendations,
    "get_price_target": execute_get_price_target,
    "get_technical_indicators": execute_get_technical_indicators,
    "get_sector_performance": execute_get_sector_performance,
    "get_stock_screener": execute_get_stock_screener,
    "get_dividends_calendar": execute_get_dividends_calendar,
    "get_financial_statements": execute_get_financial_statements,
    "get_market_movers": execute_get_market_movers,
    "get_economic_calendar": execute_get_economic_calendar,
    "get_fmp_quote": execute_get_fmp_quote,
    "get_stock_peers": execute_get_stock_peers,
    "search_symbol": execute_search_symbol,
    "get_financial_growth": execute_get_financial_growth,
    "get_intraday_prices": execute_get_intraday_prices,
    "get_press_releases": execute_get_press_releases,
    "get_financial_scores": execute_get_financial_scores,
    "get_industry_performance": execute_get_industry_performance,
    "get_treasury_rates": execute_get_treasury_rates,
    "get_revenue_segmentation": execute_get_revenue_segmentation,
    "get_etf_holdings": execute_get_etf_holdings,
    "get_ipo_calendar": execute_get_ipo_calendar,
    "get_index_quote": execute_get_index_quote,
    "scan_watchlist_insiders": execute_scan_watchlist_insiders,
    "get_income_statement": execute_get_income_statement,
    "get_institutional_ownership": execute_get_institutional_ownership,
    "get_upgrades_downgrades": execute_get_upgrades_downgrades,
    "get_earnings_surprises": execute_get_earnings_surprises,
    "get_short_interest": execute_get_short_interest,
    "get_raven_options_flow": execute_get_raven_options_flow,
}
