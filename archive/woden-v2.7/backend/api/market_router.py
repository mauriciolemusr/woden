"""
Woden Trading Assistant - Market Data API Router

REST API endpoints for market data, quotes, watchlists, and technical analysis.
"""

import logging
from datetime import date
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, HTTPException, Query, Depends
from pydantic import BaseModel, Field

from backend.market.calendar import MarketCalendar, get_market_calendar
from backend.market.indicators import (
    TechnicalIndicatorCalculator,
    get_indicator_calculator,
)
from backend.market.quotes import QuoteProvider, get_quote_provider
from backend.market.scanner import OpportunityScanner, get_opportunity_scanner
from backend.market.watchlist import WatchlistManager, get_watchlist_manager
from backend.broker.oauth import ETradeOAuthError
from backend.models.market import (
    MarketStatus,
    Quote,
    ScannerOpportunity,
    TechnicalIndicators,
    Watchlist,
)
from backend.models.enums import ScannerSignal

logger = logging.getLogger(__name__)

router = APIRouter(tags=["market"])


# Request/Response Models
class QuoteResponse(BaseModel):
    """Response model for a single quote."""

    symbol: str
    last_price: Decimal
    change: Optional[Decimal] = None
    change_percent: Optional[Decimal] = None
    bid: Optional[Decimal] = None
    ask: Optional[Decimal] = None
    volume: int
    high: Optional[Decimal] = None
    low: Optional[Decimal] = None
    open: Optional[Decimal] = None
    previous_close: Optional[Decimal] = None

    @classmethod
    def from_quote(cls, quote: Quote) -> "QuoteResponse":
        return cls(
            symbol=quote.symbol,
            last_price=quote.last_price,
            change=quote.change,
            change_percent=quote.change_percent,
            bid=quote.bid,
            ask=quote.ask,
            volume=quote.volume,
            high=quote.high,
            low=quote.low,
            open=quote.open,
            previous_close=quote.previous_close,
        )


class QuotesResponse(BaseModel):
    """Response model for multiple quotes."""

    quotes: dict[str, QuoteResponse]
    count: int
    error: str | None = None


class WatchlistRequest(BaseModel):
    """Request to create or update a watchlist."""

    name: str = Field(..., min_length=1, max_length=100)
    description: Optional[str] = Field(None, max_length=500)


class AddSymbolRequest(BaseModel):
    """Request to add a symbol to a watchlist."""

    symbol: str = Field(..., min_length=1, max_length=10)
    notes: Optional[str] = Field(None, max_length=500)
    alert_price_above: Optional[Decimal] = Field(None, ge=0)
    alert_price_below: Optional[Decimal] = Field(None, ge=0)
    priority: int = Field(default=0, ge=0, le=10)


class UpdateAlertsRequest(BaseModel):
    """Request to update symbol alerts."""

    alert_price_above: Optional[Decimal] = Field(None, ge=0)
    alert_price_below: Optional[Decimal] = Field(None, ge=0)
    notes: Optional[str] = Field(None, max_length=500)


class WatchlistResponse(BaseModel):
    """Response model for a watchlist."""

    id: str
    name: str
    description: Optional[str]
    symbols: list[str]
    is_default: bool
    item_count: int

    @classmethod
    def from_watchlist(cls, watchlist: Watchlist) -> "WatchlistResponse":
        return cls(
            id=watchlist.id,
            name=watchlist.name,
            description=watchlist.description,
            symbols=watchlist.symbols,
            is_default=watchlist.is_default,
            item_count=len(watchlist.items),
        )


class OpportunityResponse(BaseModel):
    """Response model for a scanner opportunity."""

    symbol: str
    signal: str
    strength: str
    current_price: Decimal
    description: str
    confidence: Decimal

    @classmethod
    def from_opportunity(cls, opp: ScannerOpportunity) -> "OpportunityResponse":
        return cls(
            symbol=opp.symbol,
            signal=opp.signal.value,
            strength=opp.strength.value,
            current_price=opp.current_price,
            description=opp.description,
            confidence=opp.confidence,
        )


class ScanResponse(BaseModel):
    """Response model for scanner results."""

    opportunities: list[OpportunityResponse]
    count: int
    buy_count: int
    sell_count: int


# Dependency injection
def get_quote_provider_dep() -> QuoteProvider:
    return get_quote_provider()


def get_watchlist_manager_dep() -> WatchlistManager:
    return get_watchlist_manager()


def get_indicator_calculator_dep() -> TechnicalIndicatorCalculator:
    return get_indicator_calculator()


def get_market_calendar_dep() -> MarketCalendar:
    return get_market_calendar()


def get_opportunity_scanner_dep() -> OpportunityScanner:
    return get_opportunity_scanner()


