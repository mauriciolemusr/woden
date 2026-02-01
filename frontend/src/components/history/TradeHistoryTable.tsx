'use client';

import React, { useState, useMemo } from 'react';
import { TerminalPanel } from '@/components/shared/TerminalPanel';
import { TerminalText, PnLText } from '@/components/shared/TerminalText';
import type { Trade, HistoryFilter, OrderSide } from '@/types/trading';

interface TradeHistoryTableProps {
  trades: Trade[];
  onFilterChange?: (filter: HistoryFilter) => void;
  filter?: HistoryFilter;
}

/**
 * FilterBar - Filter controls for trade history
 */
function FilterBar({
  filter,
  onFilterChange,
  strategies,
}: {
  filter: HistoryFilter;
  onFilterChange: (filter: HistoryFilter) => void;
  strategies: string[];
}) {
  return (
    <div className="filter-bar">
      <div className="filter-group">
        <label className="filter-label">Symbol:</label>
        <input
          type="text"
          className="filter-input"
          placeholder="AAPL..."
          value={filter.symbol || ''}
          onChange={(e) => onFilterChange({ ...filter, symbol: e.target.value || undefined })}
        />
      </div>

      <div className="filter-group">
        <label className="filter-label">Side:</label>
        <select
          className="filter-select"
          value={filter.side || ''}
          onChange={(e) => onFilterChange({ ...filter, side: (e.target.value as OrderSide) || undefined })}
        >
          <option value="">All</option>
          <option value="BUY">BUY</option>
          <option value="SELL">SELL</option>
        </select>
      </div>

      <div className="filter-group">
        <label className="filter-label">Strategy:</label>
        <select
          className="filter-select"
          value={filter.strategy || ''}
          onChange={(e) => onFilterChange({ ...filter, strategy: e.target.value || undefined })}
        >
          <option value="">All</option>
          {strategies.map((s) => (
            <option key={s} value={s}>{s}</option>
          ))}
        </select>
      </div>

      <div className="filter-group">
        <label className="filter-label">From:</label>
        <input
          type="date"
          className="filter-input"
          value={filter.dateFrom || ''}
          onChange={(e) => onFilterChange({ ...filter, dateFrom: e.target.value || undefined })}
        />
      </div>

      <div className="filter-group">
        <label className="filter-label">To:</label>
        <input
          type="date"
          className="filter-input"
          value={filter.dateTo || ''}
          onChange={(e) => onFilterChange({ ...filter, dateTo: e.target.value || undefined })}
        />
      </div>

      <button
        className="filter-clear"
        onClick={() => onFilterChange({})}
      >
        Clear
      </button>

      <style jsx>{`
        .filter-bar {
          display: flex;
          flex-wrap: wrap;
          gap: 1rem;
          padding: 0.75rem;
          border-bottom: 1px solid var(--border-color, #333333);
          background-color: rgba(0, 0, 0, 0.2);
        }
        .filter-group {
          display: flex;
          align-items: center;
          gap: 0.5rem;
        }
        .filter-label {
          color: var(--text-dim, #666666);
          font-size: 0.75rem;
          text-transform: uppercase;
        }
        .filter-input, .filter-select {
          background-color: var(--bg-tertiary, #1a1a1a);
          border: 1px solid var(--border-color, #333333);
          color: var(--text-primary, #e0e0e0);
          font-family: var(--font-mono, monospace);
          font-size: 0.8rem;
          padding: 0.25rem 0.5rem;
        }
        .filter-input {
          width: 80px;
        }
        .filter-input[type="date"] {
          width: 120px;
        }
        .filter-select {
          min-width: 80px;
        }
        .filter-input:focus, .filter-select:focus {
          outline: none;
          border-color: var(--terminal-green, #00ff41);
        }
        .filter-clear {
          background-color: transparent;
          border: 1px solid var(--border-color, #333333);
          color: var(--text-dim, #666666);
          font-family: var(--font-mono, monospace);
          font-size: 0.75rem;
          padding: 0.25rem 0.75rem;
          cursor: pointer;
          transition: all 0.15s ease;
        }
        .filter-clear:hover {
          border-color: var(--color-loss, #ff3333);
          color: var(--color-loss, #ff3333);
        }
      `}</style>
    </div>
  );
}

/**
 * TradeHistoryTable - Table displaying historical trades with filtering
 */
