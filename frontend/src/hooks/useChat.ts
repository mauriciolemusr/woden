'use client';

import { useCallback, useRef } from 'react';
import { useChatStore, type Message, type ToolCall } from '@/stores/chatStore';
import { useTradeStore } from '@/stores/tradeStore';
import { useUIStore } from '@/stores/uiStore';
import { useWebSocket, type ConnectionState } from './useWebSocket';
import { notifyTradeProposal } from './useTradeNotification';
import type { WsEvent } from '@/types/websocket';
import type { TradeProposal } from '@/components/trade/TradeProposalCard';

export interface UseChatReturn {
  connectionState: ConnectionState;
  sendMessage: (content: string) => void;
  sendApproval: (proposalId: string, approved: boolean, reason?: string) => void;
  sendStop: () => void;
  reconnect: () => void;
}

export function useChat(): UseChatReturn {
  const addMessage = useChatStore((s) => s.addMessage);
  const updateMessage = useChatStore((s) => s.updateMessage);
  const setLoading = useChatStore((s) => s.setLoading);
  const addProposal = useTradeStore((s) => s.addProposal);
  const updateProposal = useTradeStore((s) => s.updateProposal);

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
          // Final chunk — clear loading state
          if (payload.done) {
            setLoading(false);
            currentAssistantIdRef.current = null;
          }
          break;
        }

        case 'tool_start': {
          const rawInput = payload.input_summary ?? payload.input ?? '';
          const toolCall: ToolCall = {
            id: (payload.tool_call_id ?? payload.id ?? `tool-${Date.now()}`) as string,
            name: (payload.name ?? 'unknown') as string,
            inputSummary: typeof rawInput === 'string' ? rawInput : JSON.stringify(rawInput),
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
            const rawResult = payload.result_summary ?? payload.result_preview ?? payload.result ?? payload.error ?? '';
            const messages = useChatStore.getState().messages;
            const current = messages.find((m) => m.id === msgId);
            const updatedCalls = (current?.toolCalls ?? []).map((tc) =>
              tc.id === toolId
                ? {
                    ...tc,
                    status: (payload.error ? 'error' : 'completed') as ToolCall['status'],
                    resultSummary: typeof rawResult === 'string' ? rawResult : JSON.stringify(rawResult),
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

        case 'auth_status': {
          const { status, expires_at, authorize_url } = payload;
          useUIStore.getState().setBrokerAuth(
            status === 'connected' ? 'connected' : 'expired',
            expires_at ?? null,
            authorize_url ?? null,
          );
          break;
        }

        case 'approval_required': {
          const proposalId = (payload.proposal_id ?? payload.id ?? `proposal-${Date.now()}`) as string;
          // Fields may be top-level (flattened) or nested under payload.order
          const order = (payload.order ?? {}) as Record<string, unknown>;
          const isOption = !!(payload.isOption ?? order.call_put);
          const proposal: TradeProposal = {
            id: proposalId,
            action: (payload.action ?? order.action ?? 'buy') as string,
            // Options use 'symbol' key; stocks use 'ticker'
            ticker: (payload.ticker ?? payload.symbol ?? order.ticker ?? order.symbol ?? '???') as string,
            quantity: (payload.quantity ?? order.quantity ?? 0) as number,
            orderType: (payload.order_type ?? order.order_type ?? 'market') as 'market' | 'limit',
            limitPrice: (payload.limit_price ?? order.limit_price) as number | undefined,
            stopLoss: (payload.stop_price ?? payload.stop_loss ?? order.stop_price ?? order.stop_loss) as number | undefined,
            target: (payload.target ?? order.target) as number | undefined,
            confidence: (payload.confidence ?? 0.5) as number,
            reasoning: (payload.reasoning ?? payload.message ?? '') as string,
            status: 'pending',
            expiresAt: payload.expires_at as string | undefined,
            // Option fields
            isOption,
            callPut: isOption ? (payload.callPut ?? payload.call_put ?? order.call_put) as 'call' | 'put' | undefined : undefined,
            strikePrice: isOption ? (payload.strikePrice ?? payload.strike_price ?? order.strike_price) as number | undefined : undefined,
            expiry: isOption ? (payload.expiry as string | undefined) : undefined,
          };

          addProposal(proposal);

          // Add a chat message that references the proposal
          addMessage({
            id: `approval-${proposalId}`,
            role: 'assistant',
            content: proposal.reasoning,
            messageType: 'text',
            metadata: { type: 'trade_proposal', proposalId },
            createdAt: Date.now(),
          });

          // Browser notification if tab not focused
          const notifyAction = proposal.action === 'sell' ? 'sell' : 'buy';
          notifyTradeProposal(proposal.ticker, notifyAction);

          setLoading(false);
          currentAssistantIdRef.current = null;
          break;
        }

        case 'approval_resolved': {
          const proposalId = (payload.proposal_id ?? payload.id) as string;
          const status = (payload.approved ? 'approved' : 'rejected') as 'approved' | 'rejected';
          if (proposalId) {
            updateProposal(proposalId, { status });
          }
          break;
        }
      }
    },
    [addMessage, updateMessage, setLoading, addProposal, updateProposal],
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
    send,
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

  const sendStop = useCallback(() => {
    send({ type: 'stop', payload: {} });
    setLoading(false);
    currentAssistantIdRef.current = null;
  }, [send, setLoading]);

  return {
    connectionState,
    sendMessage,
    sendApproval,
    sendStop,
    reconnect,
  };
}

export default useChat;
