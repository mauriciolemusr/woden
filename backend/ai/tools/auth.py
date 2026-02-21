"""
Woden Trading Assistant - Authentication Tool

Claude tool_use schema and executor for E*Trade re-authentication.
Allows Woden to start the OAuth flow and complete it with a verifier code,
enabling remote re-auth via Telegram.
"""

import logging
from typing import Any

import httpx

logger = logging.getLogger(__name__)

BACKEND_URL = "http://localhost:8765"

# ---------------------------------------------------------------------------
# Tool schema
# ---------------------------------------------------------------------------

REAUTHENTICATE_SCHEMA: dict[str, Any] = {
    "name": "reauthenticate_etrade",
    "description": (
        "Re-authenticate with E*Trade when the broker connection is expired or disconnected. "
        "Call with NO arguments to start the OAuth flow — returns an authorization URL to send to the user. "
        "Call WITH verifier_code to complete the flow after the user provides the code from E*Trade. "
        "Two-step process: (1) start → send link → (2) user gives code → complete."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "verifier_code": {
                "type": "string",
                "description": (
                    "The OAuth verification code from E*Trade. "
                    "Only provide this when the user has logged in and sent back the code."
                ),
            },
        },
        "required": [],
    },
}

AUTH_TOOL_SCHEMAS: list[dict[str, Any]] = [REAUTHENTICATE_SCHEMA]

# ---------------------------------------------------------------------------
# Tool executor
# ---------------------------------------------------------------------------


async def execute_reauthenticate_etrade(input: dict) -> dict:
    """Start or complete the E*Trade OAuth re-authentication flow."""
    verifier_code = input.get("verifier_code", "").strip()

    if verifier_code:
        return await _complete_auth(verifier_code)
    else:
        return await _start_auth()


async def _start_auth() -> dict:
    """Start the OAuth flow: check status, get authorize URL."""
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            # Check if already authenticated
            status_resp = await client.get(f"{BACKEND_URL}/api/auth/status")
            status_data = status_resp.json()
            if status_data.get("authenticated"):
                return {
                    "status": "already_authenticated",
                    "message": "E*Trade is already authenticated.",
                    "expires_at": (status_data.get("token_info") or {}).get("expires_at"),
                }

            # Start OAuth flow (oob — user will provide code manually)
            start_resp = await client.post(
                f"{BACKEND_URL}/api/auth/start",
                params={"callback_url": "oob"},
            )
            start_resp.raise_for_status()
            start_data = start_resp.json()

            return {
                "status": "awaiting_verifier",
                "authorize_url": start_data["authorize_url"],
                "message": (
                    "Send this authorization link to the user. "
                    "After they log in, they will see a verification code on screen. "
                    "Ask them to send the code back, then call this tool again "
                    "with verifier_code set to complete authentication."
                ),
            }

    except httpx.ConnectError:
        return {"status": "error", "message": "Cannot reach Woden backend at localhost:8765."}
    except httpx.HTTPStatusError as e:
        return {"status": "error", "message": f"Failed to start OAuth: {e.response.text}"}
    except Exception as e:
        logger.error(f"reauthenticate_etrade start failed: {e}")
        return {"status": "error", "message": f"Failed to start OAuth: {e}"}


async def _complete_auth(verifier_code: str) -> dict:
    """Complete the OAuth flow with a verification code."""
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                f"{BACKEND_URL}/api/auth/complete",
                json={"verifier": verifier_code},
            )
            resp.raise_for_status()
            data = resp.json()

            return {
                "status": "authenticated",
                "message": data.get("message", "E*Trade re-authenticated successfully."),
                "token_info": data.get("token_info"),
            }

    except httpx.ConnectError:
        return {"status": "error", "message": "Cannot reach Woden backend at localhost:8765."}
    except httpx.HTTPStatusError as e:
        error_detail = e.response.text
        try:
            error_detail = e.response.json().get("detail", error_detail)
        except Exception:
            pass
        return {
            "status": "error",
            "message": f"Verification failed: {error_detail}. Ask the user to try again or start a new flow.",
        }
    except Exception as e:
        logger.error(f"reauthenticate_etrade complete failed: {e}")
        return {"status": "error", "message": f"Failed to complete auth: {e}"}


AUTH_TOOL_EXECUTORS: dict[str, Any] = {
    "reauthenticate_etrade": execute_reauthenticate_etrade,
}
