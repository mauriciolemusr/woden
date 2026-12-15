"""
Woden Trading Assistant - E*Trade Account Operations

High-level account operations using the E*Trade API client.
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Optional

from backend.broker.client import ETradeClient, ETradeAPIError

logger = logging.getLogger(__name__)


@dataclass
class AccountInfo:
    """Account information."""
    account_id: str
    account_id_key: str
    account_name: str
    account_desc: str
    account_type: str
    institution_type: str
    account_status: str
    closed_date: Optional[str] = None


@dataclass
class AccountBalance:
    """Account balance information."""
    account_id: str
    account_id_key: str
    total_account_value: Decimal
    net_cash: Decimal
    cash_available_for_investment: Decimal
    cash_available_for_withdrawal: Decimal
    unsettled_cash: Decimal
    margin_buying_power: Optional[Decimal] = None
    day_trading_buying_power: Optional[Decimal] = None
    account_type: str = "CASH"
    as_of: Optional[datetime] = None


@dataclass
class Position:
    """Portfolio position."""
    symbol: str
    quantity: Decimal
    position_type: str  # LONG, SHORT
    cost_basis: Decimal
    current_price: Decimal
    market_value: Decimal
    pnl: Decimal
    pnl_percent: Decimal
    day_pnl: Decimal
    day_pnl_percent: Decimal
    average_cost: Decimal
    symbol_description: str = ""
    instrument_type: str = "EQ"  # EQ, OPTN, etc.
    quote_timestamp: Optional[datetime] = None


@dataclass
class Portfolio:
    """Account portfolio."""
    account_id: str
    account_id_key: str
    positions: list[Position] = field(default_factory=list)
    total_market_value: Decimal = Decimal("0")
    total_pnl: Decimal = Decimal("0")
    total_day_pnl: Decimal = Decimal("0")
    as_of: Optional[datetime] = None


@dataclass
class Transaction:
    """Account transaction record."""
    transaction_id: str
    date: datetime
    description: str
    amount: Decimal
    transaction_type: str
    category: str
    symbol: Optional[str] = None
    quantity: Optional[Decimal] = None
    price: Optional[Decimal] = None
    fee: Optional[Decimal] = None
    settlement_date: Optional[datetime] = None


class AccountOperations:
    """
    High-level account operations.

    Provides simplified access to account data with:
    - Type-safe data classes
    - Automatic data conversion
    - Error handling
    """

    def __init__(self, client: ETradeClient):
        """
        Initialize account operations.

        Args:
            client: Authenticated E*Trade client
        """
        self.client = client

    async def list_accounts(self) -> list[AccountInfo]:
        """
        Get list of all accounts.

        Returns:
            List of AccountInfo objects
        """
        try:
            response = await self.client.get_accounts()
            accounts_data = response.get("AccountListResponse", {}).get("Accounts", {}).get("Account", [])

            # Handle single account (not in list)
            if isinstance(accounts_data, dict):
                accounts_data = [accounts_data]

            accounts = []
            for acc in accounts_data:
                accounts.append(AccountInfo(
                    account_id=acc.get("accountId", ""),
                    account_id_key=acc.get("accountIdKey", ""),
                    account_name=acc.get("accountName", ""),
                    account_desc=acc.get("accountDesc", ""),
                    account_type=acc.get("accountType", ""),
                    institution_type=acc.get("institutionType", ""),
                    account_status=acc.get("accountStatus", ""),
                    closed_date=acc.get("closedDate"),
                ))

            logger.info(f"Retrieved {len(accounts)} accounts")
            return accounts

        except ETradeAPIError as e:
            logger.error(f"Failed to list accounts: {e}")
            raise

    async def get_balance(self, account_id_key: str) -> AccountBalance:
        """
        Get account balance.

        Args:
            account_id_key: Account identifier key

        Returns:
            AccountBalance object
        """
        try:
            response = await self.client.get_account_balance(account_id_key)
            balance_data = response.get("BalanceResponse", {})

            # Extract computed balance values
            computed = balance_data.get("Computed", {})

            balance = AccountBalance(
                account_id=balance_data.get("accountId", ""),
                account_id_key=account_id_key,
                total_account_value=Decimal(str(computed.get("RealTimeValues", {}).get("totalAccountValue", 0))),
                net_cash=Decimal(str(computed.get("netCash", 0))),
                cash_available_for_investment=Decimal(str(computed.get("cashAvailableForInvestment", 0))),
                cash_available_for_withdrawal=Decimal(str(computed.get("cashAvailableForWithdrawal", 0))),
                unsettled_cash=Decimal(str(computed.get("unsettledCash", 0))),
                margin_buying_power=(
                    Decimal(str(computed.get("marginBuyingPower", 0)))
                    if computed.get("marginBuyingPower") else None
                ),
                day_trading_buying_power=(
                    Decimal(str(computed.get("dtBuyingPower", 0)))
                    if computed.get("dtBuyingPower") else None
                ),
                account_type=balance_data.get("accountType", "CASH"),
                as_of=datetime.now(),
            )

            logger.info(f"Retrieved balance for account {account_id_key}: ${balance.total_account_value}")
            return balance

        except ETradeAPIError as e:
            logger.error(f"Failed to get balance for {account_id_key}: {e}")
            raise

    async def get_portfolio(self, account_id_key: str) -> Portfolio:
        """
        Get account portfolio with positions.

        Args:
            account_id_key: Account identifier key

        Returns:
            Portfolio object with positions
        """
        try:
            response = await self.client.get_portfolio(account_id_key)
            portfolio_data = response.get("PortfolioResponse", {})
            account_portfolio = portfolio_data.get("AccountPortfolio", [])

            # Handle single portfolio (not in list)
            if isinstance(account_portfolio, dict):
                account_portfolio = [account_portfolio]

            positions = []
            total_market_value = Decimal("0")
            total_pnl = Decimal("0")
            total_day_pnl = Decimal("0")

            for portfolio_item in account_portfolio:
                for position_data in portfolio_item.get("Position", []):
                    product = position_data.get("Product", {})
                    quick = position_data.get("Quick", {})

                    quantity = Decimal(str(position_data.get("quantity", 0)))
                    current_price = Decimal(str(quick.get("lastTrade", 0)))
                    cost_basis = Decimal(str(position_data.get("totalCost", 0)))
                    market_value = Decimal(str(position_data.get("marketValue", 0)))
                    pnl = Decimal(str(position_data.get("totalGain", 0)))
                    pnl_percent = Decimal(str(position_data.get("totalGainPct", 0)))
                    day_pnl = Decimal(str(quick.get("change", 0))) * quantity
                    day_pnl_percent = Decimal(str(quick.get("changePct", 0)))

                    position = Position(
                        symbol=product.get("symbol", ""),
                        quantity=quantity,
                        position_type=position_data.get("positionType", "LONG"),
                        cost_basis=cost_basis,
                        current_price=current_price,
                        market_value=market_value,
                        pnl=pnl,
                        pnl_percent=pnl_percent,
                        day_pnl=day_pnl,
                        day_pnl_percent=day_pnl_percent,
                        average_cost=(
                            cost_basis / quantity if quantity != 0 else Decimal("0")
                        ),
                        symbol_description=position_data.get("symbolDescription", ""),
                        instrument_type=product.get("securityType", "EQ"),
                        quote_timestamp=datetime.now(),
                    )
                    positions.append(position)

                    total_market_value += market_value
                    total_pnl += pnl
                    total_day_pnl += day_pnl

            portfolio = Portfolio(
                account_id=portfolio_item.get("accountId", "") if account_portfolio else "",
                account_id_key=account_id_key,
                positions=positions,
                total_market_value=total_market_value,
                total_pnl=total_pnl,
                total_day_pnl=total_day_pnl,
                as_of=datetime.now(),
            )

            logger.info(f"Retrieved portfolio for {account_id_key}: {len(positions)} positions")
            return portfolio

        except ETradeAPIError as e:
            logger.error(f"Failed to get portfolio for {account_id_key}: {e}")
            raise

    async def get_account_summary(self, account_id_key: str) -> dict:
        """
        Get combined account summary with balance and portfolio.

        Args:
            account_id_key: Account identifier key

        Returns:
            Dictionary with balance and portfolio summary
        """
        balance = await self.get_balance(account_id_key)
        portfolio = await self.get_portfolio(account_id_key)

        return {
            "account_id_key": account_id_key,
            "balance": {
                "total_value": float(balance.total_account_value),
                "cash": float(balance.net_cash),
                "available_to_trade": float(balance.cash_available_for_investment),
                "margin_buying_power": (
                    float(balance.margin_buying_power) if balance.margin_buying_power else None
                ),
            },
            "portfolio": {
                "position_count": len(portfolio.positions),
                "market_value": float(portfolio.total_market_value),
                "total_pnl": float(portfolio.total_pnl),
                "day_pnl": float(portfolio.total_day_pnl),
            },
            "positions": [
                {
                    "symbol": p.symbol,
                    "quantity": float(p.quantity),
                    "current_price": float(p.current_price),
                    "market_value": float(p.market_value),
                    "pnl": float(p.pnl),
                    "pnl_percent": float(p.pnl_percent),
                }
                for p in portfolio.positions
            ],
            "as_of": datetime.now().isoformat(),
        }

    async def get_transactions(
        self,
        account_id_key: str,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        sort_order: str = "DESC",
        count: int = 50,
    ) -> list[Transaction]:
        """
        Get account transaction history.

        Args:
            account_id_key: Account identifier key
            start_date: Start date (MMDDYYYY)
            end_date: End date (MMDDYYYY)
            sort_order: ASC or DESC
            count: Max transactions (up to 50)

        Returns:
            List of Transaction objects
        """
        try:
            response = await self.client.get_transactions(
                account_id_key,
                start_date=start_date,
                end_date=end_date,
                sort_order=sort_order,
                count=count,
            )

            tx_list = (
                response
                .get("TransactionListResponse", {})
                .get("Transaction", [])
            )

            if isinstance(tx_list, dict):
                tx_list = [tx_list]

            transactions = []
            for tx in tx_list:
                brokerage = tx.get("brokerage", {})
                product = brokerage.get("product", [{}])
                if isinstance(product, dict):
                    product = [product]
                first_product = product[0] if product else {}

                # Transaction date is epoch milliseconds
                tx_date_ms = tx.get("transactionDate")
                tx_date = (
                    datetime.fromtimestamp(tx_date_ms / 1000)
                    if tx_date_ms else datetime.now()
                )

                settlement_ms = tx.get("settlementDate")
                settlement_date = (
                    datetime.fromtimestamp(settlement_ms / 1000)
                    if settlement_ms else None
                )

                transactions.append(Transaction(
                    transaction_id=str(tx.get("transactionId", "")),
                    date=tx_date,
                    description=tx.get("description", ""),
                    amount=Decimal(str(tx.get("amount", 0))),
                    transaction_type=brokerage.get("transactionType", ""),
                    category=tx.get("category", {}).get("categoryName", "") if isinstance(tx.get("category"), dict) else str(tx.get("category", "")),
                    symbol=first_product.get("symbol"),
                    quantity=(
                        Decimal(str(brokerage["quantity"]))
                        if brokerage.get("quantity") else None
                    ),
                    price=(
                        Decimal(str(brokerage["price"]))
                        if brokerage.get("price") else None
                    ),
                    fee=(
                        Decimal(str(brokerage["fee"]))
                        if brokerage.get("fee") else None
                    ),
                    settlement_date=settlement_date,
                ))

            logger.info(f"Retrieved {len(transactions)} transactions for {account_id_key}")
            return transactions

        except ETradeAPIError as e:
            logger.error(f"Failed to get transactions for {account_id_key}: {e}")
            raise

    async def get_primary_account(self) -> Optional[AccountInfo]:
        """
        Get the primary (first) account.

        Returns:
            AccountInfo for primary account, or None if no accounts
        """
        accounts = await self.list_accounts()
        if accounts:
            return accounts[0]
        return None
