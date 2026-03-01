"""
Woden Trading Assistant - Broker Tool Definitions

Claude tool_use schemas and executors for broker operations:
get_quote, get_positions, get_account_balance, place_order,
get_order_history, get_transactions, get_option_chain,
get_option_expiry_dates, lookup_symbol, cancel_order.

All executors call through existing broker/ module singletons.
"""

import logging
from datetime import datetime, timedelta
from typing import Any

from backend.broker.client import ETradeClient
from backend.broker.accounts import AccountOperations
from backend.broker.orders import OrderOperations, OrderRequest
from backend.market.quotes import get_quote_provider
from backend.models.enums import OrderSide, OrderType, OrderDuration

logger = logging.getLogger(__name__)


def _extract_error_info(e: Exception) -> dict:
    """Extract structured error info from a broker exception, including response body and status code."""
    body = getattr(e, 'response_body', None) or getattr(e, 'text', None)
    if body is None and hasattr(e, 'response') and e.response is not None:
        try:
            body = e.response.text
        except Exception:
            pass
    if isinstance(body, bytes):
        try:
            body = body.decode('utf-8')
        except Exception:
            body = repr(body)

    status_code = getattr(e, 'status_code', None)
    if status_code is None and hasattr(e, 'response') and e.response is not None:
        try:
            status_code = e.response.status_code
        except Exception:
            pass

    info: dict[str, Any] = {"error": str(e)}
    if status_code is not None:
        info["status_code"] = status_code
    if body:
        info["response_body"] = str(body)[:500]
    if status_code == 401:
        info["hint"] = "401 = session expired. Call reauthenticate_etrade before retrying."
    return info

# ---------------------------------------------------------------------------
# Singleton broker references — set during app startup via configure()
# ---------------------------------------------------------------------------
_etrade_client: ETradeClient | None = None
_account_id_key: str | None = None


async def is_broker_connected() -> bool:
    """Check broker connectivity: singleton first, then token store fallback."""
    if _etrade_client is not None:
        return True
    # Tokens may be valid but client not initialized (e.g., after re-auth)
    try:
        from backend.api.auth_router import _auth_state
        info = await _auth_state.token_store.get_token_info()
        if info and not info.get("is_expired"):
            return True  # Tokens valid — don't trigger re-auth
    except Exception:
        pass
    return False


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
        "Place an equity/stock order (buy, sell, short, cover). For options use place_option_order. "
        "Supports market, limit, stop, stop_limit, and trailing_stop orders. "
        "Goes through the approval gate (async, non-blocking) — the user must confirm before execution. "
        "The tool returns immediately with a pending status; execution happens after user approval."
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
                "enum": ["buy", "sell", "sell_short", "buy_to_cover"],
                "description": "Order action",
            },
            "quantity": {
                "type": "integer",
                "description": "Number of shares",
            },
            "order_type": {
                "type": "string",
                "enum": ["market", "limit", "stop", "stop_limit", "trailing_stop"],
                "description": "Order type",
            },
            "limit_price": {
                "type": "number",
                "description": "Limit price (required for limit and stop_limit orders)",
            },
            "stop_price": {
                "type": "number",
                "description": "Stop/trigger price (required for stop, stop_limit, and trailing_stop orders)",
            },
            "duration": {
                "type": "string",
                "enum": ["day", "gtc", "ioc", "fok"],
                "description": "Time in force (default: day)",
            },
        },
        "required": ["ticker", "action", "quantity", "order_type"],
    },
}

GET_ORDER_HISTORY_SCHEMA: dict[str, Any] = {
    "name": "get_order_history",
    "description": (
        "Get order history from E*TRADE. Shows all orders (open, executed, cancelled) "
        "with dates, prices, and fill details. Use this to answer questions like "
        "'when did I buy X?' or 'show my recent trades'."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "status": {
                "type": "string",
                "enum": ["OPEN", "EXECUTED", "CANCELLED", "INDIVIDUAL_FILLS", "CANCEL_REQUESTED", "EXPIRED", "REJECTED"],
                "description": "Filter by order status. Omit to get all orders.",
            },
            "symbol": {
                "type": "string",
                "description": "Filter by symbol (e.g. 'AAPL' or 'AAPL,MSFT' for multiple)",
            },
            "days_back": {
                "type": "integer",
                "description": "Number of days of history to retrieve (default: 30, max: 180)",
            },
            "count": {
                "type": "integer",
                "description": "Maximum orders to return (default: 50)",
            },
        },
        "required": [],
    },
}

