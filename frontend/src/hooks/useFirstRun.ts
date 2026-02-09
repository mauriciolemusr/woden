'use client';

import { useEffect, useRef } from 'react';
import { useChatStore } from '@/stores/chatStore';

const FIRST_RUN_MESSAGE =
  '[SYSTEM] First conversation. Introduce yourself and ask about the user\'s trading interests.';

const FIRST_RUN_KEY = 'woden_first_run_sent';

/**
 * Triggers Woden's intro when conversation history is empty after initial load.
 * Sends a system-level message via the provided sendMessage callback, which
 * goes through the normal WebSocket → agent → response flow.
 *
 * Uses localStorage so the intro fires at most once, even if the backend is
 * unreachable and history comes back empty on every page load.
 */
export function useFirstRun(sendMessage: (content: string) => void) {
  const historyLoaded = useChatStore((s) => s.historyLoaded);
  const messages = useChatStore((s) => s.messages);
  const triggered = useRef(false);

  useEffect(() => {
    if (!historyLoaded) return;
    if (triggered.current) return;
    if (messages.length > 0) return;
    if (typeof window !== 'undefined' && localStorage.getItem(FIRST_RUN_KEY)) return;

    // Empty history — trigger first-run intro
    triggered.current = true;
    if (typeof window !== 'undefined') {
      localStorage.setItem(FIRST_RUN_KEY, Date.now().toString());
    }
    sendMessage(FIRST_RUN_MESSAGE);
  }, [historyLoaded, messages.length, sendMessage]);
}

export default useFirstRun;
