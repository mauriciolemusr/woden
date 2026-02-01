"""
Woden Trading Assistant - Position Router API

REST API endpoints for position management.
"""
from datetime import datetime
from decimal import Decimal
from typing import Any, Optional
from uuid import UUID
import logging

from fastapi import APIRouter, HTTPException, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models import OrderSide, StopType, PositionStatus
from backend.trading.position_manager import PositionManager, PositionError, PositionNotFoundError


logger = logging.getLogger(__name__)

router = APIRouter(prefix="/positions", tags=["positions"])


# Database dependencies
async def get_db_session():
    """Get database session dependency."""
    try:
        from backend.db.connection import get_db_dependency
        async for session in get_db_dependency():
            yield session
    except ImportError:
        yield None


def get_position_repository(session: AsyncSession = Depends(get_db_session)):
    """Get position repository with database session."""
    if session is None:
        return None
    try:
        from backend.db.repositories.position_repo import PositionRepository
        return PositionRepository(session)
    except ImportError:
        return None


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
    realized_pnl: str
    total_pnl: str
    market_value: Optional[str] = None
    status: str
    strategy: Optional[str] = None
    has_stop_monitor: bool
    stop_price: Optional[str] = None
    opened_at: datetime
    last_updated: datetime

    @classmethod
    def from_position(cls, position) -> "PositionResponse":
        return cls(
            id=position.id,
            symbol=position.symbol,
            side=position.side.value,
            quantity=position.quantity,
            entry_quantity=position.entry_quantity,
            entry_price=str(position.entry_price),
            current_price=str(position.current_price) if position.current_price else None,
            average_cost=str(position.average_cost),
            unrealized_pnl=str(position.unrealized_pnl),
            unrealized_pnl_percent=str(position.unrealized_pnl_percent),
            realized_pnl=str(position.realized_pnl),
            total_pnl=str(position.total_pnl),
            market_value=str(position.market_value) if position.market_value else None,
            status=position.status.value,
            strategy=position.strategy_name,
            has_stop_monitor=position.stop_monitor is not None,
            stop_price=str(position.stop_monitor.stop_price) if position.stop_monitor and position.stop_monitor.stop_price else None,
            opened_at=position.opened_at,
            last_updated=position.last_updated,
        )


class PositionListResponse(BaseModel):
    """Response containing list of positions."""
    positions: list[PositionResponse]
    total: int
    open_count: int


class PortfolioSummaryResponse(BaseModel):
    """Portfolio summary statistics."""
    position_count: int
    total_market_value: str
    total_unrealized_pnl: str
    total_realized_pnl: str
    total_pnl: str
    positions: list[dict]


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


# Dependency injection
def get_position_manager() -> PositionManager:
    """Get the position manager instance."""
    # In production, this would be injected via app.state
    return PositionManager()


