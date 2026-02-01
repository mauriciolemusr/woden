'use client';

import React from 'react';

interface ConfidenceBarProps {
  value: number; // 0-100 or 0-1
  maxValue?: number; // If 1, treats value as percentage
  label?: string;
  showValue?: boolean;
  size?: 'sm' | 'md' | 'lg';
  className?: string;
}

/**
 * ConfidenceBar - Visual confidence/progress indicator
 * Changes color based on value: green (high), amber (medium), red (low)
 */
export function ConfidenceBar({
  value,
  maxValue = 100,
  label,
  showValue = true,
  size = 'md',
  className = '',
}: ConfidenceBarProps) {
  // Normalize value to 0-100
  const normalizedValue = maxValue === 1 ? value * 100 : value;
  const percentage = Math.min(100, Math.max(0, normalizedValue));

  const getColorClass = () => {
    if (percentage >= 70) return 'high';
    if (percentage >= 50) return 'medium';
    return 'low';
  };

  const getSizeClass = () => {
    switch (size) {
      case 'sm':
        return 'h-1';
      case 'lg':
        return 'h-3';
      case 'md':
      default:
        return 'h-2';
    }
  };

  return (
    <div className={`confidence-bar-wrapper ${className}`}>
      {(label || showValue) && (
        <div className="confidence-bar-header">
          {label && <span className="confidence-bar-label">{label}</span>}
          {showValue && (
            <span className={`confidence-bar-value ${getColorClass()}`}>
              {percentage.toFixed(0)}%
            </span>
          )}
        </div>
      )}
      <div className={`confidence-bar ${getSizeClass()}`}>
        <div
          className={`confidence-bar-fill ${getColorClass()}`}
          style={{ width: `${percentage}%` }}
        />
      </div>
      <style jsx>{`
        .confidence-bar-wrapper {
          width: 100%;
        }

        .confidence-bar-header {
          display: flex;
          justify-content: space-between;
          align-items: center;
          margin-bottom: 0.25rem;
        }

        .confidence-bar-label {
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 0.75rem;
          color: var(--text-dim, #666666);
          text-transform: uppercase;
          letter-spacing: 0.05em;
        }

        .confidence-bar-value {
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 0.8125rem;
          font-weight: 600;
        }

        .confidence-bar-value.high {
          color: var(--terminal-green, #00ff41);
        }

        .confidence-bar-value.medium {
          color: var(--terminal-amber, #ffb000);
        }

        .confidence-bar-value.low {
          color: var(--color-loss, #ff3333);
        }

        .confidence-bar {
          width: 100%;
          background-color: var(--bg-secondary, #111111);
          border: 1px solid var(--border-color, #333333);
          overflow: hidden;
        }

        .confidence-bar.h-1 {
          height: 4px;
        }

        .confidence-bar.h-2 {
          height: 8px;
        }

        .confidence-bar.h-3 {
          height: 12px;
        }

        .confidence-bar-fill {
          height: 100%;
          transition: width 0.3s ease;
        }

        .confidence-bar-fill.high {
          background-color: var(--terminal-green, #00ff41);
          box-shadow: 0 0 5px rgba(0, 255, 65, 0.3);
        }

        .confidence-bar-fill.medium {
          background-color: var(--terminal-amber, #ffb000);
          box-shadow: 0 0 5px rgba(255, 176, 0, 0.3);
        }

        .confidence-bar-fill.low {
          background-color: var(--color-loss, #ff3333);
          box-shadow: 0 0 5px rgba(255, 51, 51, 0.3);
        }
      `}</style>
    </div>
  );
}

/**
 * ConfidenceBarGroup - Multiple confidence bars for comparing strategies
 */
export function ConfidenceBarGroup({
  items,
  className = '',
}: {
  items: Array<{ label: string; value: number }>;
  className?: string;
}) {
  return (
    <div className={`confidence-bar-group ${className}`}>
      {items.map((item, index) => (
        <ConfidenceBar
          key={index}
          label={item.label}
          value={item.value}
          size="sm"
        />
      ))}
      <style jsx>{`
        .confidence-bar-group {
          display: flex;
          flex-direction: column;
          gap: 0.75rem;
        }
      `}</style>
    </div>
  );
}

export default ConfidenceBar;
