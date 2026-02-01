/**
 * useProposalActions - Keyboard shortcuts for proposal confirm/reject
 *
 * Integrates with the keyboard navigation system to provide
 * y/n shortcuts for confirming and rejecting proposals.
 */

import { useEffect, useCallback, useState } from 'react';
import { useKeyboardNavContext } from './KeyboardNavProvider';

interface Proposal {
  id: string;
  symbol: string;
  side: 'BUY' | 'SELL';
  quantity: number;
  price?: number;
  confidence: number;
  expiresAt: string;
}

interface UseProposalActionsOptions {
  proposal: Proposal | null;
  onConfirm?: (proposalId: string) => void | Promise<void>;
  onReject?: (proposalId: string, reason?: string) => void | Promise<void>;
  enabled?: boolean;
}

interface UseProposalActionsReturn {
  confirm: () => Promise<void>;
  reject: (reason?: string) => Promise<void>;
  isConfirming: boolean;
  isRejecting: boolean;
  showConfirmDialog: boolean;
  showRejectDialog: boolean;
  setShowConfirmDialog: (show: boolean) => void;
  setShowRejectDialog: (show: boolean) => void;
}

export function useProposalActions({
  proposal,
  onConfirm,
  onReject,
  enabled = true,
}: UseProposalActionsOptions): UseProposalActionsReturn {
  const keyboardNav = useKeyboardNavContext();
  const [isConfirming, setIsConfirming] = useState(false);
  const [isRejecting, setIsRejecting] = useState(false);
  const [showConfirmDialog, setShowConfirmDialog] = useState(false);
  const [showRejectDialog, setShowRejectDialog] = useState(false);

  const confirm = useCallback(async () => {
    if (!proposal || isConfirming || isRejecting) return;

    try {
      setIsConfirming(true);
      await onConfirm?.(proposal.id);
      setShowConfirmDialog(false);
    } finally {
      setIsConfirming(false);
    }
  }, [proposal, onConfirm, isConfirming, isRejecting]);

  const reject = useCallback(async (reason?: string) => {
    if (!proposal || isConfirming || isRejecting) return;

    try {
      setIsRejecting(true);
      await onReject?.(proposal.id, reason);
      setShowRejectDialog(false);
    } finally {
      setIsRejecting(false);
    }
  }, [proposal, onReject, isConfirming, isRejecting]);

  // Register handlers with keyboard navigation
  useEffect(() => {
    if (!enabled || !proposal) return;

    keyboardNav.registerHandlers({
      onConfirm: () => {
        // Show confirmation dialog first
        setShowConfirmDialog(true);
      },
      onReject: () => {
        // Show rejection dialog first
        setShowRejectDialog(true);
      },
      onEscape: () => {
        setShowConfirmDialog(false);
        setShowRejectDialog(false);
      },
    });

    return () => {
      keyboardNav.unregisterHandlers();
    };
  }, [enabled, proposal, keyboardNav]);

  return {
    confirm,
    reject,
    isConfirming,
    isRejecting,
    showConfirmDialog,
    showRejectDialog,
    setShowConfirmDialog,
    setShowRejectDialog,
  };
}

export default useProposalActions;
