"""
Woden Trading Assistant - Position Router API

REST API endpoints for position management.
Uses E*Trade broker singletons for live portfolio data.
"""
from datetime import datetime
from decimal import Decimal
from typing import Optional
import logging

from fastapi import APIRouter, HTTPException, Depends, Query
from pydantic import BaseModel, Field

from backend.models import StopType
from backend.trading.position_manager import PositionManager, PositionError, PositionNotFoundError
from backend.broker.accounts import AccountOperations


logger = logging.getLogger(__name__)

router = APIRouter(tags=["positions"])


# Request/Response Models
class PositionResponse(BaseModel):
    """Response containing a position."""
    id: str
    symbol: str
    side: str
    quantity: int
    entry_quantity: int
    entry_price: str
    current_price: Optional[str] = None
    average_cost: str
    unrealized_pnl: str
    unrealized_pnl_percent: str
    realized_pnl: str = "0"
    total_pnl: str
    market_value: Optional[str] = None
    status: str = "open"
    strategy: Optional[str] = None
    has_stop_monitor: bool = False
    stop_price: Optional[str] = None
    opened_at: Optional[datetime] = None
    last_updated: Optional[datetime] = None


class PositionListResponse(BaseModel):
    """Response containing list of positions."""
    positions: list[PositionResponse]
    total: int
    open_count: int
    broker_connected: bool = True


class PortfolioSummaryResponse(BaseModel):
    """Portfolio summary statistics."""
    position_count: int
    total_market_value: str
    total_unrealized_pnl: str
    total_realized_pnl: str = "0"
    total_pnl: str
    positions: list[dict]
    broker_connected: bool = True


class AddStopRequest(BaseModel):
    """Request to add stop monitor to position."""
    stop_type: StopType = Field(..., description="Type of stop loss")
    stop_price: Optional[Decimal] = Field(None, description="Fixed stop price")
    stop_percentage: Optional[Decimal] = Field(None, ge=0, le=100, description="Stop as % from entry")
    trail_amount: Optional[Decimal] = Field(None, ge=0, description="Trail amount for trailing stop")
    take_profit_1: Optional[Decimal] = Field(None, description="First take profit target")
    take_profit_1_pct: Optional[Decimal] = Field(None, ge=0, le=100, description="% to sell at TP1")
    take_profit_2: Optional[Decimal] = Field(None, description="Second take profit target")
    take_profit_2_pct: Optional[Decimal] = Field(None, ge=0, le=100, description="% to sell at TP2")


class ClosePositionRequest(BaseModel):
    """Request to close a position."""
    quantity: Optional[int] = Field(None, gt=0, description="Shares to close (None = all)")
    price: Decimal = Field(..., gt=0, description="Exit price")


class UpdatePriceRequest(BaseModel):
    """Request to update position price."""
    price: Decimal = Field(..., gt=0, description="Current price")


# Dependency injection (kept for stop/close endpoints)
def get_position_manager() -> PositionManager:
    """Get the position manager instance."""
    return PositionManager()


def _broker_position_to_response(p, idx: int) -> PositionResponse:
    """Map a broker Position dataclass to PositionResponse."""
    return PositionResponse(
        id=f"etrade-{idx}",
        symbol=p.symbol,
        side=p.position_type,
        quantity=int(p.quantity),
        entry_quantity=int(p.quantity),
        entry_price=str(p.average_cost),
        current_price=str(p.current_price),
        average_cost=str(p.average_cost),
        unrealized_pnl=str(p.pnl),
        unrealized_pnl_percent=str(p.pnl_percent),
        total_pnl=str(p.pnl),
        market_value=str(p.market_value),
    )


def _empty_position_list(connected: bool = False) -> PositionListResponse:
    return PositionListResponse(
        positions=[], total=0, open_count=0, broker_connected=connected,
    )


