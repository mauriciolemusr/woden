'use client';

import React, { useMemo } from 'react';
import { usePortfolioStore } from '@/stores/portfolioStore';
import { TerminalPanel } from '@/components/shared/TerminalPanel';
import { TerminalText } from '@/components/shared/TerminalText';
import type { PnLDataPoint } from '@/types/trading';

// ASCII sparkline characters (from low to high)
const SPARKLINE_CHARS = ['▁', '▂', '▃', '▄', '▅', '▆', '▇', '█'];

interface SparklineProps {
  data: number[];
  width?: number;
  showValues?: boolean;
}

/**
 * ASCII-style sparkline chart
 */
function Sparkline({ data, width = 40, showValues = true }: SparklineProps) {
  const sparkline = useMemo((): { char: string; isUp: boolean; value: number }[] => {
    if (data.length === 0) return [];

    // Normalize data to fit within the available characters
    const min = Math.min(...data);
    const max = Math.max(...data);
    const range = max - min || 1;

    // Sample data to fit width
    const step = Math.max(1, Math.floor(data.length / width));
    const sampledData: number[] = [];
    for (let i = 0; i < data.length; i += step) {
      sampledData.push(data[i]);
    }

    // Map to sparkline characters with color indication
    return sampledData.map((value, index) => {
      const normalizedValue = (value - min) / range;
      const charIndex = Math.floor(normalizedValue * (SPARKLINE_CHARS.length - 1));
      const char = SPARKLINE_CHARS[Math.max(0, Math.min(charIndex, SPARKLINE_CHARS.length - 1))];

      // Determine if this is an upward or downward trend
      const prevValue = index > 0 ? sampledData[index - 1] : value;
      const isUp = value >= prevValue;

      return { char, isUp, value };
    });
  }, [data, width]);

  if (data.length === 0 || sparkline.length === 0) {
    return <TerminalText dim>No data available</TerminalText>;
  }

  const firstValue = data[0];
  const lastValue = data[data.length - 1];
  const change = lastValue - firstValue;
  const changePercent = firstValue !== 0 ? (change / Math.abs(firstValue)) * 100 : 0;

  return (
    <div className="sparkline-container">
      <div className="sparkline">
        {sparkline.map((point, i) => (
          <span
            key={i}
            className={`sparkline-char ${point.isUp ? 'up' : 'down'}`}
            title={`$${point.value.toFixed(2)}`}
          >
            {point.char}
          </span>
        ))}
      </div>
      {showValues && (
        <div className="sparkline-values">
          <TerminalText dim className="start-value">
            ${firstValue.toFixed(0)}
          </TerminalText>
          <TerminalText variant={change >= 0 ? 'profit' : 'loss'} className="change">
            {change >= 0 ? '+' : ''}{change.toFixed(2)} ({changePercent >= 0 ? '+' : ''}{changePercent.toFixed(1)}%)
          </TerminalText>
          <TerminalText dim className="end-value">
            ${lastValue.toFixed(0)}
          </TerminalText>
        </div>
      )}
      <style jsx>{`
        .sparkline-container {
          display: flex;
          flex-direction: column;
          gap: 0.5rem;
        }
        .sparkline {
          font-family: var(--font-mono, monospace);
          font-size: 1rem;
          letter-spacing: -2px;
          line-height: 1;
        }
        .sparkline-char.up {
          color: var(--color-profit, #00ff41);
        }
        .sparkline-char.down {
          color: var(--color-loss, #ff3333);
        }
        .sparkline-values {
          display: flex;
          justify-content: space-between;
          align-items: center;
          font-size: 0.75rem;
        }
        :global(.sparkline-values .change) {
          font-weight: 500;
        }
      `}</style>
    </div>
  );
}

/**
 * PnLSparkline - ASCII sparkline chart showing P&L trend
 */
export function PnLSparkline() {
  const pnlHistory = usePortfolioStore((state) => state.pnlHistory);

  // Extract cumulative P&L values for the sparkline
  const cumulativeValues = useMemo(() => {
    return pnlHistory.map((point) => point.cumulative);
  }, [pnlHistory]);

  return (
    <TerminalPanel title="P&L TREND">
      <Sparkline data={cumulativeValues} width={50} />
    </TerminalPanel>
  );
}

export default PnLSparkline;
