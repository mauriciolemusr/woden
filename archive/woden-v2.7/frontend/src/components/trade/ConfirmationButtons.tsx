'use client';

import { useState, useEffect, useCallback } from 'react';
import type { TradeProposal } from './TradeProposalCard';

interface ConfirmationButtonsProps {
  proposal: TradeProposal;
  onApprove: () => void;
  onReject: (id: string, reason?: string) => void;
}

function useCountdown(expiresAt?: string) {
  const [remaining, setRemaining] = useState<number | null>(null);

  useEffect(() => {
    if (!expiresAt) {
      setRemaining(null);
      return;
    }

    function update() {
      const diff = new Date(expiresAt!).getTime() - Date.now();
      setRemaining(diff > 0 ? diff : 0);
    }

    update();
    const interval = setInterval(update, 1000);
    return () => clearInterval(interval);
  }, [expiresAt]);

  return remaining;
}

function formatCountdown(ms: number): string {
  const totalSec = Math.ceil(ms / 1000);
  const min = Math.floor(totalSec / 60);
  const sec = totalSec % 60;
  return min > 0 ? `${min}:${sec.toString().padStart(2, '0')}` : `${sec}s`;
}

export function ConfirmationButtons({ proposal, onApprove, onReject }: ConfirmationButtonsProps) {
  const [showRejectInput, setShowRejectInput] = useState(false);
  const [rejectReason, setRejectReason] = useState('');
  const remaining = useCountdown(proposal.expiresAt);

  const handleReject = useCallback(() => {
    if (showRejectInput) {
      onReject(proposal.id, rejectReason || undefined);
    } else {
      setShowRejectInput(true);
    }
  }, [showRejectInput, rejectReason, proposal.id, onReject]);

  return (
    <div className="space-y-2 border-t border-woden-border/50 pt-2">
      {/* Timer */}
      {remaining != null && remaining > 0 && (
        <div className="flex items-center justify-center gap-1.5 text-[10px] text-woden-muted">
          <svg className="h-3 w-3" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5">
            <circle cx="8" cy="8" r="6.5" />
            <path d="M8 4.5V8l2.5 1.5" strokeLinecap="round" />
          </svg>
          <span className="font-tabular">Expires in {formatCountdown(remaining)}</span>
        </div>
      )}

      {remaining === 0 && (
        <div className="text-center text-[10px] text-woden-muted">Expired</div>
      )}

      {/* Reject reason input */}
      {showRejectInput && (
        <input
          type="text"
          value={rejectReason}
          onChange={(e) => setRejectReason(e.target.value)}
          placeholder="Reason (optional)..."
          onKeyDown={(e) => {
            if (e.key === 'Enter') handleReject();
            if (e.key === 'Escape') setShowRejectInput(false);
          }}
          autoFocus
          className="w-full rounded border border-woden-border bg-woden-bg/50 px-2 py-1 text-xs text-woden-text placeholder:text-woden-muted/50 outline-none focus:border-woden-accent/50"
        />
      )}

      {/* Action buttons */}
      <div className="flex gap-2">
        <button
          onClick={onApprove}
          disabled={remaining === 0}
          className="flex-1 rounded-md bg-woden-profit/15 border border-woden-profit/30 px-3 py-1.5 text-xs font-semibold text-woden-profit transition hover:bg-woden-profit/25 active:scale-[0.98] disabled:opacity-40 disabled:cursor-not-allowed"
        >
          Approve
        </button>
        <button
          onClick={handleReject}
          disabled={remaining === 0}
          className="flex-1 rounded-md bg-woden-loss/15 border border-woden-loss/30 px-3 py-1.5 text-xs font-semibold text-woden-loss transition hover:bg-woden-loss/25 active:scale-[0.98] disabled:opacity-40 disabled:cursor-not-allowed"
        >
          {showRejectInput ? 'Send' : 'Reject'}
        </button>
      </div>
    </div>
  );
}

export default ConfirmationButtons;
