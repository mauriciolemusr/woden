'use client';

import React from 'react';
import type { Proposal } from '@/types/trading';
import { TerminalCard } from '@/components/shared/TerminalPanel';
import { TerminalText, PnLText } from '@/components/shared/TerminalText';
import { ConfidenceBar } from '@/components/shared/ConfidenceBar';
import { CountdownTimer } from '@/components/shared/CountdownTimer';

interface ProposalCardProps {
  proposal: Proposal;
  isSelected?: boolean;
  onSelect?: (proposal: Proposal) => void;
  onConfirm?: (proposal: Proposal) => void;
  onReject?: (proposal: Proposal) => void;
  compact?: boolean;
}

/**
 * ProposalCard - Displays a trade proposal with key details
 * Shows symbol, side, quantity, price, confidence, and countdown timer
 */
export function ProposalCard({
  proposal,
  isSelected = false,
  onSelect,
  onConfirm,
  onReject,
  compact = false,
}: ProposalCardProps) {
  const {
    symbol,
    side,
    quantity,
    limitPrice,
    confidence,
    expiresAt,
    status,
    stopLoss,
    takeProfit,
  } = proposal;

  const isActive = status === 'PROPOSED' || status === 'PENDING_CONFIRMATION';
  const sideColor = side === 'BUY' ? 'var(--terminal-green)' : 'var(--color-loss)';

  return (
    <TerminalCard
      isSelected={isSelected}
      isActive={isActive}
      onClick={() => onSelect?.(proposal)}
      className="proposal-card"
    >
      <div className="proposal-header">
        <div className="proposal-action">
          <span className="proposal-side" style={{ color: sideColor }}>
            {side}
          </span>
          <span className="proposal-symbol">{symbol}</span>
          <span className="proposal-quantity">{quantity}</span>
          {limitPrice && (
            <span className="proposal-price">@ ${limitPrice.toFixed(2)}</span>
          )}
        </div>
        <div className="proposal-countdown">
          <CountdownTimer
            expiresAt={expiresAt}
            warningThreshold={120}
            criticalThreshold={30}
          />
        </div>
      </div>

      {!compact && (
        <>
          <div className="proposal-confidence">
            <ConfidenceBar value={confidence} maxValue={1} showValue size="sm" />
          </div>

          <div className="proposal-risk">
            <div className="risk-item">
              <TerminalText dim>SL:</TerminalText>
              <TerminalText variant="loss">${stopLoss.toFixed(2)}</TerminalText>
            </div>
            {takeProfit.length > 0 && (
              <div className="risk-item">
                <TerminalText dim>TP:</TerminalText>
                <TerminalText variant="profit">
                  ${takeProfit[0].toFixed(2)}
                  {takeProfit.length > 1 && ` (+${takeProfit.length - 1})`}
                </TerminalText>
              </div>
            )}
          </div>

          <div className="proposal-thesis">
            <TerminalText dim className="thesis-label">Thesis: </TerminalText>
            <TerminalText className="thesis-text">
              {proposal.reasoning.thesis.length > 80
                ? `${proposal.reasoning.thesis.substring(0, 80)}...`
                : proposal.reasoning.thesis}
            </TerminalText>
          </div>
        </>
      )}

      {isActive && (
        <div className="proposal-actions">
          <button
            className="action-button confirm"
            onClick={(e) => {
              e.stopPropagation();
              onConfirm?.(proposal);
            }}
          >
            <span className="action-key">[Y]</span> Confirm
          </button>
          <button
            className="action-button reject"
            onClick={(e) => {
              e.stopPropagation();
              onReject?.(proposal);
            }}
          >
            <span className="action-key">[N]</span> Reject
          </button>
        </div>
      )}

      <style jsx>{`
        .proposal-card {
          cursor: pointer;
        }

        .proposal-header {
          display: flex;
          justify-content: space-between;
          align-items: flex-start;
          margin-bottom: 0.75rem;
        }

        .proposal-action {
          display: flex;
          align-items: baseline;
          gap: 0.5rem;
          font-family: var(--font-mono, 'Fira Code', monospace);
        }

        .proposal-side {
          font-weight: 700;
          font-size: 0.9375rem;
        }

        .proposal-symbol {
          color: var(--text-primary, #e0e0e0);
          font-weight: 600;
          font-size: 1rem;
        }

        .proposal-quantity {
          color: var(--terminal-amber, #ffb000);
          font-size: 0.9375rem;
        }

        .proposal-price {
          color: var(--text-primary, #e0e0e0);
          font-size: 0.875rem;
        }

        .proposal-confidence {
          margin-bottom: 0.75rem;
        }

        .proposal-risk {
          display: flex;
          gap: 1.5rem;
          margin-bottom: 0.75rem;
          font-size: 0.8125rem;
        }

        .risk-item {
          display: flex;
          gap: 0.25rem;
        }

        .proposal-thesis {
          margin-bottom: 0.75rem;
          font-size: 0.8125rem;
          line-height: 1.4;
        }

        :global(.thesis-label) {
          white-space: nowrap;
        }

        :global(.thesis-text) {
          opacity: 0.8;
        }

        .proposal-actions {
          display: flex;
          gap: 0.75rem;
          padding-top: 0.5rem;
          border-top: 1px solid var(--border-color, #333333);
        }

        .action-button {
          flex: 1;
          display: flex;
          align-items: center;
          justify-content: center;
          gap: 0.25rem;
          padding: 0.375rem 0.75rem;
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 0.75rem;
          font-weight: 600;
          text-transform: uppercase;
          border: 1px solid;
          background: transparent;
          cursor: pointer;
          transition: all 0.15s ease;
        }

        .action-button.confirm {
          border-color: var(--terminal-green, #00ff41);
          color: var(--terminal-green, #00ff41);
        }

        .action-button.confirm:hover {
          background-color: var(--terminal-green, #00ff41);
          color: var(--bg-primary, #0a0a0a);
        }

        .action-button.reject {
          border-color: var(--color-loss, #ff3333);
          color: var(--color-loss, #ff3333);
        }

        .action-button.reject:hover {
          background-color: var(--color-loss, #ff3333);
          color: var(--bg-primary, #0a0a0a);
        }

        .action-key {
          opacity: 0.7;
        }
      `}</style>
    </TerminalCard>
  );
}

export default ProposalCard;
