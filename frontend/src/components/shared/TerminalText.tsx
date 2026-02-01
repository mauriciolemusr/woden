'use client';

import React from 'react';

export type TextVariant = 'default' | 'green' | 'amber' | 'profit' | 'loss' | 'warning' | 'dim';

interface TerminalTextProps {
  children: React.ReactNode;
  variant?: TextVariant;
  dim?: boolean;
  bold?: boolean;
  className?: string;
  as?: 'span' | 'p' | 'div' | 'h1' | 'h2' | 'h3' | 'label';
}

/**
 * TerminalText - Styled text component for terminal UI
 * Supports different color variants matching the terminal theme
 */
export function TerminalText({
  children,
  variant = 'default',
  dim = false,
  bold = false,
  className = '',
  as: Component = 'span',
}: TerminalTextProps) {
  const getVariantClasses = () => {
    if (dim) return 'text-terminal-text-dim';

    switch (variant) {
      case 'green':
        return 'text-terminal-green';
      case 'amber':
        return 'text-terminal-amber';
      case 'profit':
        return 'text-terminal-profit';
      case 'loss':
        return 'text-terminal-loss';
      case 'warning':
        return 'text-terminal-warning';
      case 'dim':
        return 'text-terminal-text-dim';
      case 'default':
      default:
        return 'text-terminal-text';
    }
  };

  return (
    <Component
      className={`
        font-mono
        ${getVariantClasses()}
        ${bold ? 'font-bold' : ''}
        ${className}
      `.trim()}
    >
      {children}
    </Component>
  );
}

/**
 * TerminalLabel - Label text with amber color
 */
export function TerminalLabel({
  children,
  className = '',
}: {
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <span className={`font-mono text-terminal-amber font-medium ${className}`}>
      {children}
    </span>
  );
}

/**
 * TerminalValue - Value text with default color
 */
export function TerminalValue({
  children,
  variant = 'default',
  className = '',
}: {
  children: React.ReactNode;
  variant?: TextVariant;
  className?: string;
}) {
  return (
    <TerminalText variant={variant} className={className}>
      {children}
    </TerminalText>
  );
}

/**
 * PnLText - Specialized component for displaying P&L values
 * Automatically colors based on positive/negative value
 */
export function PnLText({
  value,
  showSign = true,
  showPercent = false,
  percent,
  className = '',
}: {
  value: number;
  showSign?: boolean;
  showPercent?: boolean;
  percent?: number;
  className?: string;
}) {
  const isPositive = value >= 0;
  const variant = isPositive ? 'profit' : 'loss';
  const sign = showSign && isPositive ? '+' : '';
  const formattedValue = `${sign}$${Math.abs(value).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

  let percentStr = '';
  if (showPercent && percent !== undefined) {
    const percentSign = percent >= 0 ? '+' : '';
    percentStr = ` (${percentSign}${percent.toFixed(2)}%)`;
  }

  return (
    <TerminalText variant={variant} className={className}>
      {formattedValue}{percentStr}
    </TerminalText>
  );
}

export default TerminalText;
