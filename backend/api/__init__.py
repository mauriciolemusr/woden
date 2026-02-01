"""
Woden Trading Assistant - API Package

This package provides FastAPI routers for the REST API:
- health_router: Health check endpoints
"""

from backend.api.health_router import router as health_router

__all__ = [
    "health_router",
]
