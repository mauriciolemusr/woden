import { create } from 'zustand';

type ConnectionStatus = 'connected' | 'connecting' | 'disconnected';
type BrokerStatus = 'connected' | 'disconnected' | 'expired' | 'checking';

interface UIState {
  connectionStatus: ConnectionStatus;
  setConnectionStatus: (status: ConnectionStatus) => void;

  brokerStatus: BrokerStatus;
  brokerExpiresAt: string | null;
  brokerAuthorizeUrl: string | null;
  setBrokerAuth: (status: BrokerStatus, expiresAt?: string | null, authorizeUrl?: string | null) => void;

  notification: { message: string; type: 'info' | 'success' | 'warning' | 'error' } | null;
  showNotification: (message: string, type: 'info' | 'success' | 'warning' | 'error') => void;
  clearNotification: () => void;

  isLoading: boolean;
  setLoading: (loading: boolean) => void;

  settingsOpen: boolean;
  openSettings: () => void;
  closeSettings: () => void;

  reset: () => void;
}

const initialState = {
  connectionStatus: 'disconnected' as ConnectionStatus,
  brokerStatus: 'checking' as BrokerStatus,
  brokerExpiresAt: null as string | null,
  brokerAuthorizeUrl: null as string | null,
  notification: null as UIState['notification'],
  isLoading: false,
  settingsOpen: false,
};

export const useUIStore = create<UIState>((set) => ({
  ...initialState,

  setConnectionStatus: (status) => set({ connectionStatus: status }),

  setBrokerAuth: (status, expiresAt, authorizeUrl) =>
    set({
      brokerStatus: status,
      brokerExpiresAt: expiresAt ?? null,
      brokerAuthorizeUrl: authorizeUrl ?? null,
    }),

  showNotification: (message, type) => set({ notification: { message, type } }),
  clearNotification: () => set({ notification: null }),

  setLoading: (loading) => set({ isLoading: loading }),

  openSettings: () => set({ settingsOpen: true }),
  closeSettings: () => set({ settingsOpen: false }),

  reset: () => set(initialState),
}));

export default useUIStore;
