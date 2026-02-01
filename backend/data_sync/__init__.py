"""
Woden Trading Assistant - Data Sync Service

Unified data synchronization layer for caching, persistence, and real-time updates.
Coordinates quotes, accounts, positions, and orders with TTL caching and DB write-through.
"""

from backend.data_sync.service import DataSyncService

__all__ = ["DataSyncService"]
