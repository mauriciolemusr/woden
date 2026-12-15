"""
Woden Trading Assistant - API Package

This package provides FastAPI routers for the REST API:
- health_router: Health check endpoints
- auth_router: OAuth authentication endpoints
- trade_router: Trade proposal and confirmation endpoints
- position_router: Position management endpoints
"""

from backend.api.health_router import router as health_router
from backend.api.auth_router import router as auth_router
from backend.api.trade_router import router as trade_router
from backend.api.position_router import router as position_router

__all__ = [
    "health_router",
    "auth_router",
    "trade_router",
    "position_router",
]
