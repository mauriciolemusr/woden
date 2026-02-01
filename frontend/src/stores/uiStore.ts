import { create } from 'zustand';
import type { TradingMode } from '@/types/trading';

type ConnectionStatus = 'connected' | 'connecting' | 'disconnected';

// Tab mapping: 1=dash, 2=pos, 3=hist, 4=prop, 5=strat, 6=conf, 7=logs
export type TabNumber = 1 | 2 | 3 | 4 | 5 | 6 | 7;
export type TabName = 'dashboard' | 'positions' | 'history' | 'proposals' | 'strategy' | 'config' | 'logs';

export const TAB_MAP: Record<TabNumber, TabName> = {
  1: 'dashboard',
  2: 'positions',
  3: 'history',
  4: 'proposals',
  5: 'strategy',
  6: 'config',
  7: 'logs',
};

export const TAB_REVERSE_MAP: Record<TabName, TabNumber> = {
  dashboard: 1,
  positions: 2,
  history: 3,
  proposals: 4,
  strategy: 5,
  config: 6,
  logs: 7,
};

interface UIState {
  // Active tab (1-7)
  activeTab: TabNumber;
  setTab: (tab: TabNumber) => void;

  // Selected index for list navigation
  selectedIndex: number;
  setSelectedIndex: (index: number) => void;

  // Command mode (: prefix)
  commandMode: boolean;
  toggleCommandMode: () => void;
  setCommandMode: (enabled: boolean) => void;

  // Help visibility
  helpVisible: boolean;
  toggleHelp: () => void;
  setHelpVisible: (visible: boolean) => void;

  // Trading mode
  tradingMode: TradingMode;
  setTradingMode: (mode: TradingMode) => void;

  // WebSocket connection status
  connectionStatus: ConnectionStatus;
  setConnectionStatus: (status: ConnectionStatus) => void;

  // Vim mode
  isVimMode: boolean;
  setVimMode: (enabled: boolean) => void;

  // Command buffer for : mode
  commandBuffer: string;
  setCommandBuffer: (buffer: string) => void;

  // Current view/tab (string version for compatibility)
  currentView: TabName;
  setCurrentView: (view: TabName) => void;

  // Modal state
  isModalOpen: boolean;
  modalContent: string | null;
  openModal: (content: string) => void;
  closeModal: () => void;

  // Notification
  notification: { message: string; type: 'info' | 'success' | 'warning' | 'error' } | null;
  showNotification: (message: string, type: 'info' | 'success' | 'warning' | 'error') => void;
  clearNotification: () => void;

  // Loading state
  isLoading: boolean;
  setLoading: (loading: boolean) => void;

  // Sidebar collapsed state (if applicable)
  isSidebarCollapsed: boolean;
  toggleSidebar: () => void;

  // Sidebar width
  sidebarWidth: number;
  setSidebarWidth: (width: number) => void;

  // Helper to get current tab name
  getTabName: () => TabName;

  reset: () => void;
}

const initialState = {
  activeTab: 1 as TabNumber,
  selectedIndex: 0,
  commandMode: false,
  helpVisible: false,
  tradingMode: 'SUPERVISED' as TradingMode,
  connectionStatus: 'disconnected' as ConnectionStatus,
  isVimMode: true,
  commandBuffer: '',
  currentView: 'dashboard' as TabName,
  isModalOpen: false,
  modalContent: null,
  notification: null,
  isLoading: false,
  isSidebarCollapsed: false,
  sidebarWidth: 280,
};

export const useUIStore = create<UIState>((set, get) => ({
  ...initialState,

  // Tab management
  setTab: (tab) =>
    set({
      activeTab: tab,
      currentView: TAB_MAP[tab],
      selectedIndex: 0, // Reset selection when changing tabs
    }),

  setSelectedIndex: (index) => set({ selectedIndex: index }),

  toggleCommandMode: () => set((state) => ({ commandMode: !state.commandMode })),
  setCommandMode: (enabled) => set({ commandMode: enabled }),

  toggleHelp: () => set((state) => ({ helpVisible: !state.helpVisible })),
  setHelpVisible: (visible) => set({ helpVisible: visible }),

  setTradingMode: (mode) => set({ tradingMode: mode }),

  setConnectionStatus: (status) => set({ connectionStatus: status }),

  setVimMode: (enabled) => set({ isVimMode: enabled }),

  setCommandBuffer: (buffer) => set({ commandBuffer: buffer }),

  setCurrentView: (view) =>
    set({
      currentView: view,
      activeTab: TAB_REVERSE_MAP[view],
      selectedIndex: 0,
    }),

  openModal: (content) => set({ isModalOpen: true, modalContent: content }),
  closeModal: () => set({ isModalOpen: false, modalContent: null }),

  showNotification: (message, type) => set({ notification: { message, type } }),
  clearNotification: () => set({ notification: null }),

  setLoading: (loading) => set({ isLoading: loading }),

  toggleSidebar: () => set((state) => ({ isSidebarCollapsed: !state.isSidebarCollapsed })),

  setSidebarWidth: (width) => set({ sidebarWidth: width }),

  getTabName: () => {
    const state = get();
    return TAB_MAP[state.activeTab];
  },

  reset: () => set(initialState),
}));

export default useUIStore;
