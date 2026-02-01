// WebSocket message types for Woden Trading Terminal

// Portfolio updates
export interface PortfolioUpdate {
  type: 'portfolio.update';
  data: {
    totalValue: number;
    cash: number;
    dayPnL: number;
    dayPnLPercent: number;
    openPnL: number;
  };
}

// Position updates
export interface PositionUpdate {
  type: 'position.update';
  data: {
    symbol: string;
    quantity: number;
    currentPrice: number;
    pnl: number;
    pnlPercent: number;
  };
}

export interface PositionOpened {
  type: 'position.opened';
  data: {
    symbol: string;
    quantity: number;
    entryPrice: number;
    stopLoss: number;
    strategy: string;
  };
}

export interface PositionClosed {
  type: 'position.closed';
  data: {
    symbol: string;
    exitPrice: number;
    pnl: number;
    reason: string;
  };
}

// Proposal lifecycle
export interface ProposalCreated {
  type: 'proposal.created';
  data: {
    id: string;
    symbol: string;
    side: 'BUY' | 'SELL';
    quantity: number;
    price: number;
    confidence: number;
    reasoning: string;
    expiresAt: string;
  };
}

export interface ProposalConfirmed {
  type: 'proposal.confirmed';
  data: {
    id: string;
    confirmedAt: string;
  };
}

export interface ProposalRejected {
  type: 'proposal.rejected';
  data: {
    id: string;
    rejectedAt: string;
    reason: string;
  };
}

export interface ProposalExpiring {
  type: 'proposal.expiring';
  data: {
    id: string;
    remainingSeconds: number;
  };
}

// Trade execution
export interface TradeExecuted {
  type: 'trade.executed';
  data: {
    id: string;
    symbol: string;
    side: 'BUY' | 'SELL';
    quantity: number;
    price: number;
    pnl: number;
    strategy: string;
    timestamp: string;
  };
}

// System status
export interface SystemStatus {
  type: 'system.status';
  data: {
    brokerConnected: boolean;
    claudeConnected: boolean;
    wsConnected: boolean;
    whatsappConnected: boolean;
    tradingMode: 'SUPERVISED' | 'PAPER' | 'LIVE';
  };
}

export interface SystemAlert {
  type: 'system.alert';
  data: {
    level: 'info' | 'warning' | 'error';
    message: string;
    source: string;
  };
}

// Activity logs
export interface LogEntry {
  type: 'log.entry';
  data: {
    level: 'DEBUG' | 'INFO' | 'WARN' | 'ERROR';
    category: string;
    message: string;
    timestamp: string;
  };
}

// Strategy updates
export interface StrategyUpdate {
  type: 'strategy.update';
  data: {
    strategyName: string;
    confidence: number;
    wins: number;
    total: number;
  };
}

export interface PersonaEvolution {
  type: 'persona.evolution';
  data: {
    type: string;
    description: string;
    timestamp: string;
  };
}

// Chat messages (for Woden AI assistant chat)
export interface ChatMessage {
  type: 'chat.message';
  data: {
    id: string;
    role: 'user' | 'assistant' | 'system';
    content: string;
    timestamp: string;
    metadata?: {
      tokens?: number;
      model?: string;
      context?: string[];
    };
  };
}

export interface ChatTyping {
  type: 'chat.typing';
  data: {
    isTyping: boolean;
  };
}

export interface ChatError {
  type: 'chat.error';
  data: {
    error: string;
    code?: string;
  };
}

// Union type for all incoming messages
export type WSMessage =
  | PortfolioUpdate
  | PositionUpdate
  | PositionOpened
  | PositionClosed
  | ProposalCreated
  | ProposalConfirmed
  | ProposalRejected
  | ProposalExpiring
  | TradeExecuted
  | SystemStatus
  | SystemAlert
  | LogEntry
  | StrategyUpdate
  | PersonaEvolution
  | ChatMessage
  | ChatTyping
  | ChatError;

// Outgoing message types
export interface SubscribeMessage {
  type: 'subscribe';
  channels: string[];
}

export interface UnsubscribeMessage {
  type: 'unsubscribe';
  channels: string[];
}

export interface ConfirmProposalMessage {
  type: 'confirm_proposal';
  proposalId: string;
}

export interface RejectProposalMessage {
  type: 'reject_proposal';
  proposalId: string;
  reason?: string;
}

export interface ModifyProposalMessage {
  type: 'modify_proposal';
  proposalId: string;
  modifications: {
    quantity?: number;
    price?: number;
  };
}

export interface ClosePositionMessage {
  type: 'close_position';
  positionId: string;
  percentage: number;
}

export interface UpdateStopMessage {
  type: 'update_stop';
  positionId: string;
  newStop: number;
}

export interface RequestAnalysisMessage {
  type: 'request_analysis';
  symbol: string;
}

export interface TriggerReflectionMessage {
  type: 'trigger_reflection';
}

// Chat request (outgoing message to send chat to Woden AI)
export interface ChatRequest {
  type: 'chat.request';
  message: string;
  context?: {
    includePortfolio?: boolean;
    includePositions?: boolean;
    includeHistory?: boolean;
    symbol?: string;
  };
}

export type WSOutgoingMessage =
  | SubscribeMessage
  | UnsubscribeMessage
  | ConfirmProposalMessage
  | RejectProposalMessage
  | ModifyProposalMessage
  | ClosePositionMessage
  | UpdateStopMessage
  | RequestAnalysisMessage
  | TriggerReflectionMessage
  | ChatRequest;
