'use client';

import React, { useMemo } from 'react';
import { TerminalPanel } from '@/components/shared/TerminalPanel';
import { TerminalText } from '@/components/shared/TerminalText';
import type { Trade, PnLDataPoint } from '@/types/trading';

// ASCII chart characters
const CHART_CHARS = {
  up: '╱',
  down: '╲',
  horizontal: '─',
  vertical: '│',
  corner: {
    topLeft: '┌',
    topRight: '┐',
    bottomLeft: '└',
    bottomRight: '┘',
  },
  cross: '┼',
  peak: '╭',
  trough: '╯',
};

// Block characters for filled chart
const BLOCK_CHARS = ['▁', '▂', '▃', '▄', '▅', '▆', '▇', '█'];

interface CumulativePnLChartProps {
  trades: Trade[];
  height?: number;
  showLabels?: boolean;
}

/**
 * CumulativePnLChart - ASCII-style cumulative P&L chart
 */
export function CumulativePnLChart({
  trades,
  height = 8,
  showLabels = true,
}: CumulativePnLChartProps) {
  // Calculate cumulative P&L data
  const chartData = useMemo<PnLDataPoint[]>(() => {
    if (trades.length === 0) return [];

    // Sort trades by date
    const sortedTrades = [...trades].sort(
      (a, b) => new Date(a.executedAt).getTime() - new Date(b.executedAt).getTime()
    );

    // Calculate cumulative P&L
    let cumulative = 0;
    return sortedTrades.map((trade) => {
      cumulative += trade.pnl;
      return {
        date: trade.executedAt,
        pnl: trade.pnl,
        cumulative,
      };
    });
  }, [trades]);

  // Generate ASCII chart
  const chart = useMemo(() => {
    if (chartData.length === 0) {
      return { lines: [], minValue: 0, maxValue: 0 };
    }

    const values = chartData.map((d) => d.cumulative);
    const minValue = Math.min(0, ...values);
    const maxValue = Math.max(0, ...values);
    const range = maxValue - minValue || 1;

    // Determine chart width (max 60 characters for the data portion)
    const chartWidth = Math.min(60, chartData.length);
    const step = Math.max(1, Math.floor(chartData.length / chartWidth));

    // Sample data points
    const sampledData: number[] = [];
    for (let i = 0; i < chartData.length; i += step) {
      sampledData.push(chartData[i].cumulative);
    }

    // Generate chart lines (top to bottom)
    const lines: string[] = [];

    for (let row = height - 1; row >= 0; row--) {
      const rowValue = minValue + (range * (row + 1)) / height;
      const prevRowValue = minValue + (range * row) / height;
      let line = '';

      for (let col = 0; col < sampledData.length; col++) {
        const value = sampledData[col];
        const isAboveZero = value >= 0;

        if (value >= prevRowValue && value < rowValue) {
          // Value is in this row - draw the bar top
          const charIndex = Math.floor(
            ((value - prevRowValue) / (rowValue - prevRowValue)) * (BLOCK_CHARS.length - 1)
          );
          line += BLOCK_CHARS[Math.max(0, Math.min(charIndex, BLOCK_CHARS.length - 1))];
        } else if (value >= rowValue) {
          // Value is above this row - draw full block
          line += '█';
        } else {
          // Value is below this row
          line += ' ';
        }
      }

      lines.push(line);
    }

    return { lines, minValue, maxValue };
  }, [chartData, height]);

  if (chartData.length === 0) {
    return (
      <TerminalPanel title="CUMULATIVE P&L">
        <div className="no-data">
          <TerminalText dim>No trade data available</TerminalText>
        </div>
        <style jsx>{`
          .no-data {
            text-align: center;
            padding: 2rem;
          }
        `}</style>
      </TerminalPanel>
    );
  }

  const currentPnL = chartData[chartData.length - 1]?.cumulative || 0;
  const isPositive = currentPnL >= 0;

  return (
    <TerminalPanel title="CUMULATIVE P&L">
      <div className="chart-container">
        {/* Y-axis labels */}
        {showLabels && (
          <div className="y-axis">
            <span className="y-label max">
              ${chart.maxValue >= 0 ? '+' : ''}{chart.maxValue.toFixed(0)}
            </span>
            <span className="y-label zero">$0</span>
            <span className="y-label min">
              ${chart.minValue.toFixed(0)}
            </span>
          </div>
        )}

        {/* Chart area */}
        <div className="chart-area">
          <pre className={`chart ${isPositive ? 'positive' : 'negative'}`}>
            {chart.lines.join('\n')}
          </pre>
        </div>
      </div>

      {/* Summary */}
      <div className="chart-summary">
        <div className="summary-item">
          <TerminalText dim>Current:</TerminalText>
          <TerminalText variant={isPositive ? 'profit' : 'loss'}>
            {isPositive ? '+' : ''}${currentPnL.toLocaleString('en-US', { minimumFractionDigits: 2 })}
          </TerminalText>
        </div>
        <div className="summary-item">
          <TerminalText dim>Trades:</TerminalText>
          <TerminalText>{chartData.length}</TerminalText>
        </div>
        <div className="summary-item">
          <TerminalText dim>High:</TerminalText>
          <TerminalText variant="profit">
            +${chart.maxValue.toLocaleString('en-US', { minimumFractionDigits: 2 })}
          </TerminalText>
        </div>
        <div className="summary-item">
          <TerminalText dim>Low:</TerminalText>
          <TerminalText variant={chart.minValue < 0 ? 'loss' : 'dim'}>
            ${chart.minValue.toLocaleString('en-US', { minimumFractionDigits: 2 })}
          </TerminalText>
        </div>
      </div>

      <style jsx>{`
        .chart-container {
          display: flex;
          gap: 0.5rem;
        }
        .y-axis {
          display: flex;
          flex-direction: column;
          justify-content: space-between;
          font-size: 0.65rem;
          color: var(--text-dim, #666666);
          min-width: 50px;
          text-align: right;
          padding-right: 0.5rem;
          border-right: 1px solid var(--border-color, #333333);
        }
        .y-label {
          font-family: var(--font-mono, monospace);
          font-variant-numeric: tabular-nums;
        }
        .chart-area {
          flex: 1;
          overflow-x: auto;
        }
        .chart {
          font-family: var(--font-mono, monospace);
          font-size: 0.85rem;
          line-height: 1;
          letter-spacing: 0px;
          margin: 0;
          white-space: pre;
        }
        .chart.positive {
          color: var(--color-profit, #00ff41);
        }
        .chart.negative {
          color: var(--color-loss, #ff3333);
        }
        .chart-summary {
          display: flex;
          justify-content: space-between;
          margin-top: 1rem;
          padding-top: 0.75rem;
          border-top: 1px solid var(--border-color, #333333);
        }
        .summary-item {
          display: flex;
          flex-direction: column;
          align-items: center;
          gap: 0.25rem;
          font-size: 0.8rem;
        }
      `}</style>
    </TerminalPanel>
  );
}

export default CumulativePnLChart;
