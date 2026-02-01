import { create } from 'zustand';

export interface Rule {
  id: string;
  text: string;
  type: 'risk' | 'timing' | 'execution' | 'strategy';
  active: boolean;
  createdAt: string;
  modifiedAt?: string;
}

export interface Strategy {
  name: string;
  confidence: number;
  totalTrades: number;
  wins: number;
  losses: number;
  avgWin: number;
  avgLoss: number;
  profitFactor: number;
  lastUpdated: string;
}

export interface EvolutionEvent {
  id: string;
  type: 'RULE_ADDED' | 'RULE_MODIFIED' | 'RULE_REMOVED' | 'TRAIT_ADJUSTED' | 'CONFIDENCE_UPDATED';
  description: string;
  timestamp: string;
  details?: Record<string, unknown>;
}

export interface Persona {
  name: string;
  version: number;
  traits: {
    riskTolerance: number;
    patience: number;
    adaptability: number;
    confidenceThreshold: number;
  };
  tradingStyle: {
    preferredTimeframe: string;
    maxPositions: number;
    positionSizePct: number;
    preferredSectors: string[];
  };
}

interface StrategyState {
  // Rules
  rules: Rule[];
  selectedRuleId: string | null;

  // Strategies
  strategies: Strategy[];

  // Evolution history
  evolutionHistory: EvolutionEvent[];

  // Persona
  persona: Persona | null;

  // Actions
  setRules: (rules: Rule[]) => void;
  addRule: (rule: Rule) => void;
  updateRule: (id: string, updates: Partial<Rule>) => void;
  removeRule: (id: string) => void;
  selectRule: (id: string | null) => void;
  toggleRuleActive: (id: string) => void;

  setStrategies: (strategies: Strategy[]) => void;
  updateStrategy: (name: string, updates: Partial<Strategy>) => void;

  setEvolutionHistory: (events: EvolutionEvent[]) => void;
  addEvolutionEvent: (event: EvolutionEvent) => void;

  setPersona: (persona: Persona) => void;
  updatePersonaTrait: (trait: keyof Persona['traits'], value: number) => void;

  reset: () => void;
}

const initialState = {
  rules: [],
  selectedRuleId: null,
  strategies: [],
  evolutionHistory: [],
  persona: null,
};

export const useStrategyStore = create<StrategyState>((set) => ({
  ...initialState,

  setRules: (rules) => set({ rules }),

  addRule: (rule) =>
    set((state) => ({
      rules: [...state.rules, rule],
    })),

  updateRule: (id, updates) =>
    set((state) => ({
      rules: state.rules.map((r) =>
        r.id === id ? { ...r, ...updates, modifiedAt: new Date().toISOString() } : r
      ),
    })),

  removeRule: (id) =>
    set((state) => ({
      rules: state.rules.filter((r) => r.id !== id),
      selectedRuleId: state.selectedRuleId === id ? null : state.selectedRuleId,
    })),

  selectRule: (id) => set({ selectedRuleId: id }),

  toggleRuleActive: (id) =>
    set((state) => ({
      rules: state.rules.map((r) =>
        r.id === id ? { ...r, active: !r.active, modifiedAt: new Date().toISOString() } : r
      ),
    })),

  setStrategies: (strategies) => set({ strategies }),

  updateStrategy: (name, updates) =>
    set((state) => ({
      strategies: state.strategies.map((s) =>
        s.name === name ? { ...s, ...updates } : s
      ),
    })),

  setEvolutionHistory: (events) => set({ evolutionHistory: events }),

  addEvolutionEvent: (event) =>
    set((state) => ({
      evolutionHistory: [event, ...state.evolutionHistory].slice(0, 100),
    })),

  setPersona: (persona) => set({ persona }),

  updatePersonaTrait: (trait, value) =>
    set((state) => ({
      persona: state.persona
        ? {
            ...state.persona,
            traits: { ...state.persona.traits, [trait]: value },
          }
        : null,
    })),

  reset: () => set(initialState),
}));

export default useStrategyStore;
