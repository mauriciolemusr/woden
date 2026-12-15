'use client';

import { useEffect, useRef, useCallback, useState } from 'react';
import type { WsEvent, WsEventType, WsOutgoingMessage } from '@/types/websocket';

export type ConnectionState = 'connected' | 'disconnected' | 'reconnecting';

type WsEventHandler = (event: WsEvent) => void;

interface UseWebSocketOptions {
  url?: string;
  onEvent?: WsEventHandler;
  onConnect?: () => void;
  onDisconnect?: () => void;
  autoReconnect?: boolean;
  reconnectInterval?: number;
  maxReconnectAttempts?: number;
}

interface UseWebSocketReturn {
  connectionState: ConnectionState;
  lastEvent: WsEvent | null;
  sendMessage: (content: string) => void;
  sendApproval: (proposalId: string, approved: boolean, reason?: string) => void;
  send: (message: WsOutgoingMessage) => void;
  reconnect: () => void;
  disconnect: () => void;
}

const DEFAULT_URL = process.env.NEXT_PUBLIC_WS_URL || 'ws://localhost:8765/ws';
const DEFAULT_RECONNECT_INTERVAL = 3000;
const DEFAULT_MAX_RECONNECT_ATTEMPTS = 10;

export function useWebSocket(options: UseWebSocketOptions = {}): UseWebSocketReturn {
  const {
    url = DEFAULT_URL,
    onEvent,
    onConnect,
    onDisconnect,
    autoReconnect = true,
    reconnectInterval = DEFAULT_RECONNECT_INTERVAL,
    maxReconnectAttempts = DEFAULT_MAX_RECONNECT_ATTEMPTS,
  } = options;

  const wsRef = useRef<WebSocket | null>(null);
  const reconnectAttempts = useRef(0);
  const reconnectTimeout = useRef<NodeJS.Timeout | null>(null);
  const [connectionState, setConnectionState] = useState<ConnectionState>('disconnected');
  const [lastEvent, setLastEvent] = useState<WsEvent | null>(null);

  // Stable callback refs to avoid effect re-runs
  const onEventRef = useRef(onEvent);
  const onConnectRef = useRef(onConnect);
  const onDisconnectRef = useRef(onDisconnect);

  useEffect(() => {
    onEventRef.current = onEvent;
    onConnectRef.current = onConnect;
    onDisconnectRef.current = onDisconnect;
  });

  const connect = useCallback(() => {
    if (wsRef.current?.readyState === WebSocket.OPEN) return;

    try {
      const ws = new WebSocket(url);
      wsRef.current = ws;

      ws.onopen = () => {
        setConnectionState('connected');
        reconnectAttempts.current = 0;
        onConnectRef.current?.();
      };

      ws.onclose = () => {
        wsRef.current = null;
        onDisconnectRef.current?.();

        if (autoReconnect && reconnectAttempts.current < maxReconnectAttempts) {
          setConnectionState('reconnecting');
          const delay = reconnectInterval * Math.pow(1.5, reconnectAttempts.current);
          reconnectAttempts.current++;
          reconnectTimeout.current = setTimeout(connect, delay);
        } else {
          setConnectionState('disconnected');
        }
      };

      ws.onerror = () => {
        // Connection errors trigger onclose, so just log
        console.error('WebSocket error');
      };

      ws.onmessage = (event) => {
        try {
          const wsEvent = JSON.parse(event.data) as WsEvent;
          setLastEvent(wsEvent);
          onEventRef.current?.(wsEvent);
        } catch (e) {
          console.error('Failed to parse WebSocket message:', e);
        }
      };
    } catch (e) {
      console.error('Failed to create WebSocket connection:', e);
      setConnectionState('disconnected');
    }
  }, [url, autoReconnect, reconnectInterval, maxReconnectAttempts]);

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

  const send = useCallback((message: WsOutgoingMessage) => {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify(message));
    } else {
      console.warn('WebSocket is not connected');
    }
  }, []);

  const sendMessage = useCallback((content: string) => {
    send({ type: 'user_message', payload: { content } });
  }, [send]);

  const sendApproval = useCallback((proposalId: string, approved: boolean, reason?: string) => {
    send({ type: 'approval_response', payload: { proposalId, approved, reason } });
  }, [send]);

  const reconnect = useCallback(() => {
    disconnect();
    reconnectAttempts.current = 0;
    connect();
  }, [disconnect, connect]);

  // Connection lifecycle
  useEffect(() => {
    connect();
    return () => disconnect();
  }, [connect, disconnect]);

  return {
    connectionState,
    lastEvent,
    sendMessage,
    sendApproval,
    send,
    reconnect,
    disconnect,
  };
}

export type { WsEvent, WsEventType, WsOutgoingMessage };
export default useWebSocket;
