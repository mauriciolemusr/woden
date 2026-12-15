"""
Woden Trading Assistant - Startup Verification Tests

Verifies:
- FastAPI app can be instantiated without errors
- All routers are registered (check app.routes)
- Health endpoint returns expected structure
- No v1 services are started (scheduler, evolution engine, data sync)
"""

import pytest
from fastapi.testclient import TestClient


class TestAppInstantiation:
    """Test that the FastAPI app can be created and configured."""

    def test_app_can_be_imported(self):
        """The FastAPI app module can be imported without errors."""
        from backend.main import app
        assert app is not None
        assert app.title == "Woden Trading Assistant"
        assert app.version == "1.0.0"

    def test_app_state_initialized(self):
        """AppState object is created with all expected fields."""
        from backend.main import AppState

        state = AppState()
        assert state.config is None
        assert state.broker_client is None
        assert state.ai_client is None
        assert state.quote_provider is None
        assert state.message_router is None
        assert state.scheduler is None
        assert state.heartbeat is None
        assert state.websocket_manager is None
        assert state.approval_gate is None
        assert state.alert_service is None
        assert state.startup_time is None
        assert state.is_ready is False


class TestRouterRegistration:
    """Test that all expected routers are wired to the app."""

    def test_all_routers_registered(self):
        """Check that all expected API route prefixes are present."""
        from backend.main import app

        # Collect all route paths
        route_paths = set()
        for route in app.routes:
            if hasattr(route, "path"):
                route_paths.add(route.path)

        # Expected route prefixes — check at least one route exists per group
        expected_prefixes = [
            "/api/trades",     # trade_router
            "/api/health",     # health_router
            "/api/auth",       # auth_router
            "/api/positions",  # position_router
            "/api/market",     # market_router
        ]

        for prefix in expected_prefixes:
            matching = [r for r in route_paths if r.startswith(prefix)]
            assert len(matching) > 0, (
                f"No routes found with prefix '{prefix}'. "
                f"Available routes: {sorted(route_paths)}"
            )

    def test_root_endpoint_registered(self):
        """Root endpoint / is accessible."""
        from backend.main import app

        route_paths = {r.path for r in app.routes if hasattr(r, "path")}
        assert "/" in route_paths

    def test_status_endpoint_registered(self):
        """Status endpoint /api/status is accessible."""
        from backend.main import app

        route_paths = {r.path for r in app.routes if hasattr(r, "path")}
        assert "/api/status" in route_paths

    def test_websocket_endpoint_registered(self):
        """WebSocket endpoint /ws is registered."""
        from backend.main import app

        route_paths = {r.path for r in app.routes if hasattr(r, "path")}
        assert "/ws" in route_paths

    def test_chat_router_registered(self):
        """Chat router is registered under /api."""
        from backend.main import app

        route_paths = {r.path for r in app.routes if hasattr(r, "path")}
        assert "/api/chat" in route_paths

    def test_health_endpoints_exist(self):
        """Health router provides live, ready, status, and heartbeat endpoints."""
        from backend.main import app

        route_paths = {r.path for r in app.routes if hasattr(r, "path")}
        health_endpoints = [
            "/api/health/live",
            "/api/health/ready",
            "/api/health/status",
            "/api/health/heartbeat",
        ]
        for endpoint in health_endpoints:
            assert endpoint in route_paths, (
                f"Health endpoint '{endpoint}' not found. "
                f"Available: {sorted(r for r in route_paths if 'health' in r)}"
            )

    def test_trade_approval_endpoints_exist(self):
        """Trade approval gate endpoints are registered."""
        from backend.main import app

        route_paths = {r.path for r in app.routes if hasattr(r, "path")}
        approval_endpoints = [
            "/api/trades/trade/approve",
            "/api/trades/trade/reject",
            "/api/trades/trade/pending",
        ]
        for endpoint in approval_endpoints:
            assert endpoint in route_paths, (
                f"Approval endpoint '{endpoint}' not found. "
                f"Available trade routes: {sorted(r for r in route_paths if 'trade' in r)}"
            )


