"""
Woden Trading Assistant - Account Syncer

Account balance synchronization with 5-minute TTL cache.
Caches balances to reduce API calls while maintaining reasonably fresh data.
"""

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any, Optional, Protocol, runtime_checkable

from cachetools import TTLCache
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

logger = logging.getLogger(__name__)

# Cache configuration
CACHE_TTL_SECONDS = 300  # 5 minutes
CACHE_MAX_SIZE = 50  # Max accounts to cache


@dataclass
class CachedAccountBalance:
    """Cached account balance with metadata."""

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
    cached_at: datetime = field(default_factory=datetime.utcnow)

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary representation."""
        return {
            "account_id": self.account_id,
            "account_id_key": self.account_id_key,
            "total_account_value": float(self.total_account_value),
            "net_cash": float(self.net_cash),
            "cash_available_for_investment": float(self.cash_available_for_investment),
            "cash_available_for_withdrawal": float(self.cash_available_for_withdrawal),
            "unsettled_cash": float(self.unsettled_cash),
            "margin_buying_power": (
                float(self.margin_buying_power) if self.margin_buying_power else None
            ),
            "day_trading_buying_power": (
                float(self.day_trading_buying_power)
                if self.day_trading_buying_power
                else None
            ),
            "account_type": self.account_type,
            "cached_at": self.cached_at.isoformat(),
        }


@dataclass
class CachedAccountInfo:
    """Cached account basic information."""

    account_id: str
    account_id_key: str
    account_name: str
    account_desc: str
    account_type: str
    institution_type: str
    account_status: str
    cached_at: datetime = field(default_factory=datetime.utcnow)

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary representation."""
        return {
            "account_id": self.account_id,
            "account_id_key": self.account_id_key,
            "account_name": self.account_name,
            "account_desc": self.account_desc,
            "account_type": self.account_type,
            "institution_type": self.institution_type,
            "account_status": self.account_status,
            "cached_at": self.cached_at.isoformat(),
        }


@runtime_checkable
class BrokerClient(Protocol):
    """Protocol for broker client to fetch account data."""

    async def get_accounts(self) -> dict: ...
    async def get_account_balance(self, account_id_key: str) -> dict: ...


