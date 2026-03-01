"""
Woden v2 — Alert Tool

Allows Woden to set price/VIX alerts via the sentinel system.
Alerts are checked every 2 min during market hours.
When triggered: immediate Claude cycle + Telegram notification.
"""

from typing import Any

def _sentinel():
    """Lazy import to avoid circular: tools → sentinel → heartbeat → runner → tools."""
    from backend.heartbeat.sentinel import add_alert, list_alerts, remove_alerts_for_ticker
    return add_alert, list_alerts, remove_alerts_for_ticker


ALERTS_TOOL_SCHEMAS: list[dict] = [
    {
        "name": "set_alert",
        "description": (
            "Set a price or VIX alert. The sentinel checks every 2 min during market hours. "
            "When triggered: immediate Claude cycle + Telegram notification. "
            "One-shot alerts auto-remove after firing. "
            "Conditions: price_above, price_below, vix_above."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["set", "list", "remove"],
                    "description": "Action: set a new alert, list active alerts, or remove alerts for a ticker",
                },
                "ticker": {
                    "type": "string",
                    "description": "Stock ticker or VIX (required for set/remove)",
                },
                "condition": {
                    "type": "string",
                    "enum": ["price_above", "price_below", "vix_above"],
                    "description": "Alert condition (required for set)",
                },
                "threshold": {
                    "type": "number",
                    "description": "Price threshold to trigger the alert (required for set)",
                },
                "reason": {
                    "type": "string",
                    "description": "Why this alert matters (shown on trigger)",
                },
                "one_shot": {
                    "type": "boolean",
                    "description": "Auto-remove after firing (default true)",
                },
            },
            "required": ["action"],
        },
    }
]


async def execute_set_alert(input: dict) -> dict[str, Any]:
    """Execute alert management."""
    action = input.get("action", "list")

    add_alert, list_alerts, remove_alerts_for_ticker = _sentinel()

    if action == "list":
        alerts = list_alerts()
        if not alerts:
            return {"alerts": [], "message": "No active alerts."}
        return {
            "alerts": alerts,
            "count": len(alerts),
        }

    if action == "set":
        ticker = input.get("ticker", "").upper()
        condition = input.get("condition", "")
        threshold = input.get("threshold")

        if not ticker:
            return {"error": "ticker is required"}
        if not condition:
            return {"error": "condition is required (price_above, price_below, vix_above)"}
        if threshold is None:
            return {"error": "threshold is required"}

        alert = add_alert(
            ticker=ticker,
            condition=condition,
            threshold=float(threshold),
            reason=input.get("reason", ""),
            one_shot=input.get("one_shot", True),
            source="manual",
        )
        return {"status": "set", "alert": alert}

    if action == "remove":
        ticker = input.get("ticker", "").upper()
        if not ticker:
            return {"error": "ticker is required for remove"}
        count = remove_alerts_for_ticker(ticker)
        return {"status": "removed", "ticker": ticker, "count": count}

    return {"error": f"Unknown action: {action}"}


ALERTS_TOOL_EXECUTORS: dict = {
    "set_alert": execute_set_alert,
}
