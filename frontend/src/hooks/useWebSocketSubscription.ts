'use client';

import { useEffect, useRef, useCallback } from 'react';
import type { WSMessage } from '@/types/websocket';

type MessageType = WSMessage['type'];
type MessageCallback<T extends WSMessage = WSMessage> = (message: T) => void;

interface UseWebSocketSubscriptionOptions<T extends WSMessage> {
  /** The message type to subscribe to */
  messageType: MessageType;
  /** Callback function when a matching message is received */
  callback: MessageCallback<T>;
  /** Whether the subscription is enabled (default: true) */
  enabled?: boolean;
}

/**
 * Helper hook for subscribing to specific WebSocket message types.
 * Automatically cleans up on unmount.
 *
 * @example
 * ```tsx
 * // Subscribe to portfolio updates
 * useWebSocketSubscription({
 *   messageType: 'portfolio.update',
 *   callback: (message) => {
 *     console.log('Portfolio updated:', message.data);
 *   },
 * });
 *
 * // Conditionally subscribe
 * useWebSocketSubscription({
 *   messageType: 'proposal.created',
 *   callback: handleNewProposal,
 *   enabled: isProposalsPageActive,
 * });
 * ```
 */
export function useWebSocketSubscription<T extends WSMessage>(
  options: UseWebSocketSubscriptionOptions<T>,
  lastMessage: WSMessage | null
): void {
  const { messageType, callback, enabled = true } = options;

  // Store callback in ref to avoid re-subscribing on every render
  const callbackRef = useRef(callback);
  callbackRef.current = callback;

  useEffect(() => {
    if (!enabled || !lastMessage) return;

    if (lastMessage.type === messageType) {
      callbackRef.current(lastMessage as T);
    }
  }, [lastMessage, messageType, enabled]);
}

/**
 * Creates a message handler that filters by message type.
 * Useful when you want to handle multiple message types in a single component.
 *
 * @example
 * ```tsx
 * const handleMessage = useCallback((message: WSMessage) => {
 *   createMessageHandler('portfolio.update', (msg) => {
 *     setPortfolio(msg.data);
 *   })(message);
 *
 *   createMessageHandler('position.update', (msg) => {
 *     updatePosition(msg.data);
 *   })(message);
 * }, []);
 *
 * const { lastMessage } = useWebSocket({ onMessage: handleMessage });
 * ```
 */
export function createMessageHandler<T extends WSMessage>(
  messageType: MessageType,
  callback: MessageCallback<T>
): (message: WSMessage) => void {
  return (message: WSMessage) => {
    if (message.type === messageType) {
      callback(message as T);
    }
  };
}

/**
 * Hook that returns a typed message handler for a specific message type.
 * The handler only executes the callback when the message type matches.
 *
 * @example
 * ```tsx
 * const handlePortfolioUpdate = useMessageHandler<PortfolioUpdate>(
 *   'portfolio.update',
 *   (message) => {
 *     setPortfolio(message.data);
 *   }
 * );
 *
 * useEffect(() => {
 *   if (lastMessage) handlePortfolioUpdate(lastMessage);
 * }, [lastMessage, handlePortfolioUpdate]);
 * ```
 */
export function useMessageHandler<T extends WSMessage>(
  messageType: MessageType,
  callback: MessageCallback<T>
): (message: WSMessage) => void {
  const callbackRef = useRef(callback);
  callbackRef.current = callback;

  return useCallback(
    (message: WSMessage) => {
      if (message.type === messageType) {
        callbackRef.current(message as T);
      }
    },
    [messageType]
  );
}

export default useWebSocketSubscription;