def _empty_summary(connected: bool = False) -> PortfolioSummaryResponse:
    return PortfolioSummaryResponse(
        position_count=0,
        total_market_value="0",
        total_unrealized_pnl="0",
        total_pnl="0",
        positions=[],
        broker_connected=connected,
    )


async def _fetch_portfolio():
    """Fetch portfolio from E*Trade broker singletons. Returns None if not connected."""
    # Re-read module-level singletons each call (they change after auth)
    from backend.ai.tools.broker import _etrade_client, _account_id_key
    if not _etrade_client or not _account_id_key:
        return None
    ops = AccountOperations(_etrade_client)
    return await ops.get_portfolio(_account_id_key)


# Endpoints
@router.get("", response_model=PositionListResponse)
async def list_positions(
    symbol: Optional[str] = Query(None, description="Filter by symbol"),
    limit: int = Query(50, ge=1, le=100),
):
    """List all positions from E*Trade."""
    portfolio = await _fetch_portfolio()
    if portfolio is None:
        return _empty_position_list(connected=False)

    positions = portfolio.positions
    if symbol:
        positions = [p for p in positions if p.symbol.upper() == symbol.upper()]
    positions = positions[:limit]

    responses = [_broker_position_to_response(p, i) for i, p in enumerate(positions)]
    return PositionListResponse(
        positions=responses,
        total=len(responses),
        open_count=len(responses),
        broker_connected=True,
    )


@router.get("/open", response_model=PositionListResponse)
async def list_open_positions():
    """Get all open positions from E*Trade."""
    portfolio = await _fetch_portfolio()
    if portfolio is None:
        return _empty_position_list(connected=False)

    responses = [_broker_position_to_response(p, i) for i, p in enumerate(portfolio.positions)]
    return PositionListResponse(
        positions=responses,
        total=len(responses),
        open_count=len(responses),
        broker_connected=True,
    )


@router.get("/summary", response_model=PortfolioSummaryResponse)
async def get_portfolio_summary():
    """Get portfolio summary from E*Trade."""
    portfolio = await _fetch_portfolio()
    if portfolio is None:
        return _empty_summary(connected=False)

    total_unrealized = sum(p.pnl for p in portfolio.positions)
    position_dicts = [
        {
            "symbol": p.symbol,
            "quantity": int(p.quantity),
            "current_price": float(p.current_price),
            "market_value": float(p.market_value),
            "pnl": float(p.pnl),
            "pnl_percent": float(p.pnl_percent),
        }
        for p in portfolio.positions
    ]

    return PortfolioSummaryResponse(
        position_count=len(portfolio.positions),
        total_market_value=str(portfolio.total_market_value),
        total_unrealized_pnl=str(total_unrealized),
        total_pnl=str(portfolio.total_pnl),
        positions=position_dicts,
        broker_connected=True,
    )


@router.get("/symbol/{symbol}", response_model=Optional[PositionResponse])
async def get_position_by_symbol(symbol: str):
    """Get open position for a symbol from E*Trade."""
    portfolio = await _fetch_portfolio()
    if portfolio is None:
        return None
    for i, p in enumerate(portfolio.positions):
        if p.symbol.upper() == symbol.upper():
            return _broker_position_to_response(p, i)
    return None


@router.post("/{position_id}/stop", response_model=PositionResponse)
async def add_stop_monitor(
    position_id: str,
    request: AddStopRequest,
    position_manager: PositionManager = Depends(get_position_manager),
):
    """
    Add or update stop monitor for a position.

    Supports fixed price, percentage, and trailing stops.
    Can also set take profit targets.
    """
    try:
        # Build take profit targets
        tp_targets = []
        if request.take_profit_1 and request.take_profit_1_pct:
            tp_targets.append((request.take_profit_1, request.take_profit_1_pct))
        if request.take_profit_2 and request.take_profit_2_pct:
            tp_targets.append((request.take_profit_2, request.take_profit_2_pct))

        position = position_manager.add_stop_monitor(
            position_id=position_id,
            stop_type=request.stop_type,
            stop_price=request.stop_price,
            stop_percentage=request.stop_percentage,
            trail_amount=request.trail_amount,
            take_profit_targets=tp_targets if tp_targets else None,
        )

        return PositionResponse.from_position(position)

    except PositionNotFoundError:
        raise HTTPException(status_code=404, detail="Position not found")
    except PositionError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.delete("/{position_id}/stop")