GET_TRANSACTIONS_SCHEMA: dict[str, Any] = {
    "name": "get_transactions",
    "description": (
        "Get account transaction history from E*TRADE. Shows buys, sells, dividends, "
        "fees, interest, and other account activity with dates and amounts."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "days_back": {
                "type": "integer",
                "description": "Number of days of history (default: 30)",
            },
            "count": {
                "type": "integer",
                "description": "Maximum transactions to return (default: 50, max: 50)",
            },
        },
        "required": [],
    },
}

GET_OPTION_CHAIN_SCHEMA: dict[str, Any] = {
    "name": "get_option_chain",
    "description": (
        "Get option chain data for a symbol. Returns calls and/or puts with strikes, "
        "prices, greeks (delta, gamma, theta, vega, IV), open interest, and volume."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "symbol": {
                "type": "string",
                "description": "Underlying stock symbol",
            },
            "expiry_year": {
                "type": "integer",
                "description": "Expiration year (e.g. 2026)",
            },
            "expiry_month": {
                "type": "integer",
                "description": "Expiration month (1-12)",
            },
            "expiry_day": {
                "type": "integer",
                "description": "Expiration day of month",
            },
            "strike_price_near": {
                "type": "number",
                "description": "Center strike price (defaults to current stock price)",
            },
            "no_of_strikes": {
                "type": "integer",
                "description": "Number of strikes to return (default: 10)",
            },
            "chain_type": {
                "type": "string",
                "enum": ["CALL", "PUT", "CALLPUT"],
                "description": "Type of options to return (default: CALLPUT)",
            },
        },
        "required": ["symbol"],
    },
}

GET_OPTION_EXPIRY_DATES_SCHEMA: dict[str, Any] = {
    "name": "get_option_expiry_dates",
    "description": "Get all available option expiration dates for a symbol.",
    "input_schema": {
        "type": "object",
        "properties": {
            "symbol": {
                "type": "string",
                "description": "Stock ticker symbol",
            },
        },
        "required": ["symbol"],
    },
}

LOOKUP_SYMBOL_SCHEMA: dict[str, Any] = {
    "name": "lookup_symbol",
    "description": "Search for stock tickers by company name or partial symbol. Returns matching symbols and descriptions.",
    "input_schema": {
        "type": "object",
        "properties": {
            "search": {
                "type": "string",
                "description": "Company name or partial ticker to search for",
            },
        },
        "required": ["search"],
    },
}

CANCEL_ORDER_SCHEMA: dict[str, Any] = {
    "name": "cancel_order",
    "description": "Cancel an open order by order ID. Use get_order_history with status='OPEN' to find active order IDs.",
    "input_schema": {
        "type": "object",
        "properties": {
            "order_id": {
                "type": "string",
                "description": "The E*TRADE order ID to cancel",
            },
        },
        "required": ["order_id"],
    },
}

