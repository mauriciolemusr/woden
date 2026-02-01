'use client';

import React, { useEffect, useState } from 'react';

type SpinnerVariant = 'default' | 'dots' | 'bar' | 'box' | 'arrow';
type SpinnerColor = 'green' | 'amber' | 'white';
type SpinnerSize = 'sm' | 'md' | 'lg';

interface TerminalSpinnerProps {
  variant?: SpinnerVariant;
  color?: SpinnerColor;
  size?: SpinnerSize;
  label?: string;
  speed?: number; // milliseconds per frame
  className?: string;
}

// ASCII spinner character sequences
const SPINNER_FRAMES: Record<SpinnerVariant, string[]> = {
  default: ['|', '/', '-', '\\'],
  dots: ['   ', '.  ', '.. ', '...', '.. ', '.  '],
  bar: ['[    ]', '[=   ]', '[==  ]', '[=== ]', '[====]', '[ ===]', '[  ==]', '[   =]'],
  box: ['[    ]', '[#   ]', '[##  ]', '[### ]', '[####]', '[ ###]', '[  ##]', '[   #]'],
  arrow: ['>', '>>', '>>>', '>>>>', '>>>>>', '>>>>', '>>>', '>>'],
};

/**
 * TerminalSpinner - ASCII loading spinner animation
 * Uses classic terminal spinner characters: |/-\
 */
export function TerminalSpinner({
  variant = 'default',
  color = 'green',
  size = 'md',
  label,
  speed = 100,
  className = '',
}: TerminalSpinnerProps) {
  const [frameIndex, setFrameIndex] = useState(0);
  const frames = SPINNER_FRAMES[variant];

  useEffect(() => {
    const interval = setInterval(() => {
      setFrameIndex((prev) => (prev + 1) % frames.length);
    }, speed);

    return () => clearInterval(interval);
  }, [frames.length, speed]);

  return (
    <div className={`terminal-spinner ${color} ${size} ${className}`}>
      <span className="spinner-char">{frames[frameIndex]}</span>
      {label && <span className="spinner-label">{label}</span>}
      <style jsx>{`
        .terminal-spinner {
          display: inline-flex;
          align-items: center;
          gap: 0.5rem;
          font-family: var(--font-mono, 'Fira Code', monospace);
        }

        .spinner-char {
          font-weight: 600;
          min-width: 1ch;
        }

        .spinner-label {
          color: var(--text-primary, #e0e0e0);
        }

        /* Sizes */
        .terminal-spinner.sm {
          font-size: 0.75rem;
        }

        .terminal-spinner.md {
          font-size: 0.875rem;
        }

        .terminal-spinner.lg {
          font-size: 1rem;
        }

        /* Colors */
        .terminal-spinner.green .spinner-char {
          color: var(--terminal-green, #00ff41);
          text-shadow: 0 0 5px rgba(0, 255, 65, 0.3);
        }

        .terminal-spinner.amber .spinner-char {
          color: var(--terminal-amber, #ffb000);
          text-shadow: 0 0 5px rgba(255, 176, 0, 0.3);
        }

        .terminal-spinner.white .spinner-char {
          color: var(--text-primary, #e0e0e0);
        }
      `}</style>
    </div>
  );
}

/**
 * LoadingBar - Progress bar style loading indicator
 */
export function LoadingBar({
  progress,
  width = 20,
  showPercent = true,
  className = '',
}: {
  progress?: number; // 0-100, undefined for indeterminate
  width?: number;
  showPercent?: boolean;
  className?: string;
}) {
  const [indeterminatePos, setIndeterminatePos] = useState(0);
  const isIndeterminate = progress === undefined;

  useEffect(() => {
    if (!isIndeterminate) return;

    const interval = setInterval(() => {
      setIndeterminatePos((prev) => (prev + 1) % (width + 4));
    }, 100);

    return () => clearInterval(interval);
  }, [isIndeterminate, width]);

  const renderBar = () => {
    if (isIndeterminate) {
      const bar = Array(width).fill(' ');
      const pos = Math.max(0, Math.min(indeterminatePos, width - 3));
      for (let i = 0; i < 3 && pos + i < width; i++) {
        bar[pos + i] = '=';
      }
      return bar.join('');
    }

    const filled = Math.round((progress! / 100) * width);
    const empty = width - filled;
    return '='.repeat(filled) + ' '.repeat(empty);
  };

  return (
    <div className={`loading-bar ${className}`}>
      <span className="bar-container">
        [<span className="bar-fill">{renderBar()}</span>]
      </span>
      {showPercent && !isIndeterminate && (
        <span className="bar-percent">{progress}%</span>
      )}
      <style jsx>{`
        .loading-bar {
          display: inline-flex;
          align-items: center;
          gap: 0.5rem;
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 0.875rem;
        }

        .bar-container {
          color: var(--text-dim, #666666);
        }

        .bar-fill {
          color: var(--terminal-green, #00ff41);
        }

        .bar-percent {
          color: var(--terminal-amber, #ffb000);
          min-width: 4ch;
          text-align: right;
        }
      `}</style>
    </div>
  );
}

/**
 * TypingIndicator - Three dots typing animation
 */
export function TypingIndicator({ className = '' }: { className?: string }) {
  return <TerminalSpinner variant="dots" label="Processing" className={className} />;
}

export default TerminalSpinner;
