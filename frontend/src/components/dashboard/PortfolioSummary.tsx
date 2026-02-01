'use client';

import React from 'react';
import { usePortfolioStore } from '@/stores/portfolioStore';
import { TerminalPanel } from '@/components/shared/TerminalPanel';
import { TerminalText, PnLText } from '@/components/shared/TerminalText';

/**
 * PortfolioSummary - Displays key portfolio metrics
 * Shows total value, day P&L, day P&L %, and open P&L
 */
export function PortfolioSummary() {
  const { totalValue, cash, dayPnL, dayPnLPercent, openPnL } = usePortfolioStore();

  const formatCurrency = (value: number) => {
    return `$${value.toLocaleString('en-US', {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    })}`;
  };

  return (
    <TerminalPanel title="PORTFOLIO SUMMARY">
      <div className="portfolio-summary">
        <div className="portfolio-row">
          <TerminalText dim>Total Value:</TerminalText>
          <TerminalText className="value">{formatCurrency(totalValue)}</TerminalText>
        </div>
        <div className="portfolio-row">
          <TerminalText dim>Cash:</TerminalText>
          <TerminalText className="value">{formatCurrency(cash)}</TerminalText>
        </div>
        <div className="portfolio-row">
          <TerminalText dim>Day P&L:</TerminalText>
          <PnLText value={dayPnL} className="value" />
        </div>
        <div className="portfolio-row">
          <TerminalText dim>Day P&L %:</TerminalText>
          <TerminalText variant={dayPnLPercent >= 0 ? 'profit' : 'loss'} className="value">
            {dayPnLPercent >= 0 ? '+' : ''}{dayPnLPercent.toFixed(2)}%
          </TerminalText>
        </div>
        <div className="portfolio-row">
          <TerminalText dim>Open P&L:</TerminalText>
          <PnLText value={openPnL} className="value" />
        </div>
      </div>
      <style jsx>{`
        .portfolio-summary {
          display: flex;
          flex-direction: column;
          gap: 0.5rem;
        }
        .portfolio-row {
          display: flex;
          justify-content: space-between;
          align-items: center;
        }
        :global(.portfolio-row .value) {
          font-weight: 500;
          font-variant-numeric: tabular-nums;
        }
      `}</style>
    </TerminalPanel>
  );
}

export default PortfolioSummary;