PLACE_OPTION_ORDER_SCHEMA: dict[str, Any] = {
    "name": "place_option_order",
    "description": (
        "Place an option order (open or close). Supports calls and puts. "
        "Use get_option_chain to find strikes/expiries first. "
        "buy_open opens a long, sell_close closes it. sell_open writes/shorts, buy_close closes a short. "
        "Goes through the approval gate (async, non-blocking) — the user must confirm before execution. "
        "The tool returns immediately with a pending status; execution happens after user approval."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "symbol": {
                "type": "string",
                "description": "Underlying stock ticker symbol (e.g. AAPL)",
            },
            "call_put": {
                "type": "string",
                "enum": ["call", "put"],
                "description": "Option type: call or put",
            },
            "expiry_year": {
                "type": "integer",
                "description": "Expiration year (e.g. 2026)",
            },
            "expiry_month": {
                "type": "integer",
                "description": "Expiration month (1-12)",
            },
            "expiry_day": {
                "type": "integer",
                "description": "Expiration day of month",
            },
            "strike_price": {
                "type": "number",
                "description": "Strike price",
            },
            "action": {
                "type": "string",
                "enum": ["buy_open", "sell_close", "buy_close", "sell_open"],
                "description": "Option action: buy_open (open long), sell_close (close long), sell_open (write/short), buy_close (close short)",
            },
            "quantity": {
                "type": "integer",
                "description": "Number of contracts",
            },
            "order_type": {
                "type": "string",
                "enum": ["market", "limit", "stop", "stop_limit"],
                "description": "Order type",
            },
            "limit_price": {
                "type": "number",
                "description": "Limit price (required for limit and stop_limit orders)",
            },
            "stop_price": {
                "type": "number",
                "description": "Stop/trigger price (required for stop and stop_limit orders)",
            },
            "duration": {
                "type": "string",
                "enum": ["day", "gtc"],
                "description": "Time in force (default: day)",
            },
        },
        "required": ["symbol", "call_put", "expiry_year", "expiry_month", "expiry_day", "strike_price", "action", "quantity", "order_type"],
    },
}

BROKER_TOOL_SCHEMAS = [
    GET_QUOTE_SCHEMA,
    GET_POSITIONS_SCHEMA,
    GET_ACCOUNT_BALANCE_SCHEMA,
    PLACE_ORDER_SCHEMA,
    PLACE_OPTION_ORDER_SCHEMA,
    GET_ORDER_HISTORY_SCHEMA,
    GET_TRANSACTIONS_SCHEMA,
    GET_OPTION_CHAIN_SCHEMA,
    GET_OPTION_EXPIRY_DATES_SCHEMA,
    LOOKUP_SYMBOL_SCHEMA,
    CANCEL_ORDER_SCHEMA,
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
    try:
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
                    "instrument_type": p.instrument_type,
                }
                for p in portfolio.positions
            ],
            "total_market_value": float(portfolio.total_market_value),
            "total_pnl": float(portfolio.total_pnl),
            "total_day_pnl": float(portfolio.total_day_pnl),
        }
    except Exception as e:
        logger.error(f"get_positions failed: {e}")
        return _extract_error_info(e)


async def execute_get_account_balance(input: dict) -> dict:
    """Get account balance, cash, and buying power."""
    try:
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
    except Exception as e:
        logger.error(f"get_account_balance failed: {e}")
        return _extract_error_info(e)


async def execute_place_order(input: dict) -> dict:
    """
    Build an equity order and execute it via E*Trade preview+place.

    This runs AFTER the approval gate in agent.py has already obtained
    user confirmation. It previews then places the order with E*Trade.
    """
    from decimal import Decimal

    client = _require_client()
    account = _require_account()

    ticker = input["ticker"].upper().strip()
    action = input["action"].lower()
    quantity = int(input["quantity"])
    order_type_str = input["order_type"].lower()
    limit_price = input.get("limit_price")
    stop_price = input.get("stop_price")
    duration = input.get("duration", "day").lower()

    side_map = {
        "buy": OrderSide.BUY,
        "sell": OrderSide.SELL,
        "sell_short": OrderSide.SELL_SHORT,
        "buy_to_cover": OrderSide.BUY_TO_COVER,
    }
    side = side_map.get(action, OrderSide.BUY)

    ot_map = {
        "market": OrderType.MARKET,
        "limit": OrderType.LIMIT,
        "stop": OrderType.STOP,
        "stop_limit": OrderType.STOP_LIMIT,
        "trailing_stop": OrderType.TRAILING_STOP,
    }
    dur_map = {
        "day": OrderDuration.DAY,
        "gtc": OrderDuration.GTC,
        "ioc": OrderDuration.IOC,
        "fok": OrderDuration.FOK,
    }

    order = OrderRequest(
        symbol=ticker,
        quantity=quantity,
        side=side,
        order_type=ot_map.get(order_type_str, OrderType.MARKET),
        duration=dur_map.get(duration, OrderDuration.DAY),
        limit_price=Decimal(str(limit_price)) if limit_price is not None else None,
        stop_price=Decimal(str(stop_price)) if stop_price is not None else None,
        security_type="EQ",
    )

    errors = order.validate()
    if errors:
        return {"error": f"Invalid order: {', '.join(errors)}"}

    ops = OrderOperations(client)
    try:
        result = await ops.preview_and_place(account, order)
        return {
            "status": "filled" if result.status == "EXECUTED" else "submitted",
            "order_id": result.order_id,
            "symbol": result.symbol,
            "action": action,
            "quantity": result.quantity,
            "price_type": result.price_type,
            "limit_price": float(result.limit_price) if result.limit_price else None,
            "stop_price": float(result.stop_price) if result.stop_price else None,
            "message": result.message or f"Order placed: {action} {quantity} {ticker}",
        }
    except Exception as e:
        logger.error(f"Order execution failed for {ticker}: {e}")
        return _extract_error_info(e)


