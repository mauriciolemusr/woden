/**
 * Message Types for Woden Messaging Gateway
 *
 * Defines the message protocol between the gateway and backend,
 * as well as unified message types across all platforms.
 */

// Platform identifiers
export type Platform = 'whatsapp' | 'discord' | 'telegram' | 'web';

// Message direction
export type MessageDirection = 'inbound' | 'outbound';

// Connection status
export type ConnectionStatus = 'connected' | 'connecting' | 'disconnected' | 'error';

// Platform connection state
export interface PlatformStatus {
  platform: Platform;
  status: ConnectionStatus;
  lastSeen?: number;
  error?: string;
}

// Base message interface
export interface BaseMessage {
  id: string;
  timestamp: number;
  platform: Platform;
  direction: MessageDirection;
}

// Inbound message from user
export interface InboundMessage extends BaseMessage {
  direction: 'inbound';
  senderId: string;
  senderName?: string;
  chatId: string;
  content: string;
  replyToId?: string;
  metadata?: Record<string, unknown>;
}

// Outbound message to user
export interface OutboundMessage extends BaseMessage {
  direction: 'outbound';
  recipientId: string;
  chatId: string;
  content: string;
  replyToId?: string;
  formatting?: MessageFormatting;
}

// Message formatting options
export interface MessageFormatting {
  bold?: boolean;
  italic?: boolean;
  code?: boolean;
  codeBlock?: boolean;
  monospace?: boolean;
}

// Trade proposal notification
export interface TradeProposalNotification {
  type: 'trade_proposal';
  proposalId: string;
  symbol: string;
  side: 'BUY' | 'SELL';
  quantity: number;
  price?: number;
  confidence: number;
  reasoning: string;
  expiresAt: number;
}

// Trade confirmation request
export interface TradeConfirmation {
  type: 'trade_confirmation';
  proposalId: string;
  confirmed: boolean;
  modifiedQuantity?: number;
  respondedAt: number;
}

// Trade execution result
export interface TradeExecutionResult {
  type: 'trade_executed';
  proposalId: string;
  orderId: string;
  symbol: string;
  side: 'BUY' | 'SELL';
  quantity: number;
  executedPrice: number;
  executedAt: number;
}

// Position alert
export interface PositionAlert {
  type: 'position_alert';
  alertType: 'stop_triggered' | 'take_profit' | 'trailing_stop' | 'price_alert';
  symbol: string;
  currentPrice: number;
  triggerPrice: number;
  positionId?: string;
}

// System notification
export interface SystemNotification {
  type: 'system_notification';
  level: 'info' | 'warning' | 'error' | 'critical';
  title: string;
  message: string;
  source?: string;
}

// Union type for all notification types
export type Notification =
  | TradeProposalNotification
  | TradeConfirmation
  | TradeExecutionResult
  | PositionAlert
  | SystemNotification;

// WebSocket message types - Gateway to Backend
export type GatewayToBackendType =
  | 'gateway.connect'
  | 'gateway.disconnect'
  | 'platform.status'
  | 'message.inbound'
  | 'confirmation.response'
  | 'ping'
  | 'stop';

// WebSocket message types - Backend to Gateway
export type BackendToGatewayType =
  | 'backend.connected'
  | 'message.outbound'
  | 'notification.send'
  | 'broadcast.send'
  | 'pong';

// Gateway to Backend messages
export interface GatewayConnectMessage {
  type: 'gateway.connect';
  gatewayId: string;
  platforms: Platform[];
  timestamp: number;
}

export interface GatewayDisconnectMessage {
  type: 'gateway.disconnect';
  gatewayId: string;
  reason?: string;
  timestamp: number;
}

export interface PlatformStatusMessage {
  type: 'platform.status';
  status: PlatformStatus;
  timestamp: number;
}

export interface InboundMessagePayload {
  type: 'message.inbound';
  message: InboundMessage;
}

export interface ConfirmationResponseMessage {
  type: 'confirmation.response';
  proposalId: string;
  confirmed: boolean;
  senderId: string;
  platform: Platform;
  modifiedQuantity?: number;
  timestamp: number;
}

export interface PingMessage {
  type: 'ping';
  timestamp: number;
}

export interface StopMessage {
  type: 'stop';
  timestamp: number;
}

// Backend to Gateway messages
export interface BackendConnectedMessage {
  type: 'backend.connected';
  backendVersion: string;
  timestamp: number;
}

export interface OutboundMessagePayload {
  type: 'message.outbound';
  message: OutboundMessage;
}

export interface NotificationSendMessage {
  type: 'notification.send';
  notification: Notification;
  recipients: {
    platform: Platform;
    chatId: string;
  }[];
  timestamp: number;
}

export interface BroadcastSendMessage {
  type: 'broadcast.send';
  content: string;
  platforms: Platform[];
  timestamp: number;
}

export interface PongMessage {
  type: 'pong';
  timestamp: number;
}

// Union types for all messages
export type GatewayToBackendMessage =
  | GatewayConnectMessage
  | GatewayDisconnectMessage
  | PlatformStatusMessage
  | InboundMessagePayload
  | ConfirmationResponseMessage
  | PingMessage
  | StopMessage;

export type BackendToGatewayMessage =
  | BackendConnectedMessage
  | OutboundMessagePayload
  | NotificationSendMessage
  | BroadcastSendMessage
  | PongMessage;

export type WebSocketMessage = GatewayToBackendMessage | BackendToGatewayMessage;

// Helper to generate unique message IDs
export function generateMessageId(): string {
  return `msg_${Date.now()}_${Math.random().toString(36).substring(2, 9)}`;
}