# Quote Endpoints
@router.get("/quotes/{symbol}", response_model=QuoteResponse)
async def get_quote(
    symbol: str,
    quote_provider: QuoteProvider = Depends(get_quote_provider_dep),
) -> QuoteResponse:
    """Get a quote for a single symbol."""
    quote = await quote_provider.get_quote(symbol)
    if not quote:
        raise HTTPException(status_code=404, detail=f"Quote not found for {symbol}")
    return QuoteResponse.from_quote(quote)


@router.get("/quotes", response_model=QuotesResponse)
async def get_quotes(
    symbols: str = Query(..., description="Comma-separated list of symbols"),
    quote_provider: QuoteProvider = Depends(get_quote_provider_dep),
) -> QuotesResponse:
    """Get quotes for multiple symbols."""
    symbol_list = [s.strip().upper() for s in symbols.split(",") if s.strip()]
    if not symbol_list:
        raise HTTPException(status_code=400, detail="No symbols provided")

    if len(symbol_list) > 50:
        raise HTTPException(status_code=400, detail="Maximum 50 symbols per request")

    quotes = await quote_provider.get_quotes(symbol_list)
    return QuotesResponse(
        quotes={s: QuoteResponse.from_quote(q) for s, q in quotes.items()},
        count=len(quotes),
    )


@router.delete("/quotes/cache/{symbol}")
async def invalidate_quote_cache(
    symbol: str,
    quote_provider: QuoteProvider = Depends(get_quote_provider_dep),
) -> dict:
    """Invalidate cached quote for a symbol."""
    quote_provider.invalidate(symbol)
    return {"status": "ok", "message": f"Cache invalidated for {symbol}"}


@router.delete("/quotes/cache")
async def invalidate_all_quote_cache(
    quote_provider: QuoteProvider = Depends(get_quote_provider_dep),
) -> dict:
    """Invalidate all cached quotes."""
    quote_provider.invalidate_all()
    return {"status": "ok", "message": "All quote cache invalidated"}


@router.get("/quotes/cache/info")
async def get_cache_info(
    quote_provider: QuoteProvider = Depends(get_quote_provider_dep),
) -> dict:
    """Get quote cache statistics."""
    return quote_provider.cache_info


# Watchlist Endpoints
@router.get("/watchlists", response_model=list[WatchlistResponse])
async def list_watchlists(
    watchlist_manager: WatchlistManager = Depends(get_watchlist_manager_dep),
) -> list[WatchlistResponse]:
    """Get all watchlists."""
    watchlists = watchlist_manager.get_all_watchlists()
    return [WatchlistResponse.from_watchlist(wl) for wl in watchlists]


@router.post("/watchlists", response_model=WatchlistResponse)
async def create_watchlist(
    request: WatchlistRequest,
    watchlist_manager: WatchlistManager = Depends(get_watchlist_manager_dep),
) -> WatchlistResponse:
    """Create a new watchlist."""
    watchlist = watchlist_manager.create_watchlist(
        name=request.name, description=request.description
    )
    return WatchlistResponse.from_watchlist(watchlist)


@router.get("/watchlists/{watchlist_id}", response_model=WatchlistResponse)
async def get_watchlist(
    watchlist_id: str,
    watchlist_manager: WatchlistManager = Depends(get_watchlist_manager_dep),
) -> WatchlistResponse:
    """Get a watchlist by ID."""
    watchlist = watchlist_manager.get_watchlist(watchlist_id)
    if not watchlist:
        raise HTTPException(status_code=404, detail="Watchlist not found")
    return WatchlistResponse.from_watchlist(watchlist)


@router.put("/watchlists/{watchlist_id}", response_model=WatchlistResponse)
async def update_watchlist(
    watchlist_id: str,
    request: WatchlistRequest,
    watchlist_manager: WatchlistManager = Depends(get_watchlist_manager_dep),
) -> WatchlistResponse:
    """Update a watchlist."""
    watchlist = watchlist_manager.update_watchlist(
        watchlist_id=watchlist_id,
        name=request.name,
        description=request.description,
    )
    if not watchlist:
        raise HTTPException(status_code=404, detail="Watchlist not found")
    return WatchlistResponse.from_watchlist(watchlist)


@router.delete("/watchlists/{watchlist_id}")
async def delete_watchlist(
    watchlist_id: str,
    watchlist_manager: WatchlistManager = Depends(get_watchlist_manager_dep),
) -> dict:
    """Delete a watchlist."""
    if not watchlist_manager.delete_watchlist(watchlist_id):
        raise HTTPException(
            status_code=400, detail="Cannot delete watchlist (not found or is default)"
        )
    return {"status": "ok", "message": "Watchlist deleted"}


