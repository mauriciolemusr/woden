import { create } from 'zustand';
import type { Position } from '@/types/trading';

interface PositionState {
  // Positions stored as Map for O(1) lookups
  positions: Map<string, Position>;

  // Actions
  updatePosition: (position: Position) => void;
  addPosition: (position: Position) => void;
  removePosition: (symbol: string) => void;
  setPositions: (positions: Position[]) => void;
  getPosition: (symbol: string) => Position | undefined;
  getPositionsArray: () => Position[];
  reset: () => void;
}

const initialState = {
  positions: new Map<string, Position>(),
};

export const usePositionStore = create<PositionState>((set, get) => ({
  ...initialState,

  updatePosition: (position) =>
    set((state) => {
      const newPositions = new Map(state.positions);
      newPositions.set(position.symbol, position);
      return { positions: newPositions };
    }),

  addPosition: (position) =>
    set((state) => {
      const newPositions = new Map(state.positions);
      newPositions.set(position.symbol, position);
      return { positions: newPositions };
    }),

  removePosition: (symbol) =>
    set((state) => {
      const newPositions = new Map(state.positions);
      newPositions.delete(symbol);
      return { positions: newPositions };
    }),

  setPositions: (positions) =>
    set(() => {
      const newPositions = new Map<string, Position>();
      positions.forEach((p) => newPositions.set(p.symbol, p));
      return { positions: newPositions };
    }),

  getPosition: (symbol) => {
    const state = get();
    return state.positions.get(symbol);
  },

  getPositionsArray: () => {
    const state = get();
    return Array.from(state.positions.values());
  },

  reset: () => set({ positions: new Map<string, Position>() }),
}));

export default usePositionStore;
