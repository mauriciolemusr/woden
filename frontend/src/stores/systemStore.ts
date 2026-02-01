import { create } from 'zustand';
import type { Alert, TradingMode } from '@/types/trading';

interface SystemStatus {
  brokerConnected: boolean;
  claudeConnected: boolean;
  wsConnected: boolean;
  messagingConnected: boolean;
  tradingMode: TradingMode;
}

interface SystemState {
  // Connection status
  brokerConnected: boolean;
  claudeConnected: boolean;
  wsConnected: boolean;
  messagingConnected: boolean;
  tradingMode: TradingMode;

  // Alerts
  alerts: Alert[];

  // Actions
  updateStatus: (status: Partial<SystemStatus>) => void;
  addAlert: (alert: Alert) => void;
  removeAlert: (id: string) => void;
  clearAlerts: () => void;
  reset: () => void;
}

const initialState = {
  brokerConnected: false,
  claudeConnected: false,
  wsConnected: false,
  messagingConnected: false,
  tradingMode: 'SUPERVISED' as TradingMode,
  alerts: [],
};

export const useSystemStore = create<SystemState>((set) => ({
  ...initialState,

  updateStatus: (status) =>
    set((state) => ({
      ...state,
      ...status,
    })),

  addAlert: (alert) =>
    set((state) => ({
      alerts: [alert, ...state.alerts].slice(0, 100), // Keep last 100
    })),

  removeAlert: (id) =>
    set((state) => ({
      alerts: state.alerts.filter((a) => a.id !== id),
    })),

  clearAlerts: () => set({ alerts: [] }),

  reset: () => set(initialState),
}));

export default useSystemStore;
