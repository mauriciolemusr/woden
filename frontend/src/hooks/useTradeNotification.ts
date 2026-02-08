'use client';

import { useEffect, useRef } from 'react';

const ORIGINAL_TITLE = 'Woden';

/**
 * Manages browser Notification API alerts and tab title changes
 * when a trade proposal is pending.
 */
export function useTradeNotification(pendingCount: number) {
  const titleInterval = useRef<ReturnType<typeof setInterval> | null>(null);

  // Request notification permission on mount
  useEffect(() => {
    if (typeof window !== 'undefined' && 'Notification' in window && Notification.permission === 'default') {
      Notification.requestPermission();
    }
  }, []);

  // Tab title flashing when proposals are pending
  useEffect(() => {
    if (pendingCount > 0) {
      let show = true;
      titleInterval.current = setInterval(() => {
        document.title = show ? `(${pendingCount}) Woden — Trade Proposal` : ORIGINAL_TITLE;
        show = !show;
      }, 1500);
    } else {
      document.title = ORIGINAL_TITLE;
    }

    return () => {
      if (titleInterval.current) clearInterval(titleInterval.current);
      document.title = ORIGINAL_TITLE;
    };
  }, [pendingCount]);
}

/**
 * Fire a browser notification for a new trade proposal.
 * Call this once when the proposal arrives.
 */
export function notifyTradeProposal(ticker: string, action: 'buy' | 'sell') {
  if (typeof window === 'undefined') return;
  if (document.hasFocus()) return;
  if (!('Notification' in window) || Notification.permission !== 'granted') return;

  new Notification('Woden — Trade Proposal', {
    body: `${action.toUpperCase()} ${ticker} — awaiting your confirmation`,
    icon: '/favicon.ico',
    tag: 'woden-trade', // Replaces previous notification
  });
}

export default useTradeNotification;
