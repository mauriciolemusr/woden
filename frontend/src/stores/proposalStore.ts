import { create } from 'zustand';
import type { Proposal } from '@/types/trading';

interface ProposalState {
  proposals: Map<string, Proposal>;
  selectedProposalId: string | null;

  // Actions
  addProposal: (proposal: Proposal) => void;
  updateProposal: (id: string, updates: Partial<Proposal>) => void;
  removeProposal: (id: string) => void;
  setProposals: (proposals: Proposal[]) => void;
  selectProposal: (id: string | null) => void;
  confirmProposal: (id: string) => void;
  rejectProposal: (id: string, reason?: string) => void;
  getActiveProposals: () => Proposal[];
  getProposalsArray: () => Proposal[];
  reset: () => void;
}

const initialState = {
  proposals: new Map<string, Proposal>(),
  selectedProposalId: null,
};

export const useProposalStore = create<ProposalState>((set, get) => ({
  ...initialState,

  addProposal: (proposal) =>
    set((state) => {
      const newProposals = new Map(state.proposals);
      newProposals.set(proposal.id, proposal);
      return { proposals: newProposals };
    }),

  updateProposal: (id, updates) =>
    set((state) => {
      const existing = state.proposals.get(id);
      if (!existing) return state;
      const newProposals = new Map(state.proposals);
      newProposals.set(id, { ...existing, ...updates });
      return { proposals: newProposals };
    }),

  removeProposal: (id) =>
    set((state) => {
      const newProposals = new Map(state.proposals);
      newProposals.delete(id);
      return {
        proposals: newProposals,
        selectedProposalId:
          state.selectedProposalId === id ? null : state.selectedProposalId,
      };
    }),

  setProposals: (proposals) =>
    set(() => {
      const newProposals = new Map<string, Proposal>();
      proposals.forEach((p) => newProposals.set(p.id, p));
      return { proposals: newProposals };
    }),

  selectProposal: (id) => set({ selectedProposalId: id }),

  confirmProposal: (id) =>
    set((state) => {
      const existing = state.proposals.get(id);
      if (!existing) return state;
      const newProposals = new Map(state.proposals);
      newProposals.set(id, { ...existing, status: 'CONFIRMED' });
      return { proposals: newProposals };
    }),

  rejectProposal: (id, _reason?: string) =>
    set((state) => {
      const existing = state.proposals.get(id);
      if (!existing) return state;
      const newProposals = new Map(state.proposals);
      newProposals.set(id, { ...existing, status: 'REJECTED' });
      return { proposals: newProposals };
    }),

  getActiveProposals: () => {
    const state = get();
    return Array.from(state.proposals.values()).filter(
      (p) => p.status === 'PROPOSED' || p.status === 'PENDING_CONFIRMATION'
    );
  },

  getProposalsArray: () => {
    const state = get();
    return Array.from(state.proposals.values());
  },

  reset: () => set({ proposals: new Map<string, Proposal>(), selectedProposalId: null }),
}));

export default useProposalStore;
