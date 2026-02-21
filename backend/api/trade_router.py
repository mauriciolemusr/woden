"""
Woden Trading Assistant - Trade Router API

REST API endpoints for trade proposals and confirmations.
"""
from datetime import datetime
from decimal import Decimal
from typing import Any, Optional
from uuid import UUID
import logging

from fastapi import APIRouter, HTTPException, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models import (
    OrderSide, OrderType, OrderStatus, TriggerType, StopType,
    TradeProposal, Order, ConfirmationStatus
)
from backend.trading.proposal import ProposalManager, ProposalBuilder, ProposalError, ProposalExpiredError
from backend.trading.confirmation import ConfirmationFlow, ConfirmationAction
from backend.trading.execution import ExecutionEngine, ExecutionResult
from backend.utils.deduplication import ProposalDeduplicator


logger = logging.getLogger(__name__)

router = APIRouter(tags=["trades"])


# Database dependencies
async def get_db_session():
    """Get database session dependency."""
    try:
        from backend.db.connection import get_db_dependency
        async for session in get_db_dependency():
            yield session
    except ImportError:
        yield None


def get_trade_repository(session: AsyncSession = Depends(get_db_session)):
    """Get trade repository with database session."""
    if session is None:
        return None
    try:
        from backend.db.repositories.trade_repo import TradeRepository
        return TradeRepository(session)
    except ImportError:
        return None


# Request/Response Models
class CreateProposalRequest(BaseModel):
    """Request to create a trade proposal."""
    symbol: str = Field(..., description="Trading symbol")
    side: OrderSide = Field(..., description="Buy or sell")
    quantity: int = Field(..., gt=0, description="Number of shares")
    order_type: OrderType = Field(default=OrderType.MARKET)
    limit_price: Optional[Decimal] = Field(None, description="Limit price")
    stop_price: Optional[Decimal] = Field(None, description="Stop trigger price")
    stop_loss_type: Optional[StopType] = Field(None, description="Stop loss type")
    stop_loss_price: Optional[Decimal] = Field(None, description="Stop loss price")
    stop_loss_percentage: Optional[Decimal] = Field(None, description="Stop loss %")
    trigger_type: TriggerType = Field(default=TriggerType.MANUAL)
    confidence: Optional[float] = Field(None, ge=0, le=1, description="AI confidence")
    thesis: Optional[str] = Field(None, description="Trade thesis")
    strategy: Optional[str] = Field(None, description="Strategy name")


class ProposalResponse(BaseModel):
    """Response containing a trade proposal."""
    id: str
    symbol: str
    side: str
    order_type: str
    quantity: int
    limit_price: Optional[str] = None
    status: str
    created_at: datetime
    expires_at: Optional[datetime] = None
    confidence: Optional[float] = None
    thesis: Optional[str] = None
    strategy: Optional[str] = None
    time_remaining_seconds: Optional[float] = None

    @classmethod
    def from_proposal(cls, proposal: TradeProposal) -> "ProposalResponse":
        time_remaining = proposal.time_remaining
        return cls(
            id=proposal.id,
            symbol=proposal.symbol,
            side=proposal.side.value,
            order_type=proposal.order_type.value,
            quantity=proposal.quantity,
            limit_price=str(proposal.limit_price) if proposal.limit_price else None,
            status=proposal.status.value,
            created_at=proposal.created_at,
            expires_at=proposal.expires_at,
            confidence=float(proposal.rationale.confidence) if proposal.rationale else None,
            thesis=proposal.rationale.thesis if proposal.rationale else None,
            strategy=proposal.rationale.strategy_name if proposal.rationale else None,
            time_remaining_seconds=time_remaining.total_seconds() if time_remaining else None,
        )


class ConfirmProposalRequest(BaseModel):
    """Request to confirm a proposal."""
    response: str = Field(..., description="User response text")
    channel: Optional[str] = Field(None, description="Response channel")


class ConfirmationResponse(BaseModel):
    """Response from confirmation attempt."""
    proposal_id: str
    action: str
    success: bool
    reason: Optional[str] = None
    response_time_seconds: Optional[float] = None


class ExecutionResponse(BaseModel):
    """Response from order execution."""
    success: bool
    order_id: Optional[str] = None
    broker_order_id: Optional[str] = None
    status: Optional[str] = None
    error_message: Optional[str] = None


class ProposalListResponse(BaseModel):
    """Response containing list of proposals."""
    proposals: list[ProposalResponse]
    total: int
    pending_count: int


# Dependency injection
def get_proposal_manager() -> ProposalManager:
    """Get the proposal manager instance."""
    # In production, this would be injected via app.state
    # For now, we create a simple instance
    return ProposalManager()


