'use client';

import { useState } from 'react';
import WodenAvatar from '../chat/WodenAvatar';
import { ConfirmationButtons } from './ConfirmationButtons';
import { ConfirmationDialog } from './ConfirmationDialog';

export interface TradeProposal {
  id: string;
  action: string; // 'buy' | 'sell' | 'buy_open' | 'sell_close' | etc.
  ticker: string;
  quantity: number;
  orderType: 'market' | 'limit' | 'stop' | 'stop_limit' | 'trailing_stop';
  limitPrice?: number;
  stopLoss?: number;
  target?: number;
  confidence: number; // 0-1
  reasoning: string;
  status: 'pending' | 'approved' | 'rejected' | 'expired';
  expiresAt?: string;
  // Option-specific fields
  isOption?: boolean;
  callPut?: 'call' | 'put';
  strikePrice?: number;
  expiry?: string;
}

interface TradeProposalCardProps {
  proposal: TradeProposal;
  onApprove: (id: string) => void;
  onReject: (id: string, reason?: string) => void;
}

function ConfidenceBar({ value }: { value: number }) {
  const pct = Math.round(value * 100);
  const segments = 5;
  const filled = Math.round(value * segments);

  return (
    <div className="flex items-center gap-2">
      <div className="flex gap-0.5">
        {Array.from({ length: segments }, (_, i) => (
          <div
            key={i}
            className={`h-2 w-3 rounded-sm transition-colors ${
              i < filled ? 'bg-woden-accent' : 'bg-woden-border'
            }`}
          />
        ))}
      </div>
      <span className="text-xs font-medium text-woden-accent font-tabular">{pct}%</span>
    </div>
  );
}

function StatusBadge({ status }: { status: TradeProposal['status'] }) {
  const styles: Record<TradeProposal['status'], string> = {
    pending: 'text-woden-accent bg-woden-accent/10',
    approved: 'text-woden-profit bg-woden-profit/10',
    rejected: 'text-woden-loss bg-woden-loss/10',
    expired: 'text-woden-muted bg-woden-muted/10',
  };

  const labels: Record<TradeProposal['status'], string> = {
    pending: 'Awaiting',
    approved: 'Approved',
    rejected: 'Rejected',
    expired: 'Expired',
  };

  return (
    <span className={`rounded px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide ${styles[status]}`}>
      {labels[status]}
    </span>
  );
}

function formatPrice(price: number): string {
  return price.toLocaleString('en-US', { style: 'currency', currency: 'USD' });
}

const verbMap: Record<string, string> = {
  buy: 'BUY',
  sell: 'SELL',
  sell_short: 'SHORT',
  buy_to_cover: 'COVER',
  buy_open: 'BUY TO OPEN',
  sell_close: 'SELL TO CLOSE',
  buy_close: 'BUY TO CLOSE',
  sell_open: 'SELL TO OPEN',
};

function buildTitle(proposal: TradeProposal): string {
  const verb = verbMap[proposal.action] ?? proposal.action.toUpperCase();
  if (proposal.isOption && proposal.strikePrice && proposal.callPut) {
    return `${verb} ${proposal.ticker} $${proposal.strikePrice} ${proposal.callPut.toUpperCase()}${proposal.expiry ? ` | ${proposal.expiry}` : ''}`;
  }
  return `${verb} ${proposal.ticker} × ${proposal.quantity}`;
}

