'use client';

import React from 'react';
import type { Proposal } from '@/types/trading';
import { TerminalPanel } from '@/components/shared/TerminalPanel';
import { TerminalText } from '@/components/shared/TerminalText';
import { ConfidenceBar } from '@/components/shared/ConfidenceBar';
import { CountdownTimer } from '@/components/shared/CountdownTimer';
import { ConfirmButton, RejectButton } from '@/components/shared/TerminalButton';

interface ProposalDetailProps {
  proposal: Proposal;
  onConfirm?: () => void;
  onReject?: () => void;
  onClose?: () => void;
}

/**
 * ProposalDetail - Full detail view of a trade proposal
 * Shows complete reasoning, catalysts, risks, and action buttons
 */
export function ProposalDetail({
  proposal,
  onConfirm,
  onReject,
  onClose,
}: ProposalDetailProps) {
  const {
    symbol,
    side,
    orderType,
    quantity,
    limitPrice,
    stopPrice,
    confidence,
    reasoning,
    stopLoss,
    takeProfit,
    expiresAt,
    status,
    createdAt,
  } = proposal;

  const isActive = status === 'PROPOSED' || status === 'PENDING_CONFIRMATION';
  const sideColor = side === 'BUY' ? 'var(--terminal-green)' : 'var(--color-loss)';

  return (
    <div className="proposal-detail">
      {/* Header */}
      <div className="detail-header">
        <div className="header-left">
          <div className="trade-summary">
            <span className="trade-side" style={{ color: sideColor }}>
              {side}
            </span>
            <span className="trade-symbol">{symbol}</span>
            <span className="trade-quantity">{quantity} shares</span>
          </div>
          <div className="trade-type">
            <TerminalText dim>{orderType}</TerminalText>
            {limitPrice && (
              <TerminalText> @ ${limitPrice.toFixed(2)}</TerminalText>
            )}
            {stopPrice && (
              <TerminalText dim> (stop: ${stopPrice.toFixed(2)})</TerminalText>
            )}
          </div>
        </div>
        <div className="header-right">
          {isActive && (
            <CountdownTimer
              expiresAt={expiresAt}
              showProgress
              warningThreshold={120}
              criticalThreshold={30}
            />
          )}
          {!isActive && (
            <span className={`status-badge ${status.toLowerCase()}`}>
              {status}
            </span>
          )}
        </div>
      </div>

      {/* Confidence */}
      <TerminalPanel title="CONFIDENCE">
        <ConfidenceBar value={confidence} maxValue={1} showValue size="lg" />
      </TerminalPanel>

      {/* Reasoning */}
      <TerminalPanel title="ANALYSIS">
        <div className="reasoning-section">
          <div className="reasoning-block">
            <h4 className="reasoning-label">Thesis</h4>
            <p className="reasoning-text">{reasoning.thesis}</p>
          </div>

          <div className="reasoning-block">
            <h4 className="reasoning-label">Catalysts</h4>
            <ul className="reasoning-list catalysts">
              {reasoning.catalysts.map((catalyst, index) => (
                <li key={index}>
                  <span className="list-bullet">▸</span>
                  {catalyst}
                </li>
              ))}
            </ul>
          </div>

          <div className="reasoning-block">
            <h4 className="reasoning-label">Risks</h4>
            <ul className="reasoning-list risks">
              {reasoning.risks.map((risk, index) => (
                <li key={index}>
                  <span className="list-bullet">⚠</span>
                  {risk}
                </li>
              ))}
            </ul>
          </div>
        </div>
      </TerminalPanel>

      {/* Risk Management */}
      <TerminalPanel title="RISK MANAGEMENT">
        <div className="risk-grid">
          <div className="risk-row">
            <TerminalText dim>Stop Loss:</TerminalText>
            <TerminalText variant="loss">${stopLoss.toFixed(2)}</TerminalText>
          </div>
          <div className="risk-row">
            <TerminalText dim>Take Profit Target(s):</TerminalText>
            <div className="tp-targets">
              {takeProfit.map((tp, index) => (
                <TerminalText key={index} variant="profit">
                  ${tp.toFixed(2)}
                  {index < takeProfit.length - 1 ? ', ' : ''}
                </TerminalText>
              ))}
            </div>
          </div>
          <div className="risk-row">
            <TerminalText dim>Risk/Reward:</TerminalText>
            <TerminalText variant="amber">
              {takeProfit.length > 0 && limitPrice
                ? `1:${((takeProfit[0] - limitPrice) / (limitPrice - stopLoss)).toFixed(1)}`
                : 'N/A'}
            </TerminalText>
          </div>
        </div>
      </TerminalPanel>

      {/* Metadata */}
      <div className="detail-metadata">
        <TerminalText dim>Created: </TerminalText>
        <TerminalText>{new Date(createdAt).toLocaleString()}</TerminalText>
        <span className="metadata-separator">|</span>
        <TerminalText dim>ID: </TerminalText>
        <TerminalText dim>{proposal.id.substring(0, 8)}...</TerminalText>
      </div>

      {/* Action Buttons */}
      {isActive && (
        <div className="detail-actions">
          <ConfirmButton onClick={onConfirm} size="lg">
            Confirm Trade
          </ConfirmButton>
          <RejectButton onClick={onReject} size="lg">
            Reject
          </RejectButton>
        </div>
      )}

      <style jsx>{`
        .proposal-detail {
          display: flex;
          flex-direction: column;
          gap: 1rem;
        }

        .detail-header {
          display: flex;
          justify-content: space-between;
          align-items: flex-start;
          padding: 1rem;
          background-color: var(--bg-secondary, #111111);
          border: 1px solid var(--border-color, #333333);
        }

        .trade-summary {
          display: flex;
          align-items: baseline;
          gap: 0.75rem;
          margin-bottom: 0.25rem;
        }

        .trade-side {
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 1.25rem;
          font-weight: 700;
        }

        .trade-symbol {
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 1.25rem;
          font-weight: 600;
          color: var(--text-primary, #e0e0e0);
        }

        .trade-quantity {
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 1rem;
          color: var(--terminal-amber, #ffb000);
        }

        .trade-type {
          font-size: 0.875rem;
        }

        .header-right {
          text-align: right;
        }

        .status-badge {
          display: inline-block;
          padding: 0.25rem 0.5rem;
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 0.75rem;
          font-weight: 600;
          text-transform: uppercase;
          border: 1px solid;
        }

        .status-badge.confirmed {
          border-color: var(--terminal-green, #00ff41);
          color: var(--terminal-green, #00ff41);
        }

        .status-badge.rejected,
        .status-badge.expired {
          border-color: var(--color-loss, #ff3333);
          color: var(--color-loss, #ff3333);
        }

        .status-badge.filled {
          border-color: var(--terminal-amber, #ffb000);
          color: var(--terminal-amber, #ffb000);
        }

        .reasoning-section {
          display: flex;
          flex-direction: column;
          gap: 1rem;
        }

        .reasoning-block {
          margin-bottom: 0.5rem;
        }

        .reasoning-label {
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 0.75rem;
          font-weight: 600;
          color: var(--terminal-amber, #ffb000);
          text-transform: uppercase;
          letter-spacing: 0.05em;
          margin: 0 0 0.5rem 0;
        }

        .reasoning-text {
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 0.875rem;
          color: var(--text-primary, #e0e0e0);
          line-height: 1.6;
          margin: 0;
        }

        .reasoning-list {
          list-style: none;
          padding: 0;
          margin: 0;
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 0.875rem;
        }

        .reasoning-list li {
          display: flex;
          gap: 0.5rem;
          margin-bottom: 0.25rem;
          color: var(--text-primary, #e0e0e0);
        }

        .reasoning-list.catalysts .list-bullet {
          color: var(--terminal-green, #00ff41);
        }

        .reasoning-list.risks .list-bullet {
          color: var(--terminal-amber, #ffb000);
        }

        .risk-grid {
          display: flex;
          flex-direction: column;
          gap: 0.5rem;
        }

        .risk-row {
          display: flex;
          justify-content: space-between;
          align-items: center;
        }

        .tp-targets {
          display: flex;
          gap: 0.25rem;
        }

        .detail-metadata {
          display: flex;
          align-items: center;
          gap: 0.5rem;
          padding: 0.5rem 0;
          font-size: 0.75rem;
        }

        .metadata-separator {
          color: var(--border-color, #333333);
          margin: 0 0.25rem;
        }

        .detail-actions {
          display: flex;
          gap: 1rem;
          padding-top: 1rem;
          border-top: 1px solid var(--border-color, #333333);
        }

        .detail-actions :global(button) {
          flex: 1;
        }
      `}</style>
    </div>
  );
}

export default ProposalDetail;
