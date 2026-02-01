import { create } from 'zustand';
import type { Portfolio, Position, Trade, PnLDataPoint } from '@/types/trading';

interface PortfolioState {
  // Portfolio data
  totalValue: number;
  cash: number;
  dayPnL: number;
  dayPnLPercent: number;
  openPnL: number;

  // Positions
  positions: Position[];

  // Recent trades for ticker
  recentTrades: Trade[];

  // Historical P&L data
  pnlHistory: PnLDataPoint[];

  // Actions
  updatePortfolio: (data: Partial<Portfolio>) => void;
  updatePosition: (position: Position) => void;
  removePosition: (symbol: string) => void;
  addTrade: (trade: Trade) => void;
  setPositions: (positions: Position[]) => void;
  setRecentTrades: (trades: Trade[]) => void;
  setPnLHistory: (data: PnLDataPoint[]) => void;
  reset: () => void;
}

const initialState = {
  totalValue: 0,
  cash: 0,
  dayPnL: 0,
  dayPnLPercent: 0,
  openPnL: 0,
  positions: [],
  recentTrades: [],
  pnlHistory: [],
};

export const usePortfolioStore = create<PortfolioState>((set) => ({
  ...initialState,

  updatePortfolio: (data) =>
    set((state) => ({
      ...state,
      ...data,
    })),

  updatePosition: (position) =>
    set((state) => {
      const index = state.positions.findIndex((p) => p.symbol === position.symbol);
      if (index >= 0) {
        const newPositions = [...state.positions];
        newPositions[index] = position;
        return { positions: newPositions };
      }
      return { positions: [...state.positions, position] };
    }),

  removePosition: (symbol) =>
    set((state) => ({
      positions: state.positions.filter((p) => p.symbol !== symbol),
    })),

  addTrade: (trade) =>
    set((state) => ({
      recentTrades: [trade, ...state.recentTrades].slice(0, 50), // Keep last 50
    })),

  setPositions: (positions) => set({ positions }),

  setRecentTrades: (trades) => set({ recentTrades: trades }),

  setPnLHistory: (data) => set({ pnlHistory: data }),

  reset: () => set(initialState),
}));

export default usePortfolioStore;
