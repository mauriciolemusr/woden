import { create } from 'zustand';

export type LogLevel = 'DEBUG' | 'INFO' | 'WARN' | 'ERROR';
export type LogCategory = 'SYSTEM' | 'TRADING' | 'AI' | 'BROKER' | 'MESSAGING' | 'EVOLUTION';

export interface LogEntry {
  id: string;
  level: LogLevel;
  category: LogCategory;
  message: string;
  timestamp: string;
  metadata?: Record<string, unknown>;
}

export interface LogFilter {
  levels: LogLevel[];
  categories: LogCategory[];
  searchQuery: string;
  startTime?: string;
  endTime?: string;
}

interface LogState {
  logs: LogEntry[];
  filter: LogFilter;
  isStreaming: boolean;
  isPaused: boolean;
  maxLogs: number;

  // Actions
  addLog: (log: LogEntry) => void;
  setLogs: (logs: LogEntry[]) => void;
  clearLogs: () => void;
  setFilter: (filter: Partial<LogFilter>) => void;
  resetFilter: () => void;
  toggleLevel: (level: LogLevel) => void;
  toggleCategory: (category: LogCategory) => void;
  setSearchQuery: (query: string) => void;
  setStreaming: (streaming: boolean) => void;
  togglePause: () => void;
  getFilteredLogs: () => LogEntry[];
  exportLogs: () => string;
  reset: () => void;
}

const defaultFilter: LogFilter = {
  levels: ['DEBUG', 'INFO', 'WARN', 'ERROR'],
  categories: ['SYSTEM', 'TRADING', 'AI', 'BROKER', 'MESSAGING', 'EVOLUTION'],
  searchQuery: '',
};

const initialState = {
  logs: [],
  filter: defaultFilter,
  isStreaming: true,
  isPaused: false,
  maxLogs: 1000,
};

export const useLogStore = create<LogState>((set, get) => ({
  ...initialState,

  addLog: (log) =>
    set((state) => {
      if (state.isPaused) return state;
      const newLogs = [log, ...state.logs].slice(0, state.maxLogs);
      return { logs: newLogs };
    }),

  setLogs: (logs) => set({ logs }),

  clearLogs: () => set({ logs: [] }),

  setFilter: (filter) =>
    set((state) => ({
      filter: { ...state.filter, ...filter },
    })),

  resetFilter: () => set({ filter: defaultFilter }),

  toggleLevel: (level) =>
    set((state) => {
      const levels = state.filter.levels.includes(level)
        ? state.filter.levels.filter((l) => l !== level)
        : [...state.filter.levels, level];
      return { filter: { ...state.filter, levels } };
    }),

  toggleCategory: (category) =>
    set((state) => {
      const categories = state.filter.categories.includes(category)
        ? state.filter.categories.filter((c) => c !== category)
        : [...state.filter.categories, category];
      return { filter: { ...state.filter, categories } };
    }),

  setSearchQuery: (query) =>
    set((state) => ({
      filter: { ...state.filter, searchQuery: query },
    })),

  setStreaming: (streaming) => set({ isStreaming: streaming }),

  togglePause: () => set((state) => ({ isPaused: !state.isPaused })),

  getFilteredLogs: () => {
    const state = get();
    return state.logs.filter((log) => {
      // Level filter
      if (!state.filter.levels.includes(log.level)) return false;

      // Category filter
      if (!state.filter.categories.includes(log.category)) return false;

      // Search query filter
      if (state.filter.searchQuery) {
        const query = state.filter.searchQuery.toLowerCase();
        const matchesMessage = log.message.toLowerCase().includes(query);
        const matchesCategory = log.category.toLowerCase().includes(query);
        if (!matchesMessage && !matchesCategory) return false;
      }

      // Time range filter
      if (state.filter.startTime) {
        if (new Date(log.timestamp) < new Date(state.filter.startTime)) return false;
      }
      if (state.filter.endTime) {
        if (new Date(log.timestamp) > new Date(state.filter.endTime)) return false;
      }

      return true;
    });
  },

  exportLogs: () => {
    const state = get();
    const filteredLogs = state.getFilteredLogs();
    const exportData = filteredLogs.map((log) => ({
      timestamp: log.timestamp,
      level: log.level,
      category: log.category,
      message: log.message,
      metadata: log.metadata,
    }));
    return JSON.stringify(exportData, null, 2);
  },

  reset: () => set(initialState),
}));

export default useLogStore;
