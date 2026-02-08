import { create } from 'zustand';
import type { TradeProposal } from '@/components/trade/TradeProposalCard';

interface TradeState {
  proposals: TradeProposal[];
  addProposal: (proposal: TradeProposal) => void;
  updateProposal: (id: string, updates: Partial<TradeProposal>) => void;
  pendingCount: () => number;
}

export const useTradeStore = create<TradeState>((set, get) => ({
  proposals: [],

  addProposal: (proposal) =>
    set((state) => ({
      proposals: [...state.proposals, proposal],
    })),

  updateProposal: (id, updates) =>
    set((state) => ({
      proposals: state.proposals.map((p) =>
        p.id === id ? { ...p, ...updates } : p,
      ),
    })),

  pendingCount: () => get().proposals.filter((p) => p.status === 'pending').length,
}));

export default useTradeStore;
