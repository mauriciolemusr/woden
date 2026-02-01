// Trading-related types for Woden UI

export type OrderSide = 'BUY' | 'SELL';
export type OrderType = 'MARKET' | 'LIMIT' | 'STOP' | 'STOP_LIMIT';
export type OrderStatus =
  | 'PROPOSED'
  | 'PENDING_CONFIRMATION'
  | 'CONFIRMED'
  | 'SUBMITTED'
  | 'OPEN'
  | 'FILLED'
  | 'REJECTED'
  | 'EXPIRED'
  | 'CANCELLED'
  | 'FAILED';

export type TradingMode = 'SUPERVISED' | 'PAPER' | 'LIVE';

export interface Position {
  id: string;
  symbol: string;
  quantity: number;
  entryPrice: number;
  currentPrice: number;
  marketValue: number;
  costBasis: number;
  pnl: number;
  pnlPercent: number;
  dayPnl: number;
  dayPnlPercent: number;
  stopLoss: number | null;
  takeProfit: number | null;
  strategy: string;
  openedAt: string;
}

export interface Proposal {
  id: string;
  symbol: string;
  side: OrderSide;
  orderType: OrderType;
  quantity: number;
  limitPrice: number | null;
  stopPrice: number | null;
  confidence: number;
  reasoning: {
    thesis: string;
    catalysts: string[];
    risks: string[];
  };
  stopLoss: number;
  takeProfit: number[];
  status: OrderStatus;
  createdAt: string;
  expiresAt: string;
  remainingSeconds: number;
}

export interface Trade {
  id: string;
  symbol: string;
  side: OrderSide;
  quantity: number;
  price: number;
  pnl: number;
  pnlPercent: number;
  strategy: string;
  executedAt: string;
}

export interface Portfolio {
  totalValue: number;
  cash: number;
  dayPnL: number;
  dayPnLPercent: number;
  openPnL: number;
  positions: Position[];
}

export interface SystemStatusData {
  etrade: boolean;
  claude: boolean;
  ws: boolean;
  whatsapp: boolean;
  tradingMode: TradingMode;
}

export interface Alert {
  id: string;
  type: 'PRICE' | 'STOP' | 'SIGNAL' | 'SYSTEM';
  symbol?: string;
  message: string;
  level: 'info' | 'warning' | 'error';
  timestamp: string;
}

export interface HistoryFilter {
  symbol?: string;
  side?: OrderSide;
  strategy?: string;
  dateFrom?: string;
  dateTo?: string;
  minPnl?: number;
  maxPnl?: number;
}

export interface HistoryStats {
  totalTrades: number;
  winRate: number;
  totalPnl: number;
  avgWin: number;
  avgLoss: number;
  profitFactor: number;
  maxWin: number;
  maxLoss: number;
  avgHoldingPeriod: string;
}

export interface PnLDataPoint {
  date: string;
  pnl: number;
  cumulative: number;
}