def get_confirmation_flow() -> ConfirmationFlow:
    """Get the confirmation flow instance."""
    return ConfirmationFlow()


def get_deduplicator() -> ProposalDeduplicator:
    """Get the deduplicator instance."""
    return ProposalDeduplicator()


# Endpoints
@router.post("/proposals", response_model=ProposalResponse, status_code=201)
async def create_proposal(
    request: CreateProposalRequest,
    proposal_manager: ProposalManager = Depends(get_proposal_manager),
    deduplicator: ProposalDeduplicator = Depends(get_deduplicator),
):
    """
    Create a new trade proposal.

    The proposal will be in PROPOSED state and needs to be sent for confirmation.
    """
    # Check for duplicates
    dedup_result = deduplicator.check(
        symbol=request.symbol,
        side=request.side.value,
        order_type=request.order_type.value,
        quantity=request.quantity,
        limit_price=float(request.limit_price) if request.limit_price else None,
    )

    if dedup_result.is_duplicate:
        raise HTTPException(
            status_code=409,
            detail={
                "error": "duplicate_proposal",
                "message": dedup_result.reason,
                "existing_proposal_id": dedup_result.existing_proposal_id,
            }
        )

    try:
        # Build stop loss if configured
        stop_loss = None
        if request.stop_loss_type:
            from backend.models import StopLoss
            stop_loss = StopLoss(
                stop_type=request.stop_loss_type,
                price=request.stop_loss_price,
                percentage=request.stop_loss_percentage,
            )

        # Build rationale if provided
        rationale = None
        if request.thesis or request.confidence or request.strategy:
            from backend.models import TradeRationale
            rationale = TradeRationale(
                thesis=request.thesis or "",
                catalysts=[],
                risks=[],
                confidence=Decimal(str(request.confidence or 0.5)),
                strategy_name=request.strategy or "manual",
            )

        # Create proposal
        proposal = await proposal_manager.create_proposal(
            symbol=request.symbol,
            side=request.side,
            quantity=request.quantity,
            order_type=request.order_type,
            limit_price=request.limit_price,
            stop_loss=stop_loss,
            rationale=rationale,
            trigger_type=request.trigger_type,
        )

        # Register with deduplicator
        deduplicator.register(
            proposal_id=proposal.id,
            symbol=request.symbol,
            side=request.side.value,
            order_type=request.order_type.value,
            quantity=request.quantity,
            limit_price=float(request.limit_price) if request.limit_price else None,
        )

        logger.info(f"Created proposal {proposal.id}: {request.side.value} {request.quantity} {request.symbol}")

        return ProposalResponse.from_proposal(proposal)

    except ProposalError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/proposals", response_model=ProposalListResponse)
async def list_proposals(
    status: Optional[OrderStatus] = Query(None, description="Filter by status"),
    symbol: Optional[str] = Query(None, description="Filter by symbol"),
    limit: int = Query(50, ge=1, le=100),
    use_db: bool = Query(False, description="Use database repository"),
    proposal_manager: ProposalManager = Depends(get_proposal_manager),
    trade_repo: Any = Depends(get_trade_repository),
):
    """
    List trade proposals.

    Can filter by status and symbol. Optionally uses TradeRepository for persistence.
    """
    # Try to use TradeRepository if available and requested
    if use_db and trade_repo is not None:
        try:
            # Query from database
            if status:
                db_proposals = await trade_repo.get_by_status(status.value)
            else:
                db_proposals = await trade_repo.get_recent(limit=limit)

            # Apply symbol filter if needed
            if symbol:
                db_proposals = [p for p in db_proposals if p.symbol.upper() == symbol.upper()]

            # Convert database models to API response
            # Note: This requires mapping from DB model to API response
            proposals_response = []
            for p in db_proposals[:limit]:
                proposals_response.append(ProposalResponse(
                    id=str(p.id),
                    symbol=p.symbol,
                    side=p.side,
                    order_type=p.order_type,
                    quantity=p.quantity,
                    limit_price=str(p.limit_price) if p.limit_price else None,
                    status=p.status,
                    created_at=p.created_at,
                    expires_at=p.expires_at,
                    confidence=float(p.confidence) if p.confidence else None,
                    thesis=p.thesis,
                    strategy=p.strategy_name,
                    time_remaining_seconds=None,
                ))

            pending_count = len([p for p in proposals_response if p.status == "proposed"])

            return ProposalListResponse(
                proposals=proposals_response,
                total=len(proposals_response),
                pending_count=pending_count,
            )
        except Exception as e:
            logger.warning(f"Database query failed, falling back to in-memory: {e}")

    # Fallback to in-memory proposal manager
    if status in (OrderStatus.PENDING_CONFIRMATION,):
        proposals = proposal_manager.get_pending_proposals()
    else:
        proposals = proposal_manager.get_active_proposals()

    # Apply filters
    if status:
        proposals = [p for p in proposals if p.status == status]
    if symbol:
        proposals = [p for p in proposals if p.symbol.upper() == symbol.upper()]

    # Sort by created_at descending
    proposals.sort(key=lambda p: p.created_at, reverse=True)

    # Apply limit
    proposals = proposals[:limit]

    pending_count = len([p for p in proposals if p.status == OrderStatus.PENDING_CONFIRMATION])

    return ProposalListResponse(
        proposals=[ProposalResponse.from_proposal(p) for p in proposals],
        total=len(proposals),
        pending_count=pending_count,
    )


