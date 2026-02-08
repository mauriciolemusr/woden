'use client';

import { useEffect, useRef } from 'react';
import type { TradeProposal } from './TradeProposalCard';

interface ConfirmationDialogProps {
  proposal: TradeProposal;
  onConfirm: () => void;
  onCancel: () => void;
}

function formatPrice(price: number): string {
  return price.toLocaleString('en-US', { style: 'currency', currency: 'USD' });
}

export function ConfirmationDialog({ proposal, onConfirm, onCancel }: ConfirmationDialogProps) {
  const dialogRef = useRef<HTMLDivElement>(null);
  const isBuy = proposal.action === 'buy';

  // Focus trap and escape key
  useEffect(() => {
    function handleKeyDown(e: KeyboardEvent) {
      if (e.key === 'Escape') onCancel();
    }
    document.addEventListener('keydown', handleKeyDown);
    dialogRef.current?.focus();
    return () => document.removeEventListener('keydown', handleKeyDown);
  }, [onCancel]);

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center">
      {/* Backdrop */}
      <div className="absolute inset-0 bg-black/60" onClick={onCancel} />

      {/* Dialog */}
      <div
        ref={dialogRef}
        tabIndex={-1}
        className="relative z-10 w-full max-w-sm mx-4 rounded-lg border border-woden-accent/40 bg-woden-surface shadow-2xl animate-woden-fadein outline-none"
      >
        {/* Header */}
        <div className="border-b border-woden-border px-4 py-3">
          <h3 className="text-sm font-semibold text-woden-text">Confirm Order</h3>
          <p className="text-[10px] text-woden-muted mt-0.5">Review before submitting to broker</p>
        </div>

        {/* Order summary */}
        <div className="px-4 py-3 space-y-2">
          <div className="flex items-center gap-2">
            <span className={`text-xs font-semibold uppercase ${isBuy ? 'text-woden-profit' : 'text-woden-loss'}`}>
              {proposal.action}
            </span>
            <span className="text-base font-semibold text-woden-text">{proposal.ticker}</span>
          </div>

          <div className="space-y-1.5 text-xs">
            <div className="flex justify-between">
              <span className="text-woden-muted">Quantity</span>
              <span className="text-woden-text font-medium font-tabular">{proposal.quantity} shares</span>
            </div>
            <div className="flex justify-between">
              <span className="text-woden-muted">Order Type</span>
              <span className="text-woden-text font-medium capitalize">{proposal.orderType}</span>
            </div>
            {proposal.limitPrice != null && (
              <div className="flex justify-between">
                <span className="text-woden-muted">Limit Price</span>
                <span className="text-woden-text font-medium font-tabular">{formatPrice(proposal.limitPrice)}</span>
              </div>
            )}
            {proposal.stopLoss != null && (
              <div className="flex justify-between">
                <span className="text-woden-muted">Stop Loss</span>
                <span className="text-woden-loss font-medium font-tabular">{formatPrice(proposal.stopLoss)}</span>
              </div>
            )}
            {proposal.target != null && (
              <div className="flex justify-between">
                <span className="text-woden-muted">Target</span>
                <span className="text-woden-profit font-medium font-tabular">{formatPrice(proposal.target)}</span>
              </div>
            )}
          </div>

          {proposal.orderType === 'market' && (
            <p className="text-[10px] text-woden-accent/80 bg-woden-accent/5 rounded px-2 py-1">
              Market orders execute immediately at best available price.
            </p>
          )}
        </div>

        {/* Actions */}
        <div className="flex gap-2 border-t border-woden-border px-4 py-3">
          <button
            onClick={onCancel}
            className="flex-1 rounded-md border border-woden-border px-3 py-1.5 text-xs font-medium text-woden-muted transition hover:text-woden-text hover:border-woden-muted"
          >
            Cancel
          </button>
          <button
            onClick={onConfirm}
            className={`flex-1 rounded-md px-3 py-1.5 text-xs font-semibold transition active:scale-[0.98] ${
              isBuy
                ? 'bg-woden-profit/20 border border-woden-profit/40 text-woden-profit hover:bg-woden-profit/30'
                : 'bg-woden-loss/20 border border-woden-loss/40 text-woden-loss hover:bg-woden-loss/30'
            }`}
          >
            Execute {proposal.action === 'buy' ? 'Buy' : 'Sell'}
          </button>
        </div>
      </div>
    </div>
  );
}

export default ConfirmationDialog;
