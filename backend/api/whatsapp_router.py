"""
Woden Trading Assistant - WhatsApp Router API

Proxy endpoints for WhatsApp QR authentication and connection management.
Forwards requests to the messaging gateway's HTTP API.
"""
import logging
from typing import Any, Optional

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

logger = logging.getLogger(__name__)

router = APIRouter(tags=["whatsapp"])

# Gateway API configuration
GATEWAY_API_URL = "http://localhost:18790"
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