export default function TradeProposalCard({ proposal, onApprove, onReject }: TradeProposalCardProps) {
  const [showConfirmDialog, setShowConfirmDialog] = useState(false);
  const isPending = proposal.status === 'pending';
  const isBuy = ['buy', 'buy_open', 'buy_close', 'buy_to_cover'].includes(proposal.action);

  const actionColor = isBuy ? 'text-woden-profit' : 'text-woden-loss';
  const actionBorderColor = isBuy ? 'border-woden-profit/30' : 'border-woden-loss/30';
  const title = buildTitle(proposal);

  return (
    <>
      <div className="group flex gap-2.5 py-2 animate-woden-fadein">
        <WodenAvatar state={isPending ? 'confident' : 'idle'} />
        <div className="min-w-0 flex-1 max-w-[85%]">
          <div className="mb-0.5 flex items-baseline gap-2">
            <span className="text-xs font-semibold text-woden-accent">Woden</span>
            <span className="text-[10px] text-woden-muted">Trade Proposal</span>
          </div>

          <div
            className={`rounded-lg border border-woden-accent/40 bg-woden-surface/70 overflow-hidden transition-shadow ${
              isPending ? 'animate-woden-glow' : ''
            }`}
          >
            {/* Header bar */}
            <div className={`flex items-center justify-between border-b ${actionBorderColor} bg-woden-bg/30 px-3 py-2`}>
              <div className="flex items-center gap-2.5 min-w-0 flex-1">
                <span className={`text-xs font-semibold uppercase tracking-wide shrink-0 ${actionColor}`}>
                  {verbMap[proposal.action] ?? proposal.action.toUpperCase()}
                </span>
                <span className="text-sm font-semibold text-woden-text tracking-tight truncate">{title.replace(/^[A-Z\s]+\s/, '')}</span>
              </div>
              <StatusBadge status={proposal.status} />
            </div>

            {/* Body */}
            <div className="px-3 py-2.5 space-y-2.5">
              {/* Order details grid */}
              <div className="grid grid-cols-2 gap-x-4 gap-y-1.5 text-xs">
                <div className="flex justify-between">
                  <span className="text-woden-muted">Qty</span>
                  <span className="text-woden-text font-medium font-tabular">
                    {proposal.isOption ? `${proposal.quantity} contract${proposal.quantity !== 1 ? 's' : ''}` : proposal.quantity}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-woden-muted">Type</span>
                  <span className="text-woden-text font-medium capitalize">{proposal.orderType}</span>
                </div>
                {proposal.isOption && proposal.strikePrice != null && (
                  <div className="flex justify-between">
                    <span className="text-woden-muted">Strike</span>
                    <span className="text-woden-text font-medium font-tabular">{formatPrice(proposal.strikePrice)}</span>
                  </div>
                )}
                {proposal.isOption && proposal.expiry && (
                  <div className="flex justify-between">
                    <span className="text-woden-muted">Expiry</span>
                    <span className="text-woden-text font-medium font-tabular">{proposal.expiry}</span>
                  </div>
                )}
                {proposal.limitPrice != null && (
                  <div className="flex justify-between">
                    <span className="text-woden-muted">Limit</span>
                    <span className="text-woden-text font-medium font-tabular">{formatPrice(proposal.limitPrice)}</span>
                  </div>
                )}
                {proposal.stopLoss != null && (
                  <div className="flex justify-between">
                    <span className="text-woden-muted">Stop</span>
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

              {/* Confidence */}
              <div className="flex items-center justify-between">
                <span className="text-[10px] text-woden-muted uppercase tracking-wide">Confidence</span>
                <ConfidenceBar value={proposal.confidence} />
              </div>

              {/* Reasoning */}
              <p className="text-xs leading-relaxed text-woden-muted border-t border-woden-border/50 pt-2">
                {proposal.reasoning}
              </p>

              {/* Buttons */}
              {isPending && (
                <ConfirmationButtons
                  proposal={proposal}
                  onApprove={() => setShowConfirmDialog(true)}
                  onReject={onReject}
                />
              )}
            </div>
          </div>
        </div>
      </div>

      {/* Confirmation dialog overlay */}
      {showConfirmDialog && (
        <ConfirmationDialog
          proposal={proposal}
          onConfirm={() => {
            setShowConfirmDialog(false);
            onApprove(proposal.id);
          }}
          onCancel={() => setShowConfirmDialog(false)}
        />
      )}
    </>
  );
}