@router.post("/watchlists/{watchlist_id}/symbols", response_model=WatchlistResponse)
async def add_symbol_to_watchlist(
    watchlist_id: str,
    request: AddSymbolRequest,
    watchlist_manager: WatchlistManager = Depends(get_watchlist_manager_dep),
) -> WatchlistResponse:
    """Add a symbol to a watchlist."""
    watchlist = watchlist_manager.add_symbol(
        symbol=request.symbol,
        watchlist_id=watchlist_id,
        notes=request.notes,
        alert_price_above=request.alert_price_above,
        alert_price_below=request.alert_price_below,
        priority=request.priority,
    )
    if not watchlist:
        raise HTTPException(status_code=404, detail="Watchlist not found")
    return WatchlistResponse.from_watchlist(watchlist)


@router.delete("/watchlists/{watchlist_id}/symbols/{symbol}")
async def remove_symbol_from_watchlist(
    watchlist_id: str,
    symbol: str,
    watchlist_manager: WatchlistManager = Depends(get_watchlist_manager_dep),
) -> WatchlistResponse:
    """Remove a symbol from a watchlist."""
    watchlist = watchlist_manager.remove_symbol(
        symbol=symbol, watchlist_id=watchlist_id
    )
    if not watchlist:
        raise HTTPException(status_code=404, detail="Watchlist not found")
    return WatchlistResponse.from_watchlist(watchlist)


@router.put("/watchlists/{watchlist_id}/symbols/{symbol}/alerts")
async def update_symbol_alerts(
    watchlist_id: str,
    symbol: str,
    request: UpdateAlertsRequest,
    watchlist_manager: WatchlistManager = Depends(get_watchlist_manager_dep),
) -> WatchlistResponse:
    """Update alerts for a symbol in a watchlist."""
    watchlist = watchlist_manager.update_symbol_alerts(
        symbol=symbol,
        watchlist_id=watchlist_id,
        alert_price_above=request.alert_price_above,
        alert_price_below=request.alert_price_below,
        notes=request.notes,
    )
    if not watchlist:
        raise HTTPException(status_code=404, detail="Symbol or watchlist not found")
    return WatchlistResponse.from_watchlist(watchlist)


@router.post("/watchlists/{watchlist_id}/set-default")
async def set_default_watchlist(
    watchlist_id: str,
    watchlist_manager: WatchlistManager = Depends(get_watchlist_manager_dep),
) -> dict:
    """Set a watchlist as the default."""
    if not watchlist_manager.set_default_watchlist(watchlist_id):
        raise HTTPException(status_code=404, detail="Watchlist not found")
    return {"status": "ok", "message": "Default watchlist updated"}


@router.get("/watchlists/{watchlist_id}/quotes", response_model=QuotesResponse)
async def get_watchlist_quotes(
    watchlist_id: str,
    watchlist_manager: WatchlistManager = Depends(get_watchlist_manager_dep),
    quote_provider: QuoteProvider = Depends(get_quote_provider_dep),
) -> QuotesResponse:
    """Get quotes for all symbols in a watchlist."""
    watchlist = watchlist_manager.get_watchlist(watchlist_id)
    if not watchlist:
        raise HTTPException(status_code=404, detail="Watchlist not found")

    if not watchlist.symbols:
        return QuotesResponse(quotes={}, count=0)

    try:
        quotes = await quote_provider.get_quotes(watchlist.symbols)
    except ETradeOAuthError:
        return QuotesResponse(quotes={}, count=0, error="Broker authentication required")
    except Exception as e:
        logger.error(f"Error fetching watchlist quotes: {e}")
        return QuotesResponse(quotes={}, count=0, error=str(e))
    return QuotesResponse(
        quotes={s: QuoteResponse.from_quote(q) for s, q in quotes.items()},
        count=len(quotes),
    )


# Market Calendar Endpoints
@router.get("/status", response_model=MarketStatus)
async def get_market_status(
    market_calendar: MarketCalendar = Depends(get_market_calendar_dep),
) -> MarketStatus:
    """Get current market status."""
    return market_calendar.get_market_status()


@router.get("/calendar/is-trading-day")
async def is_trading_day(
    check_date: Optional[date] = None,
    market_calendar: MarketCalendar = Depends(get_market_calendar_dep),
) -> dict:
    """Check if a date is a trading day."""
    d = check_date or date.today()
    is_trading = market_calendar.is_trading_day(d)
    holiday_name = market_calendar.get_holiday_name(d) if not is_trading else None

    return {
        "date": d.isoformat(),
        "is_trading_day": is_trading,
        "is_holiday": market_calendar.is_holiday(d),
        "holiday_name": holiday_name,
        "is_early_close": market_calendar.is_early_close(d),
    }


