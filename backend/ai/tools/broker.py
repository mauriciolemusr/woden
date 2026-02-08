"""
Woden Trading Assistant - Broker Tool Definitions

Claude tool_use schemas and executors for broker operations:
get_quote, get_positions, get_account_balance, place_order.

All executors call through existing broker/ module singletons.
"""

import logging
from typing import Any

from backend.broker.client import ETradeClient
from backend.broker.accounts import AccountOperations
from backend.broker.orders import OrderOperations, OrderRequest
from backend.market.quotes import get_quote_provider
from backend.models.enums import OrderSide, OrderType

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Singleton broker references — set during app startup via configure()
# ---------------------------------------------------------------------------
_etrade_client: ETradeClient | None = None
_account_id_key: str | None = None


def configure(client: ETradeClient, account_id_key: str) -> None:
    """Wire the broker tools to an authenticated ETradeClient and account."""
    global _etrade_client, _account_id_key
    _etrade_client = client
    _account_id_key = account_id_key


def _require_client() -> ETradeClient:
    if _etrade_client is None:
        raise RuntimeError("Broker not configured — call broker.configure() first")
    return _etrade_client


def _require_account() -> str:
    if _account_id_key is None:
        raise RuntimeError("No account configured — call broker.configure() first")
    return _account_id_key


# ---------------------------------------------------------------------------
# Tool schemas (Claude tool_use format)
# ---------------------------------------------------------------------------

GET_QUOTE_SCHEMA: dict[str, Any] = {
    "name": "get_quote",
    "description": "Get a real-time price quote for a stock ticker. Returns last price, volume, change, bid/ask, and key stats.",
    "input_schema": {
        "type": "object",
        "properties": {
            "ticker": {
                "type": "string",
                "description": "Stock ticker symbol (e.g. AAPL, MSFT)",
            },
        },
        "required": ["ticker"],
    },
}

GET_POSITIONS_SCHEMA: dict[str, Any] = {
    "name": "get_positions",
    "description": "Get all open positions in the brokerage account with current prices, P&L, and quantities.",
    "input_schema": {
        "type": "object",
        "properties": {},
        "required": [],
    },
}

GET_ACCOUNT_BALANCE_SCHEMA: dict[str, Any] = {
    "name": "get_account_balance",
    "description": "Get the brokerage account balance including cash, total portfolio value, and buying power.",
    "input_schema": {
        "type": "object",
        "properties": {},
        "required": [],
    },
}

PLACE_ORDER_SCHEMA: dict[str, Any] = {
    "name": "place_order",
    "description": (
        "Place a stock order. This will go through the approval gate — "
        "the user must confirm before execution. Returns a pending_approval status."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "ticker": {
                "type": "string",
                "description": "Stock ticker symbol",
            },
            "action": {
                "type": "string",
                "enum": ["buy", "sell"],
                "description": "Buy or sell",
            },
            "quantity": {
                "type": "integer",
                "description": "Number of shares",
            },
            "order_type": {
                "type": "string",
                "enum": ["market", "limit"],
                "description": "Order type",
            },
            "limit_price": {
                "type": "number",
                "description": "Limit price (required for limit orders, ignored for market)",
            },
        },
        "required": ["ticker", "action", "quantity", "order_type"],
    },
}

BROKER_TOOL_SCHEMAS = [
    GET_QUOTE_SCHEMA,
    GET_POSITIONS_SCHEMA,
    GET_ACCOUNT_BALANCE_SCHEMA,
    PLACE_ORDER_SCHEMA,
]

# ---------------------------------------------------------------------------
# Executor functions — each receives input dict, returns JSON-serialisable result
# ---------------------------------------------------------------------------