export function TradeHistoryTable({ trades, onFilterChange, filter = {} }: TradeHistoryTableProps) {
  const [localFilter, setLocalFilter] = useState<HistoryFilter>(filter);

  // Get unique strategies for filter dropdown
  const strategies = useMemo(() => {
    return Array.from(new Set(trades.map((t) => t.strategy))).sort();
  }, [trades]);

  // Apply filters
  const filteredTrades = useMemo(() => {
    return trades.filter((trade) => {
      if (localFilter.symbol && !trade.symbol.toLowerCase().includes(localFilter.symbol.toLowerCase())) {
        return false;
      }
      if (localFilter.side && trade.side !== localFilter.side) {
        return false;
      }
      if (localFilter.strategy && trade.strategy !== localFilter.strategy) {
        return false;
      }
      if (localFilter.dateFrom) {
        const tradeDate = new Date(trade.executedAt).toISOString().split('T')[0];
        if (tradeDate < localFilter.dateFrom) return false;
      }
      if (localFilter.dateTo) {
        const tradeDate = new Date(trade.executedAt).toISOString().split('T')[0];
        if (tradeDate > localFilter.dateTo) return false;
      }
      if (localFilter.minPnl !== undefined && trade.pnl < localFilter.minPnl) {
        return false;
      }
      if (localFilter.maxPnl !== undefined && trade.pnl > localFilter.maxPnl) {
        return false;
      }
      return true;
    });
  }, [trades, localFilter]);

  const handleFilterChange = (newFilter: HistoryFilter) => {
    setLocalFilter(newFilter);
    onFilterChange?.(newFilter);
  };

  const formatDate = (timestamp: string) => {
    const date = new Date(timestamp);
    return date.toLocaleDateString('en-US', {
      month: 'short',
      day: 'numeric',
      year: '2-digit',
    });
  };

  const formatTime = (timestamp: string) => {
    const date = new Date(timestamp);
    return date.toLocaleTimeString('en-US', {
      hour: '2-digit',
      minute: '2-digit',
      hour12: false,
    });
  };

  return (
    <TerminalPanel title={`TRADE HISTORY (${filteredTrades.length})`} noPadding>
      <FilterBar
        filter={localFilter}
        onFilterChange={handleFilterChange}
        strategies={strategies}
      />
      <div className="table-container">
        {filteredTrades.length === 0 ? (
          <div className="no-trades">
            <TerminalText dim>No trades match the current filter</TerminalText>
          </div>
        ) : (
          <table className="history-table">
            <thead>
              <tr>
                <th>Date</th>
                <th>Time</th>
                <th>Side</th>
                <th>Symbol</th>
                <th>Qty</th>
                <th>Price</th>
                <th>P&L</th>
                <th>Strategy</th>
              </tr>
            </thead>
            <tbody>
              {filteredTrades.map((trade) => (
                <tr key={trade.id} className="trade-row">
                  <td className="date">
                    <TerminalText dim>{formatDate(trade.executedAt)}</TerminalText>
                  </td>
                  <td className="time">
                    <TerminalText dim>{formatTime(trade.executedAt)}</TerminalText>
                  </td>
                  <td className="side">
                    <TerminalText variant={trade.side === 'BUY' ? 'green' : 'loss'}>
                      {trade.side}
                    </TerminalText>
                  </td>
                  <td className="symbol">
                    <TerminalText variant="amber">{trade.symbol}</TerminalText>
                  </td>
                  <td className="quantity">
                    <TerminalText>{trade.quantity}</TerminalText>
                  </td>
                  <td className="price">
                    <TerminalText>${trade.price.toFixed(2)}</TerminalText>
                  </td>
                  <td className="pnl">
                    <PnLText value={trade.pnl} showSign showPercent percent={trade.pnlPercent} />
                  </td>
                  <td className="strategy">
                    <TerminalText dim>{trade.strategy}</TerminalText>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
      <style jsx>{`
        .table-container {
          overflow: auto;
          max-height: calc(100vh - 300px);
        }
        .no-trades {
          text-align: center;
          padding: 2rem;
        }
        .history-table {
          width: 100%;
          border-collapse: collapse;
          font-family: var(--font-mono, monospace);
          font-size: 0.85rem;
        }
        th {
          text-align: left;
          padding: 0.5rem 0.75rem;
          border-bottom: 1px solid var(--border-color, #333333);
          color: var(--terminal-amber, #ffb000);
          font-weight: 600;
          font-size: 0.75rem;
          text-transform: uppercase;
          letter-spacing: 0.05em;
          position: sticky;
          top: 0;
          background-color: var(--bg-secondary, #111111);
        }
        th:nth-child(5), th:nth-child(6), th:nth-child(7) {
          text-align: right;
        }
        .trade-row {
          transition: background-color 0.1s ease;
        }
        .trade-row:hover {
          background-color: rgba(0, 255, 65, 0.05);
        }
        .trade-row td {
          padding: 0.5rem 0.75rem;
          border-bottom: 1px solid rgba(51, 51, 51, 0.5);
          font-variant-numeric: tabular-nums;
        }
        .symbol {
          font-weight: 600;
        }
        .quantity, .price, .pnl {
          text-align: right;
        }
        .strategy {
          font-size: 0.75rem;
        }
      `}</style>
    </TerminalPanel>
  );
}

export default TradeHistoryTable;
