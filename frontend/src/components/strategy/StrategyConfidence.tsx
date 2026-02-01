'use client';

import React from 'react';
import { TerminalPanel } from '@/components/shared/TerminalPanel';
import { TerminalText } from '@/components/shared/TerminalText';
import { ConfidenceBar } from '@/components/shared/ConfidenceBar';
import type { Strategy } from '@/stores/strategyStore';

interface StrategyConfidenceProps {
  strategies: Strategy[];
  onSelectStrategy?: (name: string) => void;
  selectedStrategy?: string | null;
}

/**
 * StrategyConfidence - Displays confidence scores for each trading strategy
 * Shows win rate, profit factor, and confidence bar
 */
export function StrategyConfidence({
  strategies,
  onSelectStrategy,
  selectedStrategy,
}: StrategyConfidenceProps) {
  const sortedStrategies = [...strategies].sort((a, b) => b.confidence - a.confidence);

  return (
    <TerminalPanel title="STRATEGY CONFIDENCE">
      <div className="strategy-list">
        {sortedStrategies.length === 0 ? (
          <div className="empty-state">
            <TerminalText dim>No strategy data available</TerminalText>
          </div>
        ) : (
          sortedStrategies.map((strategy) => (
            <div
              key={strategy.name}
              className={`strategy-item ${selectedStrategy === strategy.name ? 'selected' : ''}`}
              onClick={() => onSelectStrategy?.(strategy.name)}
            >
              <div className="strategy-header">
                <span className="strategy-name">{formatStrategyName(strategy.name)}</span>
                <span className="strategy-confidence">{(strategy.confidence * 100).toFixed(0)}%</span>
              </div>

              <ConfidenceBar
                value={strategy.confidence}
                maxValue={1}
                showValue={false}
                size="sm"
              />

              <div className="strategy-stats">
                <div className="stat">
                  <span className="stat-label">Win Rate</span>
                  <span className={`stat-value ${getWinRateColor(strategy.wins / strategy.totalTrades)}`}>
                    {strategy.totalTrades > 0
                      ? `${((strategy.wins / strategy.totalTrades) * 100).toFixed(0)}%`
                      : 'N/A'}
                  </span>
                </div>
                <div className="stat">
                  <span className="stat-label">P/F</span>
                  <span className={`stat-value ${getProfitFactorColor(strategy.profitFactor)}`}>
                    {strategy.profitFactor.toFixed(2)}
                  </span>
                </div>
                <div className="stat">
                  <span className="stat-label">Trades</span>
                  <span className="stat-value">{strategy.totalTrades}</span>
                </div>
                <div className="stat">
                  <span className="stat-label">W/L</span>
                  <span className="stat-value">
                    <span className="win-count">{strategy.wins}</span>
                    <span className="separator">/</span>
                    <span className="loss-count">{strategy.losses}</span>
                  </span>
                </div>
              </div>

              <div className="strategy-pnl">
                <div className="pnl-item">
                  <span className="pnl-label">Avg Win</span>
                  <span className="pnl-value profit">+${strategy.avgWin.toFixed(2)}</span>
                </div>
                <div className="pnl-item">
                  <span className="pnl-label">Avg Loss</span>
                  <span className="pnl-value loss">-${Math.abs(strategy.avgLoss).toFixed(2)}</span>
                </div>
              </div>

              <div className="strategy-updated">
                <TerminalText dim>
                  Updated: {new Date(strategy.lastUpdated).toLocaleDateString()}
                </TerminalText>
              </div>
            </div>
          ))
        )}
      </div>

      <style jsx>{`
        .strategy-list {
          display: flex;
          flex-direction: column;
          gap: 1rem;
        }

        .strategy-item {
          padding: 0.75rem;
          background-color: var(--bg-primary, #0a0a0a);
          border: 1px solid var(--border-color, #333333);
          cursor: pointer;
          transition: all 0.15s ease;
        }

        .strategy-item:hover {
          border-color: var(--terminal-green-dim, #00cc33);
        }

        .strategy-item.selected {
          border-color: var(--terminal-green, #00ff41);
          background-color: rgba(0, 255, 65, 0.05);
        }

        .strategy-header {
          display: flex;
          justify-content: space-between;
          align-items: center;
          margin-bottom: 0.5rem;
        }

        .strategy-name {
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 0.875rem;
          font-weight: 600;
          color: var(--terminal-amber, #ffb000);
          text-transform: uppercase;
        }

        .strategy-confidence {
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 1rem;
          font-weight: 700;
          color: var(--terminal-green, #00ff41);
        }

        .strategy-stats {
          display: grid;
          grid-template-columns: repeat(4, 1fr);
          gap: 0.5rem;
          margin-top: 0.75rem;
          padding-top: 0.75rem;
          border-top: 1px solid var(--border-color, #333333);
        }

        .stat {
          display: flex;
          flex-direction: column;
          align-items: center;
          gap: 0.125rem;
        }

        .stat-label {
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 0.625rem;
          color: var(--text-dim, #666666);
          text-transform: uppercase;
        }

        .stat-value {
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 0.8125rem;
          font-weight: 600;
          color: var(--text-primary, #e0e0e0);
        }

        .stat-value.high {
          color: var(--terminal-green, #00ff41);
        }

        .stat-value.medium {
          color: var(--terminal-amber, #ffb000);
        }

        .stat-value.low {
          color: var(--color-loss, #ff3333);
        }

        .win-count {
          color: var(--terminal-green, #00ff41);
        }

        .loss-count {
          color: var(--color-loss, #ff3333);
        }

        .separator {
          color: var(--text-dim, #666666);
          margin: 0 0.125rem;
        }

        .strategy-pnl {
          display: flex;
          justify-content: space-around;
          margin-top: 0.5rem;
          padding-top: 0.5rem;
          border-top: 1px solid var(--border-color, #333333);
        }

        .pnl-item {
          display: flex;
          flex-direction: column;
          align-items: center;
          gap: 0.125rem;
        }

        .pnl-label {
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 0.625rem;
          color: var(--text-dim, #666666);
          text-transform: uppercase;
        }

        .pnl-value {
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 0.8125rem;
          font-weight: 600;
        }

        .pnl-value.profit {
          color: var(--terminal-green, #00ff41);
        }

        .pnl-value.loss {
          color: var(--color-loss, #ff3333);
        }

        .strategy-updated {
          margin-top: 0.5rem;
          text-align: right;
          font-size: 0.6875rem;
        }

        .empty-state {
          padding: 2rem;
          text-align: center;
        }
      `}</style>
    </TerminalPanel>
  );
}

// Helper functions
function formatStrategyName(name: string): string {
  return name.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());
}

function getWinRateColor(rate: number): string {
  if (isNaN(rate)) return '';
  if (rate >= 0.6) return 'high';
  if (rate >= 0.45) return 'medium';
  return 'low';
}

function getProfitFactorColor(pf: number): string {
  if (pf >= 2.0) return 'high';
  if (pf >= 1.5) return 'medium';
  return 'low';
}

export default StrategyConfidence;
