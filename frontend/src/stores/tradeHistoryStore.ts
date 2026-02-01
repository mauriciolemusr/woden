import { create } from 'zustand';
import type { Trade, OrderSide, HistoryFilter, HistoryStats } from '@/types/trading';

interface TradeHistoryState {
  // Trades array
  trades: Trade[];

  // Filter state
  filter: HistoryFilter;

  // Computed stats
  stats: HistoryStats | null;

  // Actions
  addTrade: (trade: Trade) => void;
  setTrades: (trades: Trade[]) => void;
  setFilter: (filter: Partial<HistoryFilter>) => void;
  clearFilter: () => void;
  clearHistory: () => void;
  getFilteredTrades: () => Trade[];
  computeStats: () => HistoryStats;
  reset: () => void;
}

const defaultFilter: HistoryFilter = {
  symbol: undefined,
  side: undefined,
  strategy: undefined,
  dateFrom: undefined,
  dateTo: undefined,
  minPnl: undefined,
  maxPnl: undefined,
};

const initialState = {
  trades: [],
  filter: defaultFilter,
  stats: null,
};

export const useTradeHistoryStore = create<TradeHistoryState>((set, get) => ({
  ...initialState,

  addTrade: (trade) =>
    set((state) => ({
      trades: [trade, ...state.trades],
    })),

  setTrades: (trades) => set({ trades }),

  setFilter: (filter) =>
    set((state) => ({
      filter: { ...state.filter, ...filter },
    })),

  clearFilter: () => set({ filter: defaultFilter }),

  clearHistory: () => set({ trades: [], stats: null }),

  getFilteredTrades: () => {
    const state = get();
    const { filter, trades } = state;

    return trades.filter((trade) => {
      // Symbol filter
      if (filter.symbol && trade.symbol !== filter.symbol) return false;

      // Side filter
      if (filter.side && trade.side !== filter.side) return false;

      // Strategy filter
      if (filter.strategy && trade.strategy !== filter.strategy) return false;

      // Date range filter
      if (filter.dateFrom) {
        const tradeDate = new Date(trade.executedAt);
        const fromDate = new Date(filter.dateFrom);
        if (tradeDate < fromDate) return false;
      }

      if (filter.dateTo) {
        const tradeDate = new Date(trade.executedAt);
        const toDate = new Date(filter.dateTo);
        if (tradeDate > toDate) return false;
      }

      // P&L range filter
      if (filter.minPnl !== undefined && trade.pnl < filter.minPnl) return false;
      if (filter.maxPnl !== undefined && trade.pnl > filter.maxPnl) return false;

      return true;
    });
  },

  computeStats: () => {
    const state = get();
    const filteredTrades = state.getFilteredTrades();

    if (filteredTrades.length === 0) {
      return {
        totalTrades: 0,
        winRate: 0,
        totalPnl: 0,
        avgWin: 0,
        avgLoss: 0,
        profitFactor: 0,
        maxWin: 0,
        maxLoss: 0,
        avgHoldingPeriod: '0h',
      };
    }

    const wins = filteredTrades.filter((t) => t.pnl > 0);
    const losses = filteredTrades.filter((t) => t.pnl < 0);

    const totalPnl = filteredTrades.reduce((sum, t) => sum + t.pnl, 0);
    const totalWins = wins.reduce((sum, t) => sum + t.pnl, 0);
    const totalLosses = Math.abs(losses.reduce((sum, t) => sum + t.pnl, 0));

    const avgWin = wins.length > 0 ? totalWins / wins.length : 0;
    const avgLoss = losses.length > 0 ? totalLosses / losses.length : 0;

    const maxWin = wins.length > 0 ? Math.max(...wins.map((t) => t.pnl)) : 0;
    const maxLoss = losses.length > 0 ? Math.min(...losses.map((t) => t.pnl)) : 0;

    const stats: HistoryStats = {
      totalTrades: filteredTrades.length,
      winRate: (wins.length / filteredTrades.length) * 100,
      totalPnl,
      avgWin,
      avgLoss,
      profitFactor: totalLosses > 0 ? totalWins / totalLosses : totalWins > 0 ? Infinity : 0,
      maxWin,
      maxLoss,
      avgHoldingPeriod: '—', // Would need holding period data to calculate
    };

    set({ stats });
    return stats;
  },

  reset: () => set(initialState),
}));

export default useTradeHistoryStore;
