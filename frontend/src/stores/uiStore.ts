import { create } from 'zustand';

type ConnectionStatus = 'connected' | 'connecting' | 'disconnected';

interface UIState {
  connectionStatus: ConnectionStatus;
  setConnectionStatus: (status: ConnectionStatus) => void;

  notification: { message: string; type: 'info' | 'success' | 'warning' | 'error' } | null;
  showNotification: (message: string, type: 'info' | 'success' | 'warning' | 'error') => void;
  clearNotification: () => void;

  isLoading: boolean;
  setLoading: (loading: boolean) => void;

  reset: () => void;
}

const initialState = {
  connectionStatus: 'disconnected' as ConnectionStatus,
  notification: null as UIState['notification'],
  isLoading: false,
};

export const useUIStore = create<UIState>((set) => ({
  ...initialState,

  setConnectionStatus: (status) => set({ connectionStatus: status }),

  showNotification: (message, type) => set({ notification: { message, type } }),
  clearNotification: () => set({ notification: null }),

  setLoading: (loading) => set({ isLoading: loading }),

  reset: () => set(initialState),
}));

export default useUIStore;