@router.get("/calendar/trading-days")
async def get_trading_days(
    start_date: date,
    end_date: date,
    market_calendar: MarketCalendar = Depends(get_market_calendar_dep),
) -> dict:
    """Get list of trading days in a date range."""
    if end_date < start_date:
        raise HTTPException(status_code=400, detail="end_date must be after start_date")

    if (end_date - start_date).days > 365:
        raise HTTPException(status_code=400, detail="Maximum range is 365 days")

    trading_days = market_calendar.get_trading_days(start_date, end_date)
    return {
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
        "trading_days": [d.isoformat() for d in trading_days],
        "count": len(trading_days),
    }


# Scanner Endpoints
@router.post("/scanner/scan", response_model=ScanResponse)
async def run_scan(
    symbols: Optional[str] = Query(
        None, description="Comma-separated list of symbols (uses watchlist if not provided)"
    ),
    min_confidence: Optional[Decimal] = Query(
        None, description="Minimum confidence threshold (0-1)"
    ),
    scanner: OpportunityScanner = Depends(get_opportunity_scanner_dep),
) -> ScanResponse:
    """Run the opportunity scanner."""
    symbol_list = None
    if symbols:
        symbol_list = [s.strip().upper() for s in symbols.split(",") if s.strip()]

    opportunities = await scanner.scan(symbol_list)

    if min_confidence:
        opportunities = [opp for opp in opportunities if opp.confidence >= min_confidence]

    buy_opps = scanner.get_buy_opportunities()
    sell_opps = scanner.get_sell_opportunities()

    return ScanResponse(
        opportunities=[OpportunityResponse.from_opportunity(opp) for opp in opportunities],
        count=len(opportunities),
        buy_count=len(buy_opps),
        sell_count=len(sell_opps),
    )


@router.get("/scanner/opportunities", response_model=ScanResponse)
async def get_opportunities(
    signal: Optional[str] = Query(None, description="Filter by signal type"),
    direction: Optional[str] = Query(None, description="Filter by direction (buy/sell)"),
    min_confidence: Optional[Decimal] = Query(None, description="Minimum confidence"),
    scanner: OpportunityScanner = Depends(get_opportunity_scanner_dep),
) -> ScanResponse:
    """Get current scanner opportunities."""
    opportunities = scanner.get_opportunities(min_confidence)

    if signal:
        try:
            signal_enum = ScannerSignal(signal)
            opportunities = [opp for opp in opportunities if opp.signal == signal_enum]
        except ValueError:
            raise HTTPException(status_code=400, detail=f"Invalid signal type: {signal}")

    if direction:
        if direction.lower() == "buy":
            opportunities = scanner.get_buy_opportunities()
        elif direction.lower() == "sell":
            opportunities = scanner.get_sell_opportunities()
        else:
            raise HTTPException(status_code=400, detail="Direction must be 'buy' or 'sell'")

    buy_opps = scanner.get_buy_opportunities()
    sell_opps = scanner.get_sell_opportunities()

    return ScanResponse(
        opportunities=[OpportunityResponse.from_opportunity(opp) for opp in opportunities],
        count=len(opportunities),
        buy_count=len(buy_opps),
        sell_count=len(sell_opps),
    )


# Indicators Endpoint
@router.get("/indicators/{symbol}")
async def get_indicators(
    symbol: str,
    scanner: OpportunityScanner = Depends(get_opportunity_scanner_dep),
    indicator_calculator: TechnicalIndicatorCalculator = Depends(
        get_indicator_calculator_dep
    ),
) -> dict:
    """Get technical indicators for a symbol."""
    history = scanner.get_price_history(symbol.upper())
    if not history:
        raise HTTPException(
            status_code=404,
            detail=f"No price history available for {symbol}. Run scanner first.",
        )

    indicators = indicator_calculator.get_all_indicators(symbol.upper(), history)

    return {
        "symbol": symbol.upper(),
        "rsi": {
            "value": float(indicators.rsi.value) if indicators.rsi else None,
            "signal": indicators.rsi.signal.value if indicators.rsi else None,
            "period": indicators.rsi.period if indicators.rsi else None,
        }
        if indicators.rsi
        else None,
        "macd": {
            "macd_line": float(indicators.macd.macd_line) if indicators.macd else None,
            "signal_line": float(indicators.macd.signal_line)
            if indicators.macd
            else None,
            "histogram": float(indicators.macd.histogram) if indicators.macd else None,
            "signal": indicators.macd.signal.value if indicators.macd else None,
        }
        if indicators.macd
        else None,
        "sma_20": float(indicators.sma_20.value) if indicators.sma_20 else None,
        "sma_50": float(indicators.sma_50.value) if indicators.sma_50 else None,
        "sma_200": float(indicators.sma_200.value) if indicators.sma_200 else None,
        "overall_signal": indicators.overall_signal.value,
    }