async def remove_stop_monitor(
    position_id: str,
    position_manager: PositionManager = Depends(get_position_manager),
):
    """Remove stop monitor from a position."""
    position = position_manager.get_position(position_id)
    if not position:
        raise HTTPException(status_code=404, detail="Position not found")

    if not position.stop_monitor:
        return {"message": "Position has no stop monitor"}

    # Remove by setting to None
    updated = position.model_copy(update={"stop_monitor": None})
    position_manager._positions[position_id] = updated

    return {"message": "Stop monitor removed", "position_id": position_id}


@router.post("/{position_id}/close", response_model=PositionResponse)
async def close_position(
    position_id: str,
    request: ClosePositionRequest,
    position_manager: PositionManager = Depends(get_position_manager),
):
    """
    Close or partially close a position.

    If quantity is not specified, closes the entire position.
    """
    try:
        position = position_manager.close_position(
            position_id=position_id,
            exit_price=request.price,
            exit_quantity=request.quantity,
        )

        return PositionResponse.from_position(position)

    except PositionNotFoundError:
        raise HTTPException(status_code=404, detail="Position not found")
    except PositionError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.patch("/{position_id}/price", response_model=PositionResponse)
async def update_position_price(
    position_id: str,
    request: UpdatePriceRequest,
    position_manager: PositionManager = Depends(get_position_manager),
):
    """
    Update position with current market price.

    Recalculates P&L and updates trailing stops if applicable.
    """
    try:
        position = position_manager.update_trailing_stop(
            position_id=position_id,
            current_price=request.price,
        )

        return PositionResponse.from_position(position)

    except PositionNotFoundError:
        raise HTTPException(status_code=404, detail="Position not found")
    except PositionError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/refresh-prices")
async def refresh_all_prices(
    position_manager: PositionManager = Depends(get_position_manager),
):
    """
    Refresh prices for all open positions.

    Uses the configured quote provider to fetch current prices.
    """
    updated = await position_manager.update_prices()

    return {
        "updated_count": len(updated),
        "positions": [
            {
                "id": p.id,
                "symbol": p.symbol,
                "current_price": str(p.current_price) if p.current_price else None,
                "unrealized_pnl": str(p.unrealized_pnl),
            }
            for p in updated
        ],
    }


@router.post("/check-stops")
async def check_stop_triggers(
    position_manager: PositionManager = Depends(get_position_manager),
):
    """
    Check all positions for stop loss or take profit triggers.

    Returns list of triggered stops.
    """
    triggers = await position_manager.check_stops()

    return {
        "trigger_count": len(triggers),
        "triggers": [
            {
                "position_id": t.position_id,
                "trigger_type": t.trigger_type,
                "trigger_price": str(t.trigger_price),
                "current_price": str(t.current_price),
                "quantity": t.quantity,
                "timestamp": t.timestamp.isoformat(),
            }
            for t in triggers
        ],
    }


@router.post("/monitoring/start")
async def start_monitoring(
    interval: float = Query(5.0, ge=1, le=60, description="Check interval in seconds"),
    position_manager: PositionManager = Depends(get_position_manager),
):
    """Start background position monitoring."""
    await position_manager.start_monitoring(interval=interval)

    return {"message": "Position monitoring started", "interval_seconds": interval}


@router.post("/monitoring/stop")
async def stop_monitoring(
    position_manager: PositionManager = Depends(get_position_manager),
):
    """Stop background position monitoring."""
    await position_manager.stop_monitoring()

    return {"message": "Position monitoring stopped"}