async def execute_place_option_order(input: dict) -> dict:
    """
    Build an option order and execute it via E*Trade preview+place.

    This runs AFTER the approval gate in agent.py has already obtained
    user confirmation.
    """
    from decimal import Decimal

    client = _require_client()
    account = _require_account()

    symbol = input["symbol"].upper().strip()
    call_put = input["call_put"].upper()  # "CALL" or "PUT"
    expiry_year = int(input["expiry_year"])
    expiry_month = int(input["expiry_month"])
    expiry_day = int(input["expiry_day"])
    strike_price = float(input["strike_price"])
    action = input["action"].lower()
    quantity = int(input["quantity"])
    order_type_str = input["order_type"].lower()
    limit_price = input.get("limit_price")
    stop_price = input.get("stop_price")
    duration = input.get("duration", "day").lower()

    side_map = {
        "buy_open": OrderSide.BUY_OPEN,
        "sell_close": OrderSide.SELL_CLOSE,
        "buy_close": OrderSide.BUY_CLOSE,
        "sell_open": OrderSide.SELL_OPEN,
    }
    side = side_map.get(action)
    if side is None:
        return {"error": f"Invalid option action: {action}"}

    ot_map = {
        "market": OrderType.MARKET,
        "limit": OrderType.LIMIT,
        "stop": OrderType.STOP,
        "stop_limit": OrderType.STOP_LIMIT,
    }
    dur_map = {
        "day": OrderDuration.DAY,
        "gtc": OrderDuration.GTC,
    }

    order = OrderRequest(
        symbol=symbol,
        quantity=quantity,
        side=side,
        order_type=ot_map.get(order_type_str, OrderType.MARKET),
        duration=dur_map.get(duration, OrderDuration.DAY),
        limit_price=Decimal(str(limit_price)) if limit_price is not None else None,
        stop_price=Decimal(str(stop_price)) if stop_price is not None else None,
        security_type="OPTN",
        call_put=call_put,
        expiry_year=expiry_year,
        expiry_month=expiry_month,
        expiry_day=expiry_day,
        strike_price=strike_price,
    )

    errors = order.validate()
    if errors:
        return {"error": f"Invalid option order: {', '.join(errors)}"}

    ops = OrderOperations(client)
    try:
        result = await ops.preview_and_place(account, order)
        return {
            "status": "filled" if result.status == "EXECUTED" else "submitted",
            "order_id": result.order_id,
            "symbol": symbol,
            "call_put": call_put.lower(),
            "strike_price": strike_price,
            "expiry": f"{expiry_year}-{expiry_month:02d}-{expiry_day:02d}",
            "action": action,
            "quantity": result.quantity,
            "price_type": result.price_type,
            "limit_price": float(result.limit_price) if result.limit_price else None,
            "stop_price": float(result.stop_price) if result.stop_price else None,
            "message": result.message or f"Option order placed: {action} {quantity} {symbol} ${strike_price} {call_put}",
        }
    except Exception as e:
        logger.error(f"Option order execution failed for {symbol}: {e}")
        return _extract_error_info(e)


