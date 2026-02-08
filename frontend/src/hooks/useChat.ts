'use client';

import { useCallback, useRef } from 'react';
import { useChatStore, type Message, type ToolCall } from '@/stores/chatStore';
import { useWebSocket, type ConnectionState } from './useWebSocket';
import type { WsEvent } from '@/types/websocket';

export interface UseChatReturn {
  connectionState: ConnectionState;
  sendMessage: (content: string) => void;
  sendApproval: (proposalId: string, approved: boolean, reason?: string) => void;
  reconnect: () => void;
}

export function useChat(): UseChatReturn {
  const addMessage = useChatStore((s) => s.addMessage);
  const updateMessage = useChatStore((s) => s.updateMessage);
  const setLoading = useChatStore((s) => s.setLoading);

  // Track the current assistant message being streamed
  const currentAssistantIdRef = useRef<string | null>(null);

  const handleEvent = useCallback(
    (event: WsEvent) => {
      const { type, payload } = event;

      switch (type) {
        case 'thinking': {
          // Woden is thinking — set loading, create an empty assistant message
          setLoading(true);
          const id = `assistant-${Date.now()}`;
          currentAssistantIdRef.current = id;
          addMessage({
            id,
            role: 'assistant',
            content: '',
            messageType: 'text',
            toolCalls: [],
            createdAt: Date.now(),
          });
          break;
        }

        case 'response_chunk': {
          const text = (payload.content ?? payload.text ?? '') as string;
          const msgId = currentAssistantIdRef.current;
          if (!msgId) {
            // No current message — create one (backend may skip thinking event)
            const id = `assistant-${Date.now()}`;
            currentAssistantIdRef.current = id;
            addMessage({
              id,
              role: 'assistant',
              content: text,
              messageType: 'text',
              toolCalls: [],
              createdAt: Date.now(),
            });
          } else {
            // Append to existing message
            const messages = useChatStore.getState().messages;
            const current = messages.find((m) => m.id === msgId);
            updateMessage(msgId, {
              content: (current?.content ?? '') + text,
            });
          }
          break;
        }

        case 'tool_start': {
          const toolCall: ToolCall = {
            id: (payload.tool_call_id ?? payload.id ?? `tool-${Date.now()}`) as string,
            name: (payload.name ?? 'unknown') as string,
            inputSummary: (payload.input_summary ?? payload.input ?? '') as string,
            status: 'running',
            startedAt: Date.now(),
          };

          const msgId = currentAssistantIdRef.current;
          if (msgId) {
            const messages = useChatStore.getState().messages;
            const current = messages.find((m) => m.id === msgId);
            const existing = current?.toolCalls ?? [];
            updateMessage(msgId, {
              toolCalls: [...existing, toolCall],
            });
          }
          setLoading(true);
          break;
        }

        case 'tool_end': {
          const toolId = (payload.tool_call_id ?? payload.id ?? '') as string;
          const msgId = currentAssistantIdRef.current;
          if (msgId) {
            const messages = useChatStore.getState().messages;
            const current = messages.find((m) => m.id === msgId);
            const updatedCalls = (current?.toolCalls ?? []).map((tc) =>
              tc.id === toolId
                ? {
                    ...tc,
                    status: (payload.error ? 'error' : 'completed') as ToolCall['status'],
                    resultSummary: (payload.result_summary ?? payload.result ?? payload.error ?? '') as string,
                    completedAt: Date.now(),
                  }
                : tc,
            );
            updateMessage(msgId, { toolCalls: updatedCalls });
          }
          break;
        }

        case 'system': {
          // Response complete — clear loading, reset current assistant id
          const content = (payload.content ?? payload.message ?? '') as string;
          if (content) {
            addMessage({
              id: `system-${Date.now()}`,
              role: 'system',
              content,
              messageType: 'text',
              createdAt: Date.now(),
            });
          }
          // If this is a "response_complete" signal, finalize
          if (payload.event === 'response_complete' || payload.done) {
            setLoading(false);
            currentAssistantIdRef.current = null;
          }
          break;
        }

        case 'error': {
          const errorMsg = (payload.message ?? payload.error ?? 'An error occurred') as string;
          addMessage({
            id: `error-${Date.now()}`,
            role: 'system',
            content: errorMsg,
            messageType: 'error',
            createdAt: Date.now(),
          });
          setLoading(false);
          currentAssistantIdRef.current = null;
          break;
        }

        case 'heartbeat': {
          // Heartbeat — no UI action needed for now
          break;
        }

        case 'approval_required': {
          // Add as assistant message with special metadata
          addMessage({
            id: `approval-${Date.now()}`,
            role: 'assistant',
            content: (payload.message ?? payload.description ?? 'Trade approval required') as string,
            messageType: 'text',
            metadata: { type: 'approval_required', proposalId: payload.proposal_id },
            createdAt: Date.now(),
          });
          setLoading(false);
          currentAssistantIdRef.current = null;
          break;
        }
      }
    },
    [addMessage, updateMessage, setLoading],
  );

  const handleConnect = useCallback(() => {
    // Connection established — could fetch history here if needed
  }, []);

  const handleDisconnect = useCallback(() => {
    setLoading(false);
    currentAssistantIdRef.current = null;
  }, [setLoading]);

  const {
    connectionState,
    sendMessage: wsSendMessage,
    sendApproval,
    reconnect,
  } = useWebSocket({
    onEvent: handleEvent,
    onConnect: handleConnect,
    onDisconnect: handleDisconnect,
  });

  const sendMessage = useCallback(
    (content: string) => {
      // Optimistic: add user message immediately
      addMessage({
        id: `user-${Date.now()}`,
        role: 'user',
        content,
        messageType: 'text',
        createdAt: Date.now(),
      });

      // Set loading before sending
      setLoading(true);

      // Send via WebSocket
      wsSendMessage(content);
    },
    [addMessage, setLoading, wsSendMessage],
  );

  return {
    connectionState,
    sendMessage,
    sendApproval,
    reconnect,
  };
}

export default useChat;