@router.get("/proposals/{proposal_id}", response_model=ProposalResponse)
async def get_proposal(
    proposal_id: str,
    proposal_manager: ProposalManager = Depends(get_proposal_manager),
):
    """Get a specific proposal by ID."""
    proposal = proposal_manager.get_proposal(proposal_id)
    if not proposal:
        raise HTTPException(status_code=404, detail="Proposal not found")

    return ProposalResponse.from_proposal(proposal)


@router.post("/proposals/{proposal_id}/send-confirmation")
async def send_for_confirmation(
    proposal_id: str,
    proposal_manager: ProposalManager = Depends(get_proposal_manager),
    confirmation_flow: ConfirmationFlow = Depends(get_confirmation_flow),
):
    """
    Send a proposal for user confirmation.

    Transitions the proposal from PROPOSED to PENDING_CONFIRMATION.
    """
    try:
        proposal = proposal_manager.request_confirmation(proposal_id)

        # Create confirmation request
        confirmation_flow.create_request(
            proposal_id=proposal.id,
            symbol=proposal.symbol,
            side=proposal.side.value,
            quantity=proposal.quantity,
            price=float(proposal.limit_price) if proposal.limit_price else None,
            confidence=float(proposal.rationale.confidence) if proposal.rationale else 0.0,
        )

        # Start timeout monitoring
        await confirmation_flow.start_timeout(proposal_id)

        return {
            "proposal_id": proposal_id,
            "status": proposal.status.value,
            "expires_at": proposal.expires_at.isoformat() if proposal.expires_at else None,
            "message": "Proposal sent for confirmation",
        }

    except ProposalError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/proposals/{proposal_id}/confirm", response_model=ConfirmationResponse)
async def confirm_proposal(
    proposal_id: str,
    request: ConfirmProposalRequest,
    proposal_manager: ProposalManager = Depends(get_proposal_manager),
    confirmation_flow: ConfirmationFlow = Depends(get_confirmation_flow),
):
    """
    Process a confirmation response for a proposal.

    Accepts various response formats like "yes", "y", "confirm", "do it", etc.
    """
    result = await confirmation_flow.process_response(
        proposal_id=proposal_id,
        response=request.response,
        channel=request.channel,
    )

    if result.success:
        if result.action == ConfirmationAction.CONFIRM:
            try:
                proposal_manager.confirm(proposal_id)
            except ProposalError as e:
                logger.error(f"Failed to confirm proposal: {e}")
        elif result.action == ConfirmationAction.REJECT:
            try:
                proposal_manager.reject(proposal_id, result.reason or "User rejected")
            except ProposalError as e:
                logger.error(f"Failed to reject proposal: {e}")

    return ConfirmationResponse(
        proposal_id=proposal_id,
        action=result.action.value,
        success=result.success,
        reason=result.reason,
        response_time_seconds=result.response_time_seconds,
    )


@router.post("/proposals/{proposal_id}/reject")
async def reject_proposal(
    proposal_id: str,
    reason: Optional[str] = Query(None, description="Rejection reason"),
    proposal_manager: ProposalManager = Depends(get_proposal_manager),
):
    """Explicitly reject a proposal."""
    try:
        proposal = proposal_manager.reject(proposal_id, reason or "User rejected")
        return {
            "proposal_id": proposal_id,
            "status": proposal.status.value,
            "message": "Proposal rejected",
        }
    except ProposalError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/proposals/{proposal_id}/execute", response_model=ExecutionResponse)
