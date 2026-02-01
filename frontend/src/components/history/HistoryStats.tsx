'use client';

import React, { useMemo } from 'react';
import { TerminalPanel } from '@/components/shared/TerminalPanel';
import { TerminalText, PnLText } from '@/components/shared/TerminalText';
import type { Trade, HistoryStats } from '@/types/trading';

interface HistoryStatsProps {
  trades: Trade[];
}

/**
 * StatRow - Single statistic display
 */
function StatRow({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="stat-row">
      <TerminalText dim className="stat-label">{label}</TerminalText>
      <span className="stat-value">{children}</span>
      <style jsx>{`
        .stat-row {
          display: flex;
          justify-content: space-between;
          align-items: center;
          padding: 0.25rem 0;
        }
        :global(.stat-label) {
          font-size: 0.8rem;
        }
        .stat-value {
          font-weight: 500;
          font-variant-numeric: tabular-nums;
        }
      `}</style>
    </div>
  );
}

/**
 * HistoryStatsPanel - Statistics summary for trade history
 */
export function HistoryStatsPanel({ trades }: HistoryStatsProps) {
  const stats = useMemo<HistoryStats>(() => {
    if (trades.length === 0) {
      return {
        totalTrades: 0,
        winRate: 0,
        totalPnl: 0,
        avgWin: 0,
        avgLoss: 0,
        profitFactor: 0,
        maxWin: 0,
        maxLoss: 0,
        avgHoldingPeriod: '—',
      };
    }

    const wins = trades.filter((t) => t.pnl > 0);
    const losses = trades.filter((t) => t.pnl < 0);

    const totalWin = wins.reduce((sum, t) => sum + t.pnl, 0);
    const totalLoss = Math.abs(losses.reduce((sum, t) => sum + t.pnl, 0));

    return {
      totalTrades: trades.length,
      winRate: trades.length > 0 ? (wins.length / trades.length) * 100 : 0,
      totalPnl: trades.reduce((sum, t) => sum + t.pnl, 0),
      avgWin: wins.length > 0 ? totalWin / wins.length : 0,
      avgLoss: losses.length > 0 ? -totalLoss / losses.length : 0,
      profitFactor: totalLoss > 0 ? totalWin / totalLoss : totalWin > 0 ? Infinity : 0,
      maxWin: wins.length > 0 ? Math.max(...wins.map((t) => t.pnl)) : 0,
      maxLoss: losses.length > 0 ? Math.min(...losses.map((t) => t.pnl)) : 0,
      avgHoldingPeriod: '—', // Would need position data to calculate
    };
  }, [trades]);

  const formatCurrency = (value: number) => {
    const sign = value >= 0 ? '+' : '';
    return `${sign}$${Math.abs(value).toLocaleString('en-US', {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    })}`;
  };

  return (
    <TerminalPanel title="STATISTICS">
      <div className="stats-container">
        <StatRow label="Total Trades">
          <TerminalText>{stats.totalTrades}</TerminalText>
        </StatRow>

        <StatRow label="Win Rate">
          <TerminalText variant={stats.winRate >= 50 ? 'profit' : 'loss'}>
            {stats.winRate.toFixed(1)}%
          </TerminalText>
        </StatRow>

        <div className="stat-divider" />

        <StatRow label="Total P&L">
          <PnLText value={stats.totalPnl} showSign />
        </StatRow>

        <StatRow label="Avg Win">
          <TerminalText variant="profit">{formatCurrency(stats.avgWin)}</TerminalText>
        </StatRow>

        <StatRow label="Avg Loss">
          <TerminalText variant="loss">{formatCurrency(stats.avgLoss)}</TerminalText>
        </StatRow>

        <div className="stat-divider" />

        <StatRow label="Profit Factor">
          <TerminalText variant={stats.profitFactor >= 1.5 ? 'profit' : stats.profitFactor >= 1 ? 'amber' : 'loss'}>
            {stats.profitFactor === Infinity ? '∞' : stats.profitFactor.toFixed(2)}
          </TerminalText>
        </StatRow>

        <StatRow label="Max Win">
          <TerminalText variant="profit">{formatCurrency(stats.maxWin)}</TerminalText>
        </StatRow>

        <StatRow label="Max Loss">
          <TerminalText variant="loss">{formatCurrency(stats.maxLoss)}</TerminalText>
        </StatRow>

        <div className="stat-divider" />

        <StatRow label="Avg Hold Time">
          <TerminalText dim>{stats.avgHoldingPeriod}</TerminalText>
        </StatRow>
      </div>
      <style jsx>{`
        .stats-container {
          display: flex;
          flex-direction: column;
        }
        .stat-divider {
          border-top: 1px solid var(--border-color, #333333);
          margin: 0.5rem 0;
        }
      `}</style>
    </TerminalPanel>
  );
}

export default HistoryStatsPanel;
