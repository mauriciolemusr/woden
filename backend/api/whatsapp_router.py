"""
Woden Trading Assistant - WhatsApp Router API

Proxy endpoints for WhatsApp QR authentication and connection management.
Forwards requests to the messaging gateway's HTTP API.

Also provides session persistence endpoints for storing/retrieving
WhatsApp authentication state across gateway restarts.
"""
import logging
import os
from datetime import datetime
from typing import Any, Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.api.deps import get_db
from backend.db.models import WhatsAppSessionModel

logger = logging.getLogger(__name__)

router = APIRouter(tags=["whatsapp"])

# Gateway API configuration
GATEWAY_API_URL = os.getenv("GATEWAY_API_URL", "http://gateway:18790")
REQUEST_TIMEOUT = 10.0


# Response Models
class QRCodeResponse(BaseModel):
    """Response containing QR code data for WhatsApp authentication."""
    hasQR: bool
    status: str
    message: Optional[str] = None
    qrData: Optional[str] = None
    qrAscii: Optional[str] = None
    generatedAt: Optional[int] = None
    expiresAt: Optional[int] = None
    expiresIn: Optional[int] = None


class WhatsAppStatusResponse(BaseModel):
    """Response containing WhatsApp connection status."""
    enabled: bool
    status: str
    connected: Optional[bool] = None
    hasActiveQR: Optional[bool] = None
    qrExpiresIn: Optional[int] = None
    message: Optional[str] = None


class WhatsAppActionResponse(BaseModel):
    """Response for WhatsApp actions (connect/disconnect)."""
    success: bool
    message: str
    status: str
    error: Optional[str] = None


async def _gateway_request(
    method: str,
    path: str,
    timeout: float = REQUEST_TIMEOUT
) -> dict[str, Any]:
    """
    Make a request to the gateway API.

    Args:
        method: HTTP method (GET, POST)
        path: API path (e.g., /api/whatsapp/qr)
        timeout: Request timeout in seconds

    Returns:
        JSON response from gateway

    Raises:
        HTTPException: On gateway communication errors
    """
    url = f"{GATEWAY_API_URL}{path}"

    try:
        async with httpx.AsyncClient() as client:
            if method == "GET":
                response = await client.get(url, timeout=timeout)
            elif method == "POST":
                response = await client.post(url, timeout=timeout)
            else:
                raise ValueError(f"Unsupported method: {method}")

            # Parse response
            data = response.json()

            # Forward error status codes
            if response.status_code >= 400:
                logger.warning(f"Gateway returned error: {response.status_code}", extra={"data": data})
                raise HTTPException(
                    status_code=response.status_code,
                    detail=data.get("error", "Gateway error")
                )

            return data

    except httpx.ConnectError:
        logger.error("Failed to connect to gateway")
        raise HTTPException(
            status_code=503,
            detail="Messaging gateway unavailable"
        )
    except httpx.TimeoutException:
        logger.error("Gateway request timed out")
        raise HTTPException(
            status_code=504,
            detail="Gateway request timed out"
        )
    except httpx.HTTPError as e:
        logger.error(f"Gateway HTTP error: {e}")
        raise HTTPException(
            status_code=502,
            detail="Gateway communication error"
        )


@router.get("/qr", response_model=QRCodeResponse)
async def get_whatsapp_qr():
    """
    Get current WhatsApp QR code for authentication.

    Returns QR code data if available, or status message if already
    connected or waiting for QR generation.

    The QR code expires after 2 minutes. Poll this endpoint to get
    fresh QR codes when they expire.
    """
    data = await _gateway_request("GET", "/api/whatsapp/qr")
    return QRCodeResponse(**data)


@router.get("/status", response_model=WhatsAppStatusResponse)
async def get_whatsapp_status():
    """
    Get WhatsApp connection status.

    Returns current connection state and whether QR code is available.
    """
    data = await _gateway_request("GET", "/api/whatsapp/status")
    return WhatsAppStatusResponse(**data)


@router.post("/disconnect", response_model=WhatsAppActionResponse)
async def disconnect_whatsapp():
    """
    Disconnect WhatsApp session.

    Logs out from WhatsApp and clears the session. A new QR code
    will need to be scanned to reconnect.
    """
    data = await _gateway_request("POST", "/api/whatsapp/disconnect")
    return WhatsAppActionResponse(**data)