async def execute_get_order_history(input: dict) -> dict:
    """Get order history from E*TRADE."""
    try:
        client = _require_client()
        account = _require_account()
        ops = OrderOperations(client)

        days_back = min(input.get("days_back", 30), 180)
        from_date = (datetime.now() - timedelta(days=days_back)).strftime("%m%d%Y")
        status = input.get("status")
        symbol = input.get("symbol", "").upper().strip() or None
        count = input.get("count", 50)

        to_date = datetime.now().strftime("%m%d%Y")
        response = await client.get_orders(
            account,
            status=status,
            from_date=from_date,
            to_date=to_date,
            symbol=symbol,
            count=count,
        )

        orders_response = response.get("OrdersResponse", {})
        orders = orders_response.get("Order", [])
        if isinstance(orders, dict):
            orders = [orders]

        results = []
        for order_data in orders:
            order_detail = order_data.get("OrderDetail", [{}])[0]
            instrument = order_detail.get("Instrument", [{}])[0]
            product = instrument.get("Product", {})

            placed_time = None
            if order_data.get("placedTime"):
                try:
                    placed_time = datetime.fromtimestamp(order_data["placedTime"] / 1000).isoformat()
                except (ValueError, TypeError):
                    pass

            executed_time = None
            if order_data.get("executedTime"):
                try:
                    executed_time = datetime.fromtimestamp(order_data["executedTime"] / 1000).isoformat()
                except (ValueError, TypeError):
                    pass

            results.append({
                "order_id": str(order_data.get("orderId", "")),
                "status": order_data.get("orderStatus", ""),
                "symbol": product.get("symbol", ""),
                "action": instrument.get("orderAction", ""),
                "quantity": instrument.get("orderedQuantity", 0),
                "filled_quantity": instrument.get("filledQuantity", 0),
                "price_type": order_detail.get("priceType", ""),
                "limit_price": order_detail.get("limitPrice"),
                "stop_price": order_detail.get("stopPrice"),
                "avg_execution_price": instrument.get("averageExecutionPrice"),
                "placed_time": placed_time,
                "executed_time": executed_time,
            })

        return {"orders": results, "count": len(results)}
    except Exception as e:
        logger.error(f"get_order_history failed: {e}")
        return _extract_error_info(e)


async def execute_get_transactions(input: dict) -> dict:
    """Get account transaction history from E*TRADE."""
    try:
        client = _require_client()
        account = _require_account()
        ops = AccountOperations(client)

        days_back = input.get("days_back", 30)
        count = min(input.get("count", 50), 50)
        start_date = (datetime.now() - timedelta(days=days_back)).strftime("%m%d%Y")

        transactions = await ops.get_transactions(
            account,
            start_date=start_date,
            count=count,
        )

        return {
            "transactions": [
                {
                    "transaction_id": tx.transaction_id,
                    "date": tx.date.isoformat(),
                    "description": tx.description,
                    "amount": float(tx.amount),
                    "type": tx.transaction_type,
                    "category": tx.category,
                    "symbol": tx.symbol,
                    "quantity": float(tx.quantity) if tx.quantity else None,
                    "price": float(tx.price) if tx.price else None,
                    "fee": float(tx.fee) if tx.fee else None,
                    "settlement_date": tx.settlement_date.isoformat() if tx.settlement_date else None,
                }
                for tx in transactions
            ],
            "count": len(transactions),
        }
    except Exception as e:
        logger.error(f"get_transactions failed: {e}")
        return _extract_error_info(e)