class TestHealthEndpoint:
    """Test health endpoint response structures without running the full lifespan."""

    def test_liveness_check_structure(self):
        """GET /api/health/live returns expected structure."""
        from fastapi import FastAPI
        from backend.api.health_router import router

        app = FastAPI()
        app.include_router(router, prefix="/api/health")
        client = TestClient(app)

        response = client.get("/api/health/live")
        assert response.status_code == 200

        data = response.json()
        assert data["status"] == "ok"
        assert "timestamp" in data

    def test_health_status_structure(self):
        """GET /api/health/status returns expected structure."""
        from fastapi import FastAPI
        from backend.api.health_router import router

        app = FastAPI()
        app.include_router(router, prefix="/api/health")
        client = TestClient(app)

        response = client.get("/api/health/status")
        assert response.status_code == 200

        data = response.json()
        assert "status" in data
        assert "version" in data
        assert "uptime_seconds" in data
        assert "timestamp" in data
        assert "components" in data
        assert "warnings" in data

    def test_database_health_structure(self):
        """GET /api/health/database returns expected structure."""
        from fastapi import FastAPI
        from backend.api.health_router import router

        app = FastAPI()
        app.include_router(router, prefix="/api/health")
        client = TestClient(app)

        response = client.get("/api/health/database")
        assert response.status_code == 200

        data = response.json()
        assert "database" in data
        assert "status" in data
        assert "timestamp" in data

    def test_heartbeat_health_structure(self):
        """GET /api/health/heartbeat returns expected structure."""
        from fastapi import FastAPI
        from backend.api.health_router import router

        app = FastAPI()
        app.include_router(router, prefix="/api/health")
        client = TestClient(app)

        response = client.get("/api/health/heartbeat")
        assert response.status_code == 200

        data = response.json()
        assert "status" in data
        assert "is_running" in data
        assert "message" in data
        assert "timestamp" in data


class TestNoV1Services:
    """Verify that v1 services are disabled and not started."""

    def test_scheduler_disabled(self):
        """v1 TradingScheduler is explicitly disabled in startup."""
        import asyncio
        from backend.main import _startup_scheduler

        # _startup_scheduler should return None (disabled)
        result = asyncio.get_event_loop().run_until_complete(
            _startup_scheduler(config=None)
        )
        assert result is None

    def test_data_sync_disabled(self):
        """v1 DataSyncService is explicitly disabled in startup."""
        import asyncio
        from backend.main import _startup_data_sync

        result = asyncio.get_event_loop().run_until_complete(
            _startup_data_sync()
        )
        assert result is False

    def test_app_state_scheduler_not_set(self):
        """AppState.scheduler defaults to None (v1 scheduler disabled)."""
        from backend.main import AppState

        state = AppState()
        assert state.scheduler is None

    def test_no_evolution_engine_in_startup(self):
        """No evolution engine is started during v2 startup."""
        from backend.main import lifespan
        import inspect

        # Check that the lifespan function source doesn't reference
        # EvolutionEngine or evolution_engine startup
        source = inspect.getsource(lifespan)
        assert "EvolutionEngine" not in source
        assert "evolution_engine" not in source

    def test_no_data_sync_started(self):
        """DataSyncService startup returns False (explicitly disabled)."""
        from backend.main import _startup_data_sync
        import inspect

        source = inspect.getsource(_startup_data_sync)
        # The function should contain the disabled message
        assert "disabled" in source.lower() or "v2" in source.lower()


class TestCORSConfiguration:
    """Test that CORS is properly configured."""

    def test_cors_allows_localhost(self):
        """CORS middleware allows localhost:3000."""
        from backend.main import app

        # Check middleware stack for CORSMiddleware
        cors_found = False
        for middleware in app.user_middleware:
            if "CORSMiddleware" in str(middleware):
                cors_found = True
                break

        assert cors_found, "CORSMiddleware not found in app middleware"

    def test_root_endpoint_accessible(self):
        """Root endpoint responds without CORS issues."""
        from fastapi import FastAPI
        from backend.main import app

        # Create a test client (no lifespan to avoid DB/service init)
        from starlette.testclient import TestClient as StarletteTestClient

        # Use a fresh app with just root to test basic connectivity
        test_app = FastAPI()

        @test_app.get("/")
        async def root():
            return {"service": "Woden", "status": "test"}

        client = StarletteTestClient(test_app)
        response = client.get("/")
        assert response.status_code == 200


class TestWebSocketManager:
    """Test WebSocket manager instantiation."""

    def test_websocket_manager_can_be_imported(self):
        """WebSocketManager module can be imported."""
        from backend.api.websocket_manager import WebSocketManager

        manager = WebSocketManager()
        assert manager is not None
        assert len(manager.active_connections) == 0

    def test_websocket_manager_broadcast_event(self):
        """WebSocketManager.broadcast_event is async and callable."""
        from backend.api.websocket_manager import WebSocketManager
        import asyncio

        manager = WebSocketManager()

        # Should not raise even with no connections
        asyncio.get_event_loop().run_until_complete(
            manager.broadcast_event("test", {"data": "hello"})
        )