# Endpoints
@router.get("", response_model=PositionListResponse)
async def list_positions(
    status: Optional[PositionStatus] = Query(None, description="Filter by status"),
    symbol: Optional[str] = Query(None, description="Filter by symbol"),
    limit: int = Query(50, ge=1, le=100),
    use_db: bool = Query(False, description="Use database repository"),
    position_manager: PositionManager = Depends(get_position_manager),
    position_repo: Any = Depends(get_position_repository),
):
    """
    List all positions.

    Can filter by status and symbol. Optionally uses PositionRepository for persistence.
    """
    # Try to use PositionRepository if available and requested
    if use_db and position_repo is not None:
        try:
            # Query from database
            if status == PositionStatus.OPEN:
                db_positions = await position_repo.get_open()
            else:
                # Get all positions (we'd need to implement get_all in repo)
                db_positions = await position_repo.get_open()  # Fallback to open for now

            # Apply symbol filter if needed
            if symbol:
                db_positions = [p for p in db_positions if p.symbol.upper() == symbol.upper()]

            # Convert database models to API response
            positions_response = []
            for p in db_positions[:limit]:
                positions_response.append(PositionResponse(
                    id=str(p.id),
                    symbol=p.symbol,
                    side=p.side,
                    quantity=p.quantity,
                    entry_quantity=p.quantity,  # DB model may differ
                    entry_price=str(p.entry_price),
                    current_price=str(p.current_price) if p.current_price else None,
                    average_cost=str(p.entry_price),  # Assume same for now
                    unrealized_pnl=str(p.unrealized_pnl) if p.unrealized_pnl else "0",
                    unrealized_pnl_percent=str(p.unrealized_pnl_percent) if p.unrealized_pnl_percent else "0",
                    realized_pnl=str(p.realized_pnl) if p.realized_pnl else "0",
                    total_pnl=str((p.unrealized_pnl or 0) + (p.realized_pnl or 0)),
                    market_value=str(p.current_price * p.quantity) if p.current_price else None,
                    status=p.status,
                    strategy=p.strategy_name,
                    has_stop_monitor=p.stop_monitor is not None,
                    stop_price=str(p.stop_monitor.stop_price) if p.stop_monitor and p.stop_monitor.stop_price else None,
                    opened_at=p.opened_at,
                    last_updated=p.updated_at or p.opened_at,
                ))

            open_count = len([p for p in positions_response if p.status == "open"])

            return PositionListResponse(
                positions=positions_response,
                total=len(positions_response),
                open_count=open_count,
            )
        except Exception as e:
            logger.warning(f"Database query failed, falling back to in-memory: {e}")

    # Fallback to in-memory position manager
    if status == PositionStatus.OPEN:
        positions = position_manager.get_open_positions()
    else:
        positions = position_manager.get_all_positions()

    # Apply status filter
    if status:
        positions = [p for p in positions if p.status == status]

    # Apply symbol filter
    if symbol:
        positions = [p for p in positions if p.symbol.upper() == symbol.upper()]

    # Sort by last_updated descending
    positions.sort(key=lambda p: p.last_updated, reverse=True)

    # Apply limit
    positions = positions[:limit]

    open_count = len([p for p in positions if p.is_open])

    return PositionListResponse(
        positions=[PositionResponse.from_position(p) for p in positions],
        total=len(positions),
        open_count=open_count,
    )


@router.get("/open", response_model=PositionListResponse)
async def list_open_positions(
    position_manager: PositionManager = Depends(get_position_manager),
):
    """Get all open positions."""
    positions = position_manager.get_open_positions()

    return PositionListResponse(
        positions=[PositionResponse.from_position(p) for p in positions],
        total=len(positions),
        open_count=len(positions),
    )


@router.get("/summary", response_model=PortfolioSummaryResponse)
async def get_portfolio_summary(
    position_manager: PositionManager = Depends(get_position_manager),
):
    """Get portfolio summary with aggregated statistics."""
    summary = position_manager.get_portfolio_summary()

    return PortfolioSummaryResponse(
        position_count=summary["position_count"],
        total_market_value=str(summary["total_market_value"]),
        total_unrealized_pnl=str(summary["total_unrealized_pnl"]),
        total_realized_pnl=str(summary["total_realized_pnl"]),
        total_pnl=str(summary["total_pnl"]),
        positions=summary["positions"],
    )


@router.get("/{position_id}", response_model=PositionResponse)
async def get_position(
    position_id: str,
    position_manager: PositionManager = Depends(get_position_manager),
):
    """Get a specific position by ID."""
    position = position_manager.get_position(position_id)
    if not position:
        raise HTTPException(status_code=404, detail="Position not found")

    return PositionResponse.from_position(position)


@router.get("/symbol/{symbol}", response_model=Optional[PositionResponse])
async def get_position_by_symbol(
    symbol: str,
    position_manager: PositionManager = Depends(get_position_manager),
):
    """Get open position for a symbol."""
    position = position_manager.get_position_by_symbol(symbol)
    if not position:
        return None

    return PositionResponse.from_position(position)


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