// Helper to create inbound message
export function createInboundMessage(
  platform: Platform,
  senderId: string,
  chatId: string,
  content: string,
  options?: {
    senderName?: string;
    replyToId?: string;
    metadata?: Record<string, unknown>;
  }
): InboundMessage {
  return {
    id: generateMessageId(),
    timestamp: Date.now(),
    platform,
    direction: 'inbound',
    senderId,
    chatId,
    content,
    senderName: options?.senderName,
    replyToId: options?.replyToId,
    metadata: options?.metadata
  };
}

// Helper to create outbound message
export function createOutboundMessage(
  platform: Platform,
  recipientId: string,
  chatId: string,
  content: string,
  options?: {
    replyToId?: string;
    formatting?: MessageFormatting;
  }
): OutboundMessage {
  return {
    id: generateMessageId(),
    timestamp: Date.now(),
    platform,
    direction: 'outbound',
    recipientId,
    chatId,
    content,
    replyToId: options?.replyToId,
    formatting: options?.formatting
  };
}

// Common autocorrect mappings (phone keyboards often mangle short replies)
const AUTOCORRECT_MAP: Record<string, string> = {
  'ues': 'yes',
  'tes': 'yes',
  'yea': 'yes',
  'yew': 'yes',
  'yee': 'yes',
  'yer': 'yes',
  'ye': 'yes',
  'ya': 'yes',
  'mo': 'no',
  'ni': 'no',
  'np': 'no',
  'bo': 'no',
};

// Parse confirmation from natural language
export function parseConfirmationResponse(content: string): {
  isConfirmation: boolean;
  confirmed: boolean;
  modifiedQuantity?: number;
  proposalNumber?: number;
} {
  let normalizedContent = content.toLowerCase().trim();

  // Check for proposal number prefix (e.g., "2y", "1 yes", "3n")
  let proposalNumber: number | undefined;
  const prefixMatch = normalizedContent.match(/^(\d+)\s*([ynYN]|yes|no|approve|reject)\s*$/i);
  if (prefixMatch) {
    proposalNumber = parseInt(prefixMatch[1], 10);
    normalizedContent = prefixMatch[2].toLowerCase();
  }

  // Apply autocorrect for common phone keyboard mistakes
  if (AUTOCORRECT_MAP[normalizedContent]) {
    normalizedContent = AUTOCORRECT_MAP[normalizedContent];
  }

  // Confirmation patterns
  const confirmPatterns = [
    /^(yes|y|confirm|do it|go|execute|approved?|ok|okay|yep|yup|affirmative|proceed)$/i,
    /^(yes|y|confirm)[\s,!.]*$/i
  ];

  // Rejection patterns
  const rejectPatterns = [
    /^(no|n|reject|cancel|stop|don'?t|nope|negative|abort|decline)$/i,
    /^(no|n|reject)[\s,!.]*$/i
  ];

  // Check for modified quantity (e.g., "yes 50" or "confirm 25 shares")
  const quantityMatch = normalizedContent.match(/^(?:yes|y|confirm|ok)\s+(\d+)(?:\s+shares?)?$/i);
  if (quantityMatch) {
    return {
      isConfirmation: true,
      confirmed: true,
      modifiedQuantity: parseInt(quantityMatch[1], 10),
      proposalNumber,
    };
  }

  for (const pattern of confirmPatterns) {
    if (pattern.test(normalizedContent)) {
      return { isConfirmation: true, confirmed: true, proposalNumber };
    }
  }

  for (const pattern of rejectPatterns) {
    if (pattern.test(normalizedContent)) {
      return { isConfirmation: true, confirmed: false, proposalNumber };
    }
  }

  return { isConfirmation: false, confirmed: false };
}

// Format trade proposal for messaging
export function formatTradeProposal(proposal: TradeProposalNotification): string {
  const action = proposal.side === 'BUY' ? 'BUY' : 'SELL';
  const priceStr = proposal.price ? ` @ $${proposal.price.toFixed(2)}` : '';
  const confidenceStr = `${Math.round(proposal.confidence * 100)}%`;
  const expiresIn = Math.max(0, Math.floor((proposal.expiresAt - Date.now()) / 1000 / 60));

  return [
    `TRADE PROPOSAL [${proposal.proposalId}]`,
    `${action} ${proposal.quantity} ${proposal.symbol}${priceStr}`,
    `Confidence: ${confidenceStr}`,
    ``,
    `Reasoning: ${proposal.reasoning}`,
    ``,
    `Expires in ${expiresIn} min`,
    `Reply YES to confirm, NO to reject`
  ].join('\n');
}

// Format execution result for messaging
export function formatExecutionResult(result: TradeExecutionResult): string {
  const action = result.side === 'BUY' ? 'BOUGHT' : 'SOLD';
  return [
    `ORDER EXECUTED`,
    `${action} ${result.quantity} ${result.symbol} @ $${result.executedPrice.toFixed(2)}`,
    `Order ID: ${result.orderId}`
  ].join('\n');
}

// Format position alert for messaging
export function formatPositionAlert(alert: PositionAlert): string {
  const alertTypes: Record<string, string> = {
    stop_triggered: 'STOP LOSS TRIGGERED',
    take_profit: 'TAKE PROFIT HIT',
    trailing_stop: 'TRAILING STOP TRIGGERED',
    price_alert: 'PRICE ALERT'
  };

  return [
    `${alertTypes[alert.alertType] || 'ALERT'}`,
    `${alert.symbol}: $${alert.currentPrice.toFixed(2)}`,
    `Trigger: $${alert.triggerPrice.toFixed(2)}`
  ].join('\n');
}
