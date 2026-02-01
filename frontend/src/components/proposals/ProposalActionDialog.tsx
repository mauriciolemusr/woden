'use client';

/**
 * ProposalActionDialog - Confirmation dialog for proposal actions
 *
 * Shows when user presses 'y' to confirm or 'n' to reject a proposal.
 * Uses keyboard shortcuts: y/Enter to confirm action, Esc to cancel.
 */

import React, { useEffect, useCallback, useState } from 'react';

interface ProposalActionDialogProps {
  type: 'confirm' | 'reject';
  proposalId: string;
  symbol: string;
  side: 'BUY' | 'SELL';
  quantity: number;
  price?: number;
  isOpen: boolean;
  isLoading?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}

export function ProposalActionDialog({
  type,
  proposalId,
  symbol,
  side,
  quantity,
  price,
  isOpen,
  isLoading = false,
  onConfirm,
  onCancel,
}: ProposalActionDialogProps) {
  const [rejectReason, setRejectReason] = useState('');

  // Handle keyboard shortcuts within the dialog
  useEffect(() => {
    if (!isOpen) return;

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        onCancel();
      } else if (event.key === 'Enter' || (event.key === 'y' && type === 'confirm')) {
        event.preventDefault();
        onConfirm();
      }
    };

    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [isOpen, onConfirm, onCancel, type]);

  if (!isOpen) return null;

  const isConfirm = type === 'confirm';
  const title = isConfirm ? 'CONFIRM TRADE' : 'REJECT PROPOSAL';
  const actionColor = isConfirm ? 'var(--terminal-green, #00ff41)' : 'var(--color-loss, #ff3333)';
  const actionText = isConfirm ? 'EXECUTE' : 'REJECT';

  return (
    <div className="dialog-overlay">
      <div className="dialog-container">
        {/* Header */}
        <div className="dialog-header" style={{ borderColor: actionColor }}>
          <span className="dialog-title" style={{ color: actionColor }}>
            {title}
          </span>
          <span className="dialog-close" onClick={onCancel}>
            [ESC]
          </span>
        </div>

        {/* Content */}
        <div className="dialog-content">
          <div className="trade-summary">
            <div className="trade-row">
              <span className="trade-label">Action:</span>
              <span className={`trade-value ${side === 'BUY' ? 'text-green' : 'text-red'}`}>
                {side}
              </span>
            </div>
            <div className="trade-row">
              <span className="trade-label">Symbol:</span>
              <span className="trade-value">{symbol}</span>
            </div>
            <div className="trade-row">
              <span className="trade-label">Quantity:</span>
              <span className="trade-value">{quantity}</span>
            </div>
            {price && (
              <div className="trade-row">
                <span className="trade-label">Price:</span>
                <span className="trade-value">${price.toFixed(2)}</span>
              </div>
            )}
            <div className="trade-row">
              <span className="trade-label">ID:</span>
              <span className="trade-value trade-id">{proposalId.slice(0, 8)}...</span>
            </div>
          </div>

          {!isConfirm && (
            <div className="reject-reason">
              <label className="reject-label">Reason (optional):</label>
              <input
                type="text"
                className="reject-input"
                value={rejectReason}
                onChange={(e) => setRejectReason(e.target.value)}
                placeholder="Enter rejection reason..."
                autoFocus
              />
            </div>
          )}
        </div>

        {/* Footer */}
        <div className="dialog-footer">
          <button
            className="dialog-button cancel-button"
            onClick={onCancel}
            disabled={isLoading}
          >
            [ESC] Cancel
          </button>
          <button
            className="dialog-button action-button"
            style={{ borderColor: actionColor, color: actionColor }}
            onClick={onConfirm}
            disabled={isLoading}
          >
            {isLoading ? 'Processing...' : `[${isConfirm ? 'Y' : 'ENTER'}] ${actionText}`}
          </button>
        </div>
      </div>

      <style jsx>{`
        .dialog-overlay {
          position: fixed;
          top: 0;
          left: 0;
          right: 0;
          bottom: 0;
          background-color: rgba(0, 0, 0, 0.8);
          display: flex;
          align-items: center;
          justify-content: center;
          z-index: 1000;
          animation: fadeIn 0.15s ease;
        }

        @keyframes fadeIn {
          from { opacity: 0; }
          to { opacity: 1; }
        }

        .dialog-container {
          background-color: var(--bg-primary, #0a0a0a);
          border: 2px solid var(--border-color, #333333);
          min-width: 400px;
          max-width: 500px;
          font-family: var(--font-mono, 'Fira Code', monospace);
        }

        .dialog-header {
          display: flex;
          justify-content: space-between;
          align-items: center;
          padding: 0.75rem 1rem;
          border-bottom: 2px solid;
          background-color: var(--bg-secondary, #111111);
        }

        .dialog-title {
          font-weight: 700;
          font-size: 0.875rem;
          letter-spacing: 0.05em;
        }

        .dialog-close {
          color: var(--text-primary, #e0e0e0);
          opacity: 0.7;
          cursor: pointer;
          font-size: 0.75rem;
        }

        .dialog-close:hover {
          opacity: 1;
        }

        .dialog-content {
          padding: 1.25rem 1rem;
        }

        .trade-summary {
          display: flex;
          flex-direction: column;
          gap: 0.5rem;
        }

        .trade-row {
          display: flex;
          justify-content: space-between;
          align-items: center;
        }

        .trade-label {
          color: var(--text-primary, #e0e0e0);
          opacity: 0.7;
          font-size: 0.875rem;
        }

        .trade-value {
          color: var(--text-primary, #e0e0e0);
          font-weight: 600;
          font-size: 0.875rem;
        }

        .trade-id {
          font-family: monospace;
          opacity: 0.7;
        }

        .text-green {
          color: var(--terminal-green, #00ff41);
        }

        .text-red {
          color: var(--color-loss, #ff3333);
        }

        .reject-reason {
          margin-top: 1rem;
          padding-top: 1rem;
          border-top: 1px solid var(--border-color, #333333);
        }

        .reject-label {
          display: block;
          color: var(--text-primary, #e0e0e0);
          opacity: 0.7;
          font-size: 0.75rem;
          margin-bottom: 0.5rem;
        }

        .reject-input {
          width: 100%;
          background-color: var(--bg-secondary, #111111);
          border: 1px solid var(--border-color, #333333);
          color: var(--text-primary, #e0e0e0);
          padding: 0.5rem;
          font-family: inherit;
          font-size: 0.875rem;
        }

        .reject-input:focus {
          outline: none;
          border-color: var(--terminal-amber, #ffb000);
        }

        .dialog-footer {
          display: flex;
          justify-content: flex-end;
          gap: 0.75rem;
          padding: 0.75rem 1rem;
          border-top: 1px solid var(--border-color, #333333);
          background-color: var(--bg-secondary, #111111);
        }

        .dialog-button {
          background: transparent;
          border: 1px solid var(--border-color, #333333);
          color: var(--text-primary, #e0e0e0);
          padding: 0.5rem 1rem;
          font-family: inherit;
          font-size: 0.75rem;
          cursor: pointer;
          transition: all 0.15s ease;
        }

        .dialog-button:hover:not(:disabled) {
          background-color: rgba(255, 255, 255, 0.05);
        }

        .dialog-button:disabled {
          opacity: 0.5;
          cursor: not-allowed;
        }

        .action-button {
          font-weight: 600;
        }

        .action-button:hover:not(:disabled) {
          background-color: rgba(0, 255, 65, 0.1);
        }
      `}</style>
    </div>
  );
}

export default ProposalActionDialog;
