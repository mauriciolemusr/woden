'use client';

import { useMemo } from 'react';
import { useLogStore, LogEntry, LogLevel, LogCategory, LogFilter } from '@/stores/logStore';
import { useSystemStore } from '@/stores/systemStore';
import type { Alert, TradingMode } from '@/types/trading';

export interface LogStats {
  totalLogs: number;
  debugCount: number;
  infoCount: number;
  warnCount: number;
  errorCount: number;
  filteredCount: number;
}

export interface ConnectionStatus {
  brokerConnected: boolean;
  claudeConnected: boolean;
  wsConnected: boolean;
  messagingConnected: boolean;
  allConnected: boolean;
  connectedCount: number;
  totalConnections: number;
}

export interface SystemPageData {
  // Log data
  logs: LogEntry[];
  filteredLogs: LogEntry[];
  filter: LogFilter;
  isPaused: boolean;
  isStreaming: boolean;
  logStats: LogStats;

  // System status
  connectionStatus: ConnectionStatus;
  tradingMode: TradingMode;

  // Alerts
  alerts: Alert[];
  activeAlerts: Alert[];
  hasAlerts: boolean;

  // Computed values
  isHealthy: boolean;
  hasErrors: boolean;
  hasWarnings: boolean;
}

/**
 * useSystemPageData - Composite hook for SYSTEM page
 * Aggregates logs, system status, and connection information
 */
export function useSystemPageData(): SystemPageData {
  // Log store
  const logs = useLogStore((state) => state.logs);
  const filter = useLogStore((state) => state.filter);
  const isPaused = useLogStore((state) => state.isPaused);
  const isStreaming = useLogStore((state) => state.isStreaming);
  const getFilteredLogs = useLogStore((state) => state.getFilteredLogs);

  // System store
  const brokerConnected = useSystemStore((state) => state.brokerConnected);
  const claudeConnected = useSystemStore((state) => state.claudeConnected);
  const wsConnected = useSystemStore((state) => state.wsConnected);
  const messagingConnected = useSystemStore((state) => state.messagingConnected);
  const tradingMode = useSystemStore((state) => state.tradingMode);
  const alerts = useSystemStore((state) => state.alerts);

  // Memoized: filtered logs
  const filteredLogs = useMemo(() => getFilteredLogs(), [getFilteredLogs]);

  // Computed: log statistics
  const logStats = useMemo((): LogStats => {
    return {
      totalLogs: logs.length,
      debugCount: logs.filter((l) => l.level === 'DEBUG').length,
      infoCount: logs.filter((l) => l.level === 'INFO').length,
      warnCount: logs.filter((l) => l.level === 'WARN').length,
      errorCount: logs.filter((l) => l.level === 'ERROR').length,
      filteredCount: filteredLogs.length,
    };
  }, [logs, filteredLogs]);

  // Computed: connection status
  const connectionStatus = useMemo((): ConnectionStatus => {
    const connections = [brokerConnected, claudeConnected, wsConnected, messagingConnected];
    const connectedCount = connections.filter(Boolean).length;
    return {
      brokerConnected,
      claudeConnected,
      wsConnected,
      messagingConnected,
      allConnected: connectedCount === 4,
      connectedCount,
      totalConnections: 4,
    };
  }, [brokerConnected, claudeConnected, wsConnected, messagingConnected]);

  // Computed: active alerts (non-dismissed, last 24h)
  const activeAlerts = useMemo(() => {
    const oneDayAgo = Date.now() - 24 * 60 * 60 * 1000;
    return alerts.filter((alert) => {
      const alertTime = new Date(alert.timestamp).getTime();
      return alertTime > oneDayAgo;
    });
  }, [alerts]);

  // Computed: system health indicators
  const hasErrors = logStats.errorCount > 0;
  const hasWarnings = logStats.warnCount > 0;
  const isHealthy = connectionStatus.allConnected && !hasErrors;

  return {
    logs,
    filteredLogs,
    filter,
    isPaused,
    isStreaming,
    logStats,
    connectionStatus,
    tradingMode,
    alerts,
    activeAlerts,
    hasAlerts: activeAlerts.length > 0,
    isHealthy,
    hasErrors,
    hasWarnings,
  };
}

export default useSystemPageData;