async def execute_proposal(
    proposal_id: str,
    proposal_manager: ProposalManager = Depends(get_proposal_manager),
):
    """
    Execute a confirmed proposal.

    The proposal must be in CONFIRMED status. This will submit the order
    to the broker and transition to SUBMITTED/OPEN status.
    """
    proposal = proposal_manager.get_proposal(proposal_id)
    if not proposal:
        raise HTTPException(status_code=404, detail="Proposal not found")

    if proposal.status != OrderStatus.CONFIRMED:
        raise HTTPException(
            status_code=400,
            detail=f"Proposal must be CONFIRMED to execute, current status: {proposal.status.value}"
        )

    # In production, get execution engine from app.state
    # For now, use paper broker
    from backend.trading.execution import PaperBroker, ExecutionEngine
    broker = PaperBroker()
    engine = ExecutionEngine(broker=broker, account_id="paper_account")

    result = await engine.execute(proposal)

    if result.success:
        proposal_manager.mark_submitted(proposal_id, result.broker_order_id)

    return ExecutionResponse(
        success=result.success,
        order_id=result.order.id if result.order else None,
        broker_order_id=result.broker_order_id,
        status=result.order.status.value if result.order else None,
        error_message=result.error_message,
    )


@router.delete("/proposals/{proposal_id}")
async def cancel_proposal(
    proposal_id: str,
    proposal_manager: ProposalManager = Depends(get_proposal_manager),
    deduplicator: ProposalDeduplicator = Depends(get_deduplicator),
):
    """
    Cancel a proposal.

    Can only cancel proposals that haven't been executed.
    """
    proposal = proposal_manager.get_proposal(proposal_id)
    if not proposal:
        raise HTTPException(status_code=404, detail="Proposal not found")

    if proposal.status in (OrderStatus.SUBMITTED, OrderStatus.OPEN, OrderStatus.FILLED):
        raise HTTPException(
            status_code=400,
            detail=f"Cannot cancel proposal in {proposal.status.value} status"
        )

    # Remove from deduplicator
    deduplicator.remove(proposal_id)

    # Remove from manager
    proposal_manager.remove(proposal_id)

    return {"message": "Proposal cancelled", "proposal_id": proposal_id}


@router.post("/proposals/check-expired")
async def check_expired_proposals(
    proposal_manager: ProposalManager = Depends(get_proposal_manager),
):
    """
    Check and expire any timed-out proposals.

    Returns list of expired proposal IDs.
    """
    expired = proposal_manager.check_expired()

    return {
        "expired_count": len(expired),
        "expired_proposals": [p.id for p in expired],
    }


# =========================================================================
# Trade Approval Gate Endpoints (D4 task 4.3)
# =========================================================================

class TradeApproveRequest(BaseModel):
    """Request to approve a pending trade."""
    source: str = Field(default="ui", description="Approval source: 'ui' or 'telegram'")


class TradeRejectRequest(BaseModel):
    """Request to reject a pending trade."""
    reason: str = Field(default="User rejected", description="Rejection reason")
    source: str = Field(default="ui", description="Rejection source: 'ui' or 'telegram'")


def _get_approval_gate():
    """Get the global ApprovalGate instance from app state."""
    try:
        from backend.main import app_state
        gate = getattr(app_state, "approval_gate", None)
        if gate is not None:
            return gate
    except (ImportError, AttributeError):
        pass
    # Fallback: create a module-level singleton
    from backend.trading.approval_gate import ApprovalGate
    if not hasattr(_get_approval_gate, "_instance"):
        _get_approval_gate._instance = ApprovalGate()
    return _get_approval_gate._instance


@router.post("/trade/approve")
async def approve_trade(
    proposal_id: str = Query(..., description="Proposal ID to approve"),
    request: TradeApproveRequest = TradeApproveRequest(),
):
    """
    Approve a pending trade proposal.

    The approval gate will unblock the agent loop, which then executes
    the order via the broker.
    """
    gate = _get_approval_gate()
    success = await gate.approve(proposal_id, source=request.source)

    if not success:
        raise HTTPException(
            status_code=404,
            detail=f"Proposal {proposal_id} not found or not pending",
        )

    return {
        "proposal_id": proposal_id,
        "status": "approved",
        "source": request.source,
    }


@router.post("/trade/reject")
async def reject_trade(
    proposal_id: str = Query(..., description="Proposal ID to reject"),
    request: TradeRejectRequest = TradeRejectRequest(),
):
    """
    Reject a pending trade proposal.

    The agent loop is unblocked and receives the rejection reason.
    """
    gate = _get_approval_gate()
    success = await gate.reject(
        proposal_id, reason=request.reason, source=request.source,
    )

    if not success:
        raise HTTPException(
            status_code=404,
            detail=f"Proposal {proposal_id} not found or not pending",
        )

    return {
        "proposal_id": proposal_id,
        "status": "rejected",
        "reason": request.reason,
        "source": request.source,
    }


@router.get("/trade/pending")
async def list_pending_trades():
    """List all trade proposals pending user approval."""
    gate = _get_approval_gate()
    return {"pending": gate.get_pending_proposals()}
