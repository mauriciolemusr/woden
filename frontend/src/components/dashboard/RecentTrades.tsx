'use client';

import React from 'react';
import { usePortfolioStore } from '@/stores/portfolioStore';
import { TerminalPanel } from '@/components/shared/TerminalPanel';
import { TerminalText, PnLText } from '@/components/shared/TerminalText';
import type { Trade } from '@/types/trading';

/**
 * TradeRow - Single trade display in the ticker
 */
function TradeRow({ trade }: { trade: Trade }) {
  const formatTime = (timestamp: string) => {
    const date = new Date(timestamp);
    return date.toLocaleTimeString('en-US', {
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
      hour12: false,
    });
  };

  const isOpen = trade.pnl === 0 && trade.side === 'BUY';

  return (
    <div className="trade-row">
      <TerminalText dim className="time">{formatTime(trade.executedAt)}</TerminalText>
      <TerminalText variant={trade.side === 'BUY' ? 'green' : 'loss'} className="side">
        {trade.side === 'BUY' ? 'BUY ' : 'SOLD'}
      </TerminalText>
      <TerminalText className="symbol">{trade.symbol}</TerminalText>
      <TerminalText className="details">
        {trade.quantity} @ ${trade.price.toFixed(2)}
      </TerminalText>
      {isOpen ? (
        <TerminalText variant="amber" className="pnl">OPEN</TerminalText>
      ) : (
        <span className="pnl">
          <PnLText value={trade.pnl} showSign showPercent percent={trade.pnlPercent} />
        </span>
      )}
      <TerminalText dim className="strategy">{trade.strategy}</TerminalText>
      <style jsx>{`
        .trade-row {
          display: flex;
          gap: 1rem;
          padding: 0.25rem 0;
          font-size: 0.85rem;
          align-items: center;
          border-bottom: 1px solid rgba(51, 51, 51, 0.5);
        }
        .trade-row:last-child {
          border-bottom: none;
        }
        :global(.trade-row .time) {
          min-width: 70px;
          font-variant-numeric: tabular-nums;
        }
        :global(.trade-row .side) {
          min-width: 40px;
        }
        :global(.trade-row .symbol) {
          min-width: 50px;
          font-weight: 500;
        }
        :global(.trade-row .details) {
          min-width: 100px;
          font-variant-numeric: tabular-nums;
        }
        :global(.trade-row .pnl) {
          min-width: 120px;
          font-variant-numeric: tabular-nums;
        }
        :global(.trade-row .strategy) {
          font-size: 0.75rem;
          flex: 1;
          text-align: right;
        }
      `}</style>
    </div>
  );
}

/**
 * RecentTrades - Ticker-style display of recent trade activity
 */
export function RecentTrades() {
  const recentTrades = usePortfolioStore((state) => state.recentTrades);

  return (
    <TerminalPanel title="RECENT TRADES">
      <div className="trades-container">
        {recentTrades.length === 0 ? (
          <div className="no-trades">
            <TerminalText dim>No recent trades</TerminalText>
          </div>
        ) : (
          recentTrades.slice(0, 10).map((trade) => (
            <TradeRow key={trade.id} trade={trade} />
          ))
        )}
      </div>
      <style jsx>{`
        .trades-container {
          max-height: 180px;
          overflow-y: auto;
        }
        .no-trades {
          text-align: center;
          padding: 1rem;
        }
      `}</style>
    </TerminalPanel>
  );
}

export default RecentTrades;
