import { create } from 'zustand';
import type { TradingMode } from '@/types/trading';

type ConnectionStatus = 'connected' | 'connecting' | 'disconnected';

interface UIState {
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

  // Current view/tab
  currentView: string;
  setCurrentView: (view: string) => void;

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

  reset: () => void;
}

const initialState = {
  tradingMode: 'SUPERVISED' as TradingMode,
  connectionStatus: 'disconnected' as ConnectionStatus,
  isVimMode: true,
  commandBuffer: '',
  currentView: 'dashboard',
  isModalOpen: false,
  modalContent: null,
  notification: null,
  isLoading: false,
  isSidebarCollapsed: false,
};

export const useUIStore = create<UIState>((set) => ({
  ...initialState,

  setTradingMode: (mode) => set({ tradingMode: mode }),

  setConnectionStatus: (status) => set({ connectionStatus: status }),

  setVimMode: (enabled) => set({ isVimMode: enabled }),

  setCommandBuffer: (buffer) => set({ commandBuffer: buffer }),

  setCurrentView: (view) => set({ currentView: view }),

  openModal: (content) => set({ isModalOpen: true, modalContent: content }),
  closeModal: () => set({ isModalOpen: false, modalContent: null }),

  showNotification: (message, type) => set({ notification: { message, type } }),
  clearNotification: () => set({ notification: null }),

  setLoading: (loading) => set({ isLoading: loading }),

  toggleSidebar: () => set((state) => ({ isSidebarCollapsed: !state.isSidebarCollapsed })),

  reset: () => set(initialState),
}));

export default useUIStore;