async def execute_get_quote(input: dict) -> dict:
    """Fetch a real-time quote via the QuoteProvider (uses broker + cache)."""
    ticker = input["ticker"].upper().strip()
    provider = get_quote_provider()
    quote = await provider.get_quote(ticker)
    if quote is None:
        return {"error": f"No quote found for {ticker}"}
    return {
        "symbol": quote.symbol,
        "last_price": float(quote.last_price),
        "change": float(quote.change) if quote.change else None,
        "change_percent": float(quote.change_percent) if quote.change_percent else None,
        "volume": quote.volume,
        "bid": float(quote.bid) if quote.bid else None,
        "ask": float(quote.ask) if quote.ask else None,
        "high": float(quote.high) if quote.high else None,
        "low": float(quote.low) if quote.low else None,
        "open": float(quote.open) if quote.open else None,
        "previous_close": float(quote.previous_close) if quote.previous_close else None,
        "pe_ratio": float(quote.pe_ratio) if quote.pe_ratio else None,
        "market_cap": float(quote.market_cap) if quote.market_cap else None,
        "week_52_high": float(quote.week_52_high) if quote.week_52_high else None,
        "week_52_low": float(quote.week_52_low) if quote.week_52_low else None,
    }


async def execute_get_positions(input: dict) -> dict:
    """Get all open positions from the brokerage account."""
    client = _require_client()
    account = _require_account()
    ops = AccountOperations(client)
    portfolio = await ops.get_portfolio(account)
    return {
        "positions": [
            {
                "symbol": p.symbol,
                "quantity": float(p.quantity),
                "position_type": p.position_type,
                "current_price": float(p.current_price),
                "average_cost": float(p.average_cost),
                "market_value": float(p.market_value),
                "cost_basis": float(p.cost_basis),
                "pnl": float(p.pnl),
                "pnl_percent": float(p.pnl_percent),
                "day_pnl": float(p.day_pnl),
                "description": p.symbol_description,
            }
            for p in portfolio.positions
        ],
        "total_market_value": float(portfolio.total_market_value),
        "total_pnl": float(portfolio.total_pnl),
        "total_day_pnl": float(portfolio.total_day_pnl),
    }


async def execute_get_account_balance(input: dict) -> dict:
    """Get account balance, cash, and buying power."""
    client = _require_client()
    account = _require_account()
    ops = AccountOperations(client)
    balance = await ops.get_balance(account)
    return {
        "total_account_value": float(balance.total_account_value),
        "cash": float(balance.net_cash),
        "cash_available_for_investment": float(balance.cash_available_for_investment),
        "cash_available_for_withdrawal": float(balance.cash_available_for_withdrawal),
        "margin_buying_power": float(balance.margin_buying_power) if balance.margin_buying_power else None,
        "account_type": balance.account_type,
    }


async def execute_place_order(input: dict) -> dict:
    """
    Build an order and return pending_approval status.

    The agent loop in agent.py detects {"status": "pending_approval"}
    and pauses execution until the user confirms.
    """
    ticker = input["ticker"].upper().strip()
    action = input["action"].lower()
    quantity = int(input["quantity"])
    order_type = input["order_type"].lower()
    limit_price = input.get("limit_price")

    side = OrderSide.BUY if action == "buy" else OrderSide.SELL
    otype = OrderType.LIMIT if order_type == "limit" else OrderType.MARKET

    from decimal import Decimal

    order_data = {
        "ticker": ticker,
        "action": action,
        "quantity": quantity,
        "order_type": order_type,
        "limit_price": limit_price,
        "side": side.value,
    }

    # Return pending_approval — agent.py will pause and wait for user
    return {
        "status": "pending_approval",
        "order": order_data,
        "message": (
            f"{'Buy' if action == 'buy' else 'Sell'} {quantity} shares of {ticker} "
            f"({order_type}{f' @ ${limit_price}' if limit_price else ''})"
        ),
    }


BROKER_TOOL_EXECUTORS: dict[str, Any] = {
    "get_quote": execute_get_quote,
    "get_positions": execute_get_positions,
    "get_account_balance": execute_get_account_balance,
    "place_order": execute_place_order,
}
