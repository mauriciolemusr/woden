'use client';

import React, { useState } from 'react';
import { usePortfolioStore } from '@/stores/portfolioStore';
import { TerminalPanel } from '@/components/shared/TerminalPanel';
import { TerminalText, PnLText } from '@/components/shared/TerminalText';
import type { Position } from '@/types/trading';

interface PositionRowProps {
  position: Position;
  isSelected: boolean;
  onSelect: () => void;
}

/**
 * PositionRow - Single position display in the table
 */
function PositionRow({ position, isSelected, onSelect }: PositionRowProps) {
  const formatCurrency = (value: number) => {
    return `$${value.toLocaleString('en-US', {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    })}`;
  };

  return (
    <tr
      className={`position-row ${isSelected ? 'selected' : ''}`}
      onClick={onSelect}
    >
      <td className="symbol">
        <TerminalText variant="amber">{position.symbol}</TerminalText>
      </td>
      <td className="quantity">
        <TerminalText>{position.quantity}</TerminalText>
      </td>
      <td className="entry-price">
        <TerminalText dim>{formatCurrency(position.entryPrice)}</TerminalText>
      </td>
      <td className="current-price">
        <TerminalText>{formatCurrency(position.currentPrice)}</TerminalText>
      </td>
      <td className="market-value">
        <TerminalText>{formatCurrency(position.marketValue)}</TerminalText>
      </td>
      <td className="pnl">
        <PnLText value={position.pnl} showSign showPercent percent={position.pnlPercent} />
      </td>
      <td className="day-pnl">
        <PnLText value={position.dayPnl} showSign showPercent percent={position.dayPnlPercent} />
      </td>
      <td className="stop-loss">
        <TerminalText variant={position.stopLoss ? 'warning' : 'dim'}>
          {position.stopLoss ? formatCurrency(position.stopLoss) : '—'}
        </TerminalText>
      </td>
      <td className="strategy">
        <TerminalText dim>{position.strategy}</TerminalText>
      </td>
      <style jsx>{`
        .position-row {
          cursor: pointer;
          transition: background-color 0.1s ease;
        }
        .position-row:hover {
          background-color: rgba(0, 255, 65, 0.05);
        }
        .position-row.selected {
          background-color: rgba(0, 255, 65, 0.1);
          border-left: 2px solid var(--terminal-green, #00ff41);
        }
        td {
          padding: 0.5rem 0.75rem;
          border-bottom: 1px solid rgba(51, 51, 51, 0.5);
          font-variant-numeric: tabular-nums;
        }
        .symbol {
          font-weight: 600;
        }
        .quantity, .entry-price, .current-price, .market-value {
          text-align: right;
        }
        .pnl, .day-pnl {
          text-align: right;
        }
        .stop-loss {
          text-align: right;
        }
        .strategy {
          font-size: 0.75rem;
        }
      `}</style>
    </tr>
  );
}

interface PositionsTableProps {
  onSelectPosition?: (position: Position | null) => void;
}

/**
 * PositionsTable - Table displaying all open positions
 */
export function PositionsTable({ onSelectPosition }: PositionsTableProps) {
  const positions = usePortfolioStore((state) => state.positions);
  const [selectedId, setSelectedId] = useState<string | null>(null);

  const handleSelect = (position: Position) => {
    const newSelectedId = selectedId === position.id ? null : position.id;
    setSelectedId(newSelectedId);
    onSelectPosition?.(newSelectedId ? position : null);
  };

  // Calculate totals
  const totalMarketValue = positions.reduce((sum, p) => sum + p.marketValue, 0);
  const totalPnl = positions.reduce((sum, p) => sum + p.pnl, 0);
  const totalDayPnl = positions.reduce((sum, p) => sum + p.dayPnl, 0);

  return (
    <TerminalPanel title={`OPEN POSITIONS (${positions.length})`} noPadding>
      <div className="table-container">
        {positions.length === 0 ? (
          <div className="no-positions">
            <TerminalText dim>No open positions</TerminalText>
          </div>
        ) : (
          <table className="positions-table">
            <thead>
              <tr>
                <th>Symbol</th>
                <th>Qty</th>
                <th>Entry</th>
                <th>Current</th>
                <th>Mkt Value</th>
                <th>P&L</th>
                <th>Day P&L</th>
                <th>Stop</th>
                <th>Strategy</th>
              </tr>
            </thead>
            <tbody>
              {positions.map((position) => (
                <PositionRow
                  key={position.id}
                  position={position}
                  isSelected={selectedId === position.id}
                  onSelect={() => handleSelect(position)}
                />
              ))}
            </tbody>
            <tfoot>
              <tr className="totals-row">
                <td colSpan={4}>
                  <TerminalText variant="amber">TOTALS</TerminalText>
                </td>
                <td className="total-value">
                  <TerminalText>
                    ${totalMarketValue.toLocaleString('en-US', { minimumFractionDigits: 2 })}
                  </TerminalText>
                </td>
                <td className="total-pnl">
                  <PnLText value={totalPnl} showSign />
                </td>
                <td className="total-day-pnl">
                  <PnLText value={totalDayPnl} showSign />
                </td>
                <td colSpan={2}></td>
              </tr>
            </tfoot>
          </table>
        )}
      </div>
      <style jsx>{`
        .table-container {
          overflow-x: auto;
        }
        .no-positions {
          text-align: center;
          padding: 2rem;
        }
        .positions-table {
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
        }
        th:nth-child(2), th:nth-child(3), th:nth-child(4),
        th:nth-child(5), th:nth-child(6), th:nth-child(7), th:nth-child(8) {
          text-align: right;
        }
        .totals-row td {
          padding: 0.75rem;
          border-top: 1px solid var(--terminal-green, #00ff41);
          background-color: rgba(0, 255, 65, 0.05);
        }
        .total-value, .total-pnl, .total-day-pnl {
          text-align: right;
          font-weight: 600;
        }
      `}</style>
    </TerminalPanel>
  );
}

export default PositionsTable;
