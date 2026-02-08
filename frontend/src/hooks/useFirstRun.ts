'use client';

import { useEffect, useRef } from 'react';
import { useChatStore } from '@/stores/chatStore';

const FIRST_RUN_MESSAGE =
  '[SYSTEM] First conversation. Introduce yourself and ask about the user\'s trading interests.';

/**
 * Triggers Woden's intro when conversation history is empty after initial load.
 * Sends a system-level message via the provided sendMessage callback, which
 * goes through the normal WebSocket → agent → response flow.
 */
export function useFirstRun(sendMessage: (content: string) => void) {
  const historyLoaded = useChatStore((s) => s.historyLoaded);
  const messages = useChatStore((s) => s.messages);
  const triggered = useRef(false);

  useEffect(() => {
    if (!historyLoaded) return;
    if (triggered.current) return;
    if (messages.length > 0) return;

    // Empty history — trigger first-run intro
    triggered.current = true;
    sendMessage(FIRST_RUN_MESSAGE);
  }, [historyLoaded, messages.length, sendMessage]);
}

export default useFirstRun;