async def execute_get_option_chain(input: dict) -> dict:
    """Get option chain data for a symbol."""
    client = _require_client()
    symbol = input["symbol"].upper().strip()

    response = await client.get_option_chains(
        symbol=symbol,
        expiry_year=input.get("expiry_year"),
        expiry_month=input.get("expiry_month"),
        expiry_day=input.get("expiry_day"),
        strike_price_near=input.get("strike_price_near"),
        no_of_strikes=input.get("no_of_strikes", 10),
        chain_type=input.get("chain_type", "CALLPUT"),
    )

    chain_response = response.get("OptionChainResponse", {})
    option_pairs = chain_response.get("OptionPair", [])
    if isinstance(option_pairs, dict):
        option_pairs = [option_pairs]

    contracts = []
    for pair in option_pairs:
        for side in ("Call", "Put"):
            option = pair.get(side)
            if not option:
                continue
            greeks = option.get("OptionGreeks", {})
            contracts.append({
                "type": side.lower(),
                "symbol": option.get("symbol", ""),
                "strike_price": option.get("strikePrice"),
                "expiry": option.get("expirationDate"),
                "bid": option.get("bid"),
                "ask": option.get("ask"),
                "last_price": option.get("lastPrice"),
                "volume": option.get("volume"),
                "open_interest": option.get("openInterest"),
                "iv": greeks.get("iv"),
                "delta": greeks.get("delta"),
                "gamma": greeks.get("gamma"),
                "theta": greeks.get("theta"),
                "vega": greeks.get("vega"),
                "rho": greeks.get("rho"),
                "in_the_money": option.get("inTheMoney"),
            })

    return {
        "symbol": symbol,
        "contracts": contracts,
        "count": len(contracts),
    }


async def execute_get_option_expiry_dates(input: dict) -> dict:
    """Get available option expiry dates for a symbol."""
    client = _require_client()
    symbol = input["symbol"].upper().strip()

    response = await client.get_option_expiry_dates(symbol)

    expiry_response = response.get("OptionExpireDateResponse", {})
    expiry_dates = expiry_response.get("ExpirationDate", [])
    if isinstance(expiry_dates, dict):
        expiry_dates = [expiry_dates]

    dates = []
    for ed in expiry_dates:
        year = ed.get("year")
        month = ed.get("month")
        day = ed.get("day")
        if year and month and day:
            dates.append({
                "year": year,
                "month": month,
                "day": day,
                "date": f"{year}-{month:02d}-{day:02d}" if isinstance(month, int) else f"{year}-{month}-{day}",
                "expiry_type": ed.get("expiryType", ""),
            })

    return {"symbol": symbol, "expiry_dates": dates}


async def execute_lookup_symbol(input: dict) -> dict:
    """Search for symbols by company name or partial ticker."""
    client = _require_client()
    search = input["search"].strip()

    response = await client.lookup_symbol(search)

    lookup_response = response.get("LookupResponse", {})
    results = lookup_response.get("Data", [])
    if isinstance(results, dict):
        results = [results]

    return {
        "results": [
            {
                "symbol": r.get("symbol", ""),
                "description": r.get("description", ""),
                "type": r.get("type", ""),
            }
            for r in results
        ],
        "count": len(results),
    }


async def execute_cancel_order(input: dict) -> dict:
    """Cancel an open order by order ID."""
    client = _require_client()
    account = _require_account()
    ops = OrderOperations(client)

    order_id = str(input["order_id"]).strip()
    success = await ops.cancel_order(account, order_id)

    return {
        "order_id": order_id,
        "cancelled": success,
        "message": f"Order {order_id} cancelled successfully" if success else f"Failed to cancel order {order_id}",
    }


BROKER_TOOL_EXECUTORS: dict[str, Any] = {
    "get_quote": execute_get_quote,
    "get_positions": execute_get_positions,
    "get_account_balance": execute_get_account_balance,
    "place_order": execute_place_order,
    "place_option_order": execute_place_option_order,
    "get_order_history": execute_get_order_history,
    "get_transactions": execute_get_transactions,
    "get_option_chain": execute_get_option_chain,
    "get_option_expiry_dates": execute_get_option_expiry_dates,
    "lookup_symbol": execute_lookup_symbol,
    "cancel_order": execute_cancel_order,
}
