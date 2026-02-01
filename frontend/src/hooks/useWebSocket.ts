'use client';

import { useEffect, useRef, useCallback, useState } from 'react';
import type { WSMessage, WSOutgoingMessage } from '@/types/websocket';

/**
 * Connection state for WebSocket
 */
export type ConnectionState = 'connected' | 'disconnected' | 'reconnecting';

interface UseWebSocketOptions {
  url?: string;
  onMessage?: (message: WSMessage) => void;
  onConnect?: () => void;
  onDisconnect?: () => void;
  onError?: (error: Event) => void;
  autoReconnect?: boolean;
  reconnectInterval?: number;
  maxReconnectAttempts?: number;
}

interface UseWebSocketReturn {
  /** Whether the WebSocket is currently connected */
  connected: boolean;
  /** Whether the WebSocket is attempting to reconnect */
  reconnecting: boolean;
  /** Current connection state */
  connectionState: ConnectionState;
  /** Send a message to the backend */
  send: (message: WSOutgoingMessage) => void;
  /** Subscribe to specific channels */
  subscribe: (channels: string[]) => void;
  /** Unsubscribe from channels */
  unsubscribe: (channels: string[]) => void;
  /** Manually trigger a reconnection */
  reconnect: () => void;
  /** Manually disconnect */
  disconnect: () => void;
  /** Last received message */
  lastMessage: WSMessage | null;
  /** Legacy alias for connected */
  isConnected: boolean;
}

const DEFAULT_URL = process.env.NEXT_PUBLIC_WS_URL || 'ws://localhost:8765/ws';
const DEFAULT_RECONNECT_INTERVAL = 3000;
const DEFAULT_MAX_RECONNECT_ATTEMPTS = 10;

export function useWebSocket(options: UseWebSocketOptions = {}): UseWebSocketReturn {
  const {
    url = DEFAULT_URL,
    onMessage,
    onConnect,
    onDisconnect,
    onError,
    autoReconnect = true,
    reconnectInterval = DEFAULT_RECONNECT_INTERVAL,
    maxReconnectAttempts = DEFAULT_MAX_RECONNECT_ATTEMPTS,
  } = options;

  const wsRef = useRef<WebSocket | null>(null);
  const reconnectAttempts = useRef(0);
  const reconnectTimeout = useRef<NodeJS.Timeout | null>(null);
  const [connectionState, setConnectionState] = useState<ConnectionState>('disconnected');
  const [lastMessage, setLastMessage] = useState<WSMessage | null>(null);

  // Derived states
  const connected = connectionState === 'connected';
  const reconnecting = connectionState === 'reconnecting';

  const connect = useCallback(() => {
    if (wsRef.current?.readyState === WebSocket.OPEN) return;

    try {
      const ws = new WebSocket(url);
      wsRef.current = ws;

      ws.onopen = () => {
        setConnectionState('connected');
        reconnectAttempts.current = 0;
        onConnect?.();
      };

      ws.onclose = () => {
        wsRef.current = null;
        onDisconnect?.();

        // Auto reconnect with exponential backoff
        if (autoReconnect && reconnectAttempts.current < maxReconnectAttempts) {
          setConnectionState('reconnecting');
          const delay = reconnectInterval * Math.pow(1.5, reconnectAttempts.current);
          reconnectAttempts.current++;
          reconnectTimeout.current = setTimeout(connect, delay);
        } else {
          setConnectionState('disconnected');
        }
      };

      ws.onerror = (error) => {
        onError?.(error);
      };

      ws.onmessage = (event) => {
        try {
          const message = JSON.parse(event.data) as WSMessage;
          setLastMessage(message);
          onMessage?.(message);
        } catch (e) {
          console.error('Failed to parse WebSocket message:', e);
        }
      };
    } catch (e) {
      console.error('Failed to create WebSocket connection:', e);
      setConnectionState('disconnected');
    }
  }, [url, onMessage, onConnect, onDisconnect, onError, autoReconnect, reconnectInterval, maxReconnectAttempts]);

  const disconnect = useCallback(() => {
    if (reconnectTimeout.current) {
      clearTimeout(reconnectTimeout.current);
      reconnectTimeout.current = null;
    }
    if (wsRef.current) {
      wsRef.current.close();
      wsRef.current = null;
    }
    setConnectionState('disconnected');
  }, []);

  const send = useCallback((message: WSOutgoingMessage) => {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify(message));
    } else {
      console.warn('WebSocket is not connected');
    }
  }, []);

  const subscribe = useCallback((channels: string[]) => {
    send({ type: 'subscribe', channels });
  }, [send]);

  const unsubscribe = useCallback((channels: string[]) => {
    send({ type: 'unsubscribe', channels });
  }, [send]);

  const reconnect = useCallback(() => {
    disconnect();
    reconnectAttempts.current = 0;
    connect();
  }, [disconnect, connect]);

  useEffect(() => {
    connect();
    return () => disconnect();
  }, [connect, disconnect]);

  return {
    connected,
    reconnecting,
    connectionState,
    send,
    subscribe,
    unsubscribe,
    reconnect,
    disconnect,
    lastMessage,
    // Legacy alias
    isConnected: connected,
  };
}

export default useWebSocket;