class AccountSyncer:
    """
    Account syncer with 5-minute TTL cache.

    Features:
    - 5-minute TTL cache for account balances
    - On-demand refresh capability
    - Separate caching for account list and individual balances
    - Thread-safe cache access
    """

    def __init__(
        self,
        broker_client: Optional[BrokerClient] = None,
        db_session_factory: Optional[async_sessionmaker[AsyncSession]] = None,
        cache_ttl: int = CACHE_TTL_SECONDS,
        cache_max_size: int = CACHE_MAX_SIZE,
    ):
        """
        Initialize the account syncer.

        Args:
            broker_client: Client to fetch account data from broker
            db_session_factory: SQLAlchemy async session factory (for future persistence)
            cache_ttl: Cache time-to-live in seconds (default: 300 = 5 minutes)
            cache_max_size: Maximum number of cached accounts (default: 50)
        """
        self._broker_client = broker_client
        self._db_session_factory = db_session_factory

        # Balance cache: account_id_key -> CachedAccountBalance
        self._balance_cache: TTLCache[str, CachedAccountBalance] = TTLCache(
            maxsize=cache_max_size, ttl=cache_ttl
        )

        # Account list cache: single entry with list of accounts
        self._accounts_cache: Optional[tuple[list[CachedAccountInfo], datetime]] = None
        self._accounts_cache_ttl = cache_ttl

        self._cache_ttl = cache_ttl
        self._lock = asyncio.Lock()
        self._is_running = False

    @property
    def is_running(self) -> bool:
        """Whether the syncer is currently running."""
        return self._is_running

    @property
    def broker_client(self) -> Optional[BrokerClient]:
        """Get the broker client."""
        return self._broker_client

    @broker_client.setter
    def broker_client(self, client: BrokerClient) -> None:
        """Set the broker client."""
        self._broker_client = client

    async def start(self) -> None:
        """Start the account syncer."""
        if self._is_running:
            return
        self._is_running = True
        logger.info("AccountSyncer started")

    async def stop(self) -> None:
        """Stop the account syncer."""
        self._is_running = False
        self._balance_cache.clear()
        self._accounts_cache = None
        logger.info("AccountSyncer stopped")

    async def list_accounts(
        self, force_refresh: bool = False
    ) -> list[CachedAccountInfo]:
        """
        Get list of all accounts with caching.

        Args:
            force_refresh: If True, bypass cache and fetch fresh data

        Returns:
            List of CachedAccountInfo objects
        """
        # Check cache first
        if not force_refresh and self._accounts_cache is not None:
            accounts, cached_at = self._accounts_cache
            elapsed = (datetime.utcnow() - cached_at).total_seconds()
            if elapsed < self._accounts_cache_ttl:
                logger.debug(f"Accounts cache hit ({len(accounts)} accounts)")
                return accounts

        # Fetch from broker
        if not self._broker_client:
            logger.warning("No broker client configured for AccountSyncer")
            return []

        try:
            response = await self._broker_client.get_accounts()
            accounts_data = (
                response.get("AccountListResponse", {})
                .get("Accounts", {})
                .get("Account", [])
            )

            if isinstance(accounts_data, dict):
                accounts_data = [accounts_data]

            accounts = []
            for acc in accounts_data:
                account_info = CachedAccountInfo(
                    account_id=acc.get("accountId", ""),
                    account_id_key=acc.get("accountIdKey", ""),
                    account_name=acc.get("accountName", ""),
                    account_desc=acc.get("accountDesc", ""),
                    account_type=acc.get("accountType", ""),
                    institution_type=acc.get("institutionType", ""),
                    account_status=acc.get("accountStatus", ""),
                )
                accounts.append(account_info)

            # Update cache
            self._accounts_cache = (accounts, datetime.utcnow())
            logger.info(f"Retrieved and cached {len(accounts)} accounts")
            return accounts

        except Exception as e:
            logger.error(f"Failed to list accounts: {e}")
            # Return cached data if available
            if self._accounts_cache is not None:
                return self._accounts_cache[0]
            return []

    async def get_balance(
        self, account_id_key: str, force_refresh: bool = False
    ) -> Optional[CachedAccountBalance]:
        """
        Get account balance with caching.

        Args:
            account_id_key: Account identifier key
            force_refresh: If True, bypass cache and fetch fresh data

        Returns:
            CachedAccountBalance object or None if not found
        """
        # Check cache first
        if not force_refresh and account_id_key in self._balance_cache:
            logger.debug(f"Balance cache hit for {account_id_key}")
            return self._balance_cache[account_id_key]

        # Fetch from broker
        if not self._broker_client:
            logger.warning("No broker client configured for AccountSyncer")
            return None

        try:
            response = await self._broker_client.get_account_balance(account_id_key)
            balance_data = response.get("BalanceResponse", {})
            computed = balance_data.get("Computed", {})
            real_time = computed.get("RealTimeValues", {})

            balance = CachedAccountBalance(
                account_id=balance_data.get("accountId", ""),
                account_id_key=account_id_key,
                total_account_value=Decimal(str(real_time.get("totalAccountValue", 0))),
                net_cash=Decimal(str(computed.get("netCash", 0))),
                cash_available_for_investment=Decimal(
                    str(computed.get("cashAvailableForInvestment", 0))
                ),
                cash_available_for_withdrawal=Decimal(
                    str(computed.get("cashAvailableForWithdrawal", 0))
                ),
                unsettled_cash=Decimal(str(computed.get("unsettledCash", 0))),
                margin_buying_power=(
                    Decimal(str(computed.get("marginBuyingPower", 0)))
                    if computed.get("marginBuyingPower")
                    else None
                ),
                day_trading_buying_power=(
                    Decimal(str(computed.get("dtBuyingPower", 0)))
                    if computed.get("dtBuyingPower")
                    else None
                ),
                account_type=balance_data.get("accountType", "CASH"),
            )

            # Update cache
            self._balance_cache[account_id_key] = balance
            logger.info(
                f"Retrieved balance for {account_id_key}: ${balance.total_account_value}"
            )
            return balance

        except Exception as e:
            logger.error(f"Failed to get balance for {account_id_key}: {e}")
            # Return cached data if available
            return self._balance_cache.get(account_id_key)

    async def get_balances(
        self, account_id_keys: list[str], force_refresh: bool = False
    ) -> dict[str, CachedAccountBalance]:
        """
        Get balances for multiple accounts.

        Args:
            account_id_keys: List of account identifier keys
            force_refresh: If True, bypass cache and fetch fresh data

        Returns:
            Dict mapping account_id_key to CachedAccountBalance
        """
        result: dict[str, CachedAccountBalance] = {}
        keys_to_fetch: list[str] = []

        # Check cache first
        if not force_refresh:
            for key in account_id_keys:
                if key in self._balance_cache:
                    result[key] = self._balance_cache[key]
                else:
                    keys_to_fetch.append(key)
        else:
            keys_to_fetch = account_id_keys

        # Fetch missing balances
        for key in keys_to_fetch:
            balance = await self.get_balance(key, force_refresh=True)
            if balance:
                result[key] = balance

        return result

    async def get_primary_balance(
        self, force_refresh: bool = False
    ) -> Optional[CachedAccountBalance]:
        """
        Get the balance for the primary (first) account.

        Args:
            force_refresh: If True, bypass cache and fetch fresh data

        Returns:
            CachedAccountBalance for primary account or None
        """
        accounts = await self.list_accounts(force_refresh=force_refresh)
        if accounts:
            return await self.get_balance(
                accounts[0].account_id_key, force_refresh=force_refresh
            )
        return None

    def invalidate(self, account_id_key: str) -> None:
        """
        Invalidate cached balance for an account.

        Args:
            account_id_key: Account to invalidate
        """
        self._balance_cache.pop(account_id_key, None)

    def invalidate_all(self) -> None:
        """Invalidate all cached balances and account list."""
        self._balance_cache.clear()
        self._accounts_cache = None

    def get_cached(self, account_id_key: str) -> Optional[CachedAccountBalance]:
        """
        Get a balance from cache without fetching.

        Args:
            account_id_key: Account to look up

        Returns:
            Cached balance or None
        """
        return self._balance_cache.get(account_id_key)

    @property
    def cache_info(self) -> dict[str, Any]:
        """Get cache statistics."""
        return {
            "balance_cache_size": len(self._balance_cache),
            "balance_cache_max_size": self._balance_cache.maxsize,
            "balance_cache_ttl": self._cache_ttl,
            "accounts_cached": self._accounts_cache is not None,
        }
