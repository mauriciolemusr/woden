// Woden v2 WebSocket event schema

export type WsEventType =
  | 'tool_start'
  | 'tool_end'
  | 'thinking'
  | 'response_chunk'
  | 'approval_required'
  | 'heartbeat'
  | 'auth_status'
  | 'system'
  | 'error';

export interface WsEvent {
  type: WsEventType;
  payload: Record<string, any>;
  timestamp?: string;
}

// Outgoing messages from the frontend
export interface WsOutgoingMessage {
  type: 'user_message' | 'approval_response';
  payload: Record<string, any>;
}