@router.post("/reconnect", response_model=WhatsAppActionResponse)
async def reconnect_whatsapp():
    """
    Reconnect WhatsApp (re-initiate QR flow).

    Attempts to reconnect to WhatsApp. If session is valid, connection
    will be restored. Otherwise, a new QR code will be generated.
    """
    data = await _gateway_request("POST", "/api/whatsapp/reconnect")
    return WhatsAppActionResponse(**data)


# =============================================================================
# Session Persistence Endpoints
# =============================================================================

class SessionCreateRequest(BaseModel):
    """Request to create or update a WhatsApp session."""
    phone_number: str
    session_data: str  # Encrypted/serialized session data


class SessionResponse(BaseModel):
    """Response containing WhatsApp session data."""
    phone_number: str
    session_data: str
    connected_at: datetime
    last_active: Optional[datetime] = None


class SessionSaveResponse(BaseModel):
    """Response after saving a session."""
    success: bool
    message: str
    phone_number: str


@router.get("/session/{phone_number}", response_model=SessionResponse)
async def get_session(
    phone_number: str,
    db: AsyncSession = Depends(get_db)
):
    """
    Get a stored WhatsApp session by phone number.

    Used by the gateway to restore authentication state on startup.

    Args:
        phone_number: The normalized phone number (without + prefix)

    Returns:
        SessionResponse with encrypted session data

    Raises:
        HTTPException 404: If no session exists for this phone number
    """
    # Normalize phone number (remove non-digit characters)
    normalized = "".join(c for c in phone_number if c.isdigit())

    result = await db.execute(
        select(WhatsAppSessionModel).where(
            WhatsAppSessionModel.phone_number == normalized
        )
    )
    session = result.scalar_one_or_none()

    if not session:
        raise HTTPException(
            status_code=404,
            detail=f"No session found for phone number: {normalized}"
        )

    logger.info(f"Retrieved WhatsApp session for {normalized}")

    return SessionResponse(
        phone_number=session.phone_number,
        session_data=session.session_data,
        connected_at=session.connected_at,
        last_active=session.last_active
    )


@router.post("/session", response_model=SessionSaveResponse)
async def save_session(
    request: SessionCreateRequest,
    db: AsyncSession = Depends(get_db)
):
    """
    Save or update a WhatsApp session.

    Used by the gateway to persist authentication state after
    successful connection or credential updates.

    Args:
        request: SessionCreateRequest with phone_number and session_data

    Returns:
        SessionSaveResponse indicating success
    """
    # Normalize phone number
    normalized = "".join(c for c in request.phone_number if c.isdigit())

    # Check if session already exists
    result = await db.execute(
        select(WhatsAppSessionModel).where(
            WhatsAppSessionModel.phone_number == normalized
        )
    )
    existing = result.scalar_one_or_none()

    if existing:
        # Update existing session
        existing.session_data = request.session_data
        existing.last_active = datetime.utcnow()
        logger.info(f"Updated WhatsApp session for {normalized}")
    else:
        # Create new session
        new_session = WhatsAppSessionModel(
            phone_number=normalized,
            session_data=request.session_data,
            connected_at=datetime.utcnow(),
            last_active=datetime.utcnow()
        )
        db.add(new_session)
        logger.info(f"Created new WhatsApp session for {normalized}")

    await db.commit()

    return SessionSaveResponse(
        success=True,
        message="Session saved successfully",
        phone_number=normalized
    )


@router.delete("/session/{phone_number}")
async def delete_session(
    phone_number: str,
    db: AsyncSession = Depends(get_db)
):
    """
    Delete a stored WhatsApp session.

    Used when the user explicitly logs out or the session is invalidated.

    Args:
        phone_number: The normalized phone number (without + prefix)

    Returns:
        Success message

    Raises:
        HTTPException 404: If no session exists for this phone number
    """
    # Normalize phone number
    normalized = "".join(c for c in phone_number if c.isdigit())

    result = await db.execute(
        select(WhatsAppSessionModel).where(
            WhatsAppSessionModel.phone_number == normalized
        )
    )
    session = result.scalar_one_or_none()

    if not session:
        raise HTTPException(
            status_code=404,
            detail=f"No session found for phone number: {normalized}"
        )

    await db.delete(session)
    await db.commit()

    logger.info(f"Deleted WhatsApp session for {normalized}")

    return {"success": True, "message": f"Session deleted for {normalized}"}
