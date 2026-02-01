'use client';

// Force dynamic rendering to prevent SSG issues with client-side stores
export const dynamic = 'force-dynamic';

import React, { useEffect, useCallback } from 'react';
import { TerminalPanel } from '@/components/shared/TerminalPanel';
import { TerminalText } from '@/components/shared/TerminalText';
import { LogViewer } from '@/components/logs/LogViewer';
import { LogFilter } from '@/components/logs/LogFilter';
import { WodenStatus } from '@/components/status/WodenStatus';
import { useLogStore, LogEntry, LogLevel, LogCategory } from '@/stores/logStore';
import { useSystemStore } from '@/stores/systemStore';
import { useWebSocket } from '@/hooks/useWebSocket';
import type { WSMessage } from '@/types/websocket';

/**
 * SystemPage - System monitoring with logs and Woden status
 * Consolidates logs and system status into a single view
 */
export default function SystemPage() {
  const {
    logs,
    filter,
    isPaused,
    addLog,
    clearLogs,
    toggleLevel,
    toggleCategory,
    setSearchQuery,
    resetFilter,
    togglePause,
    getFilteredLogs,
    exportLogs,
  } = useLogStore();

  const updateStatus = useSystemStore((state) => state.updateStatus);

  const handleMessage = (message: WSMessage) => {
    switch (message.type) {
      case 'log.entry':
        addLog({
          id: `log_${Date.now()}_${Math.random().toString(36).substr(2, 6)}`,
          level: message.data.level as LogLevel,
          category: message.data.category as LogCategory,
          message: message.data.message,
          timestamp: message.data.timestamp,
        });
        break;
      case 'system.status':
        updateStatus({
          brokerConnected: message.data.brokerConnected,
          claudeConnected: message.data.claudeConnected,
          wsConnected: message.data.wsConnected,
          messagingConnected: message.data.whatsappConnected,
          tradingMode: message.data.tradingMode,
        });
        break;
    }
  };

  const { isConnected, subscribe, unsubscribe } = useWebSocket({
    onMessage: handleMessage,
    onConnect: () => {
      updateStatus({ wsConnected: true });
    },
    onDisconnect: () => {
      updateStatus({ wsConnected: false });
    },
  });

  // Subscribe to channels on mount
  useEffect(() => {
    if (isConnected) {
      subscribe(['logs', 'system']);
    }
    return () => {
      if (isConnected) {
        unsubscribe(['logs', 'system']);
      }
    };
  }, [isConnected, subscribe, unsubscribe]);

  // Handle export
  const handleExport = useCallback(() => {
    const exportData = exportLogs();
    const blob = new Blob([exportData], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `woden-logs-${new Date().toISOString().slice(0, 10)}.json`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  }, [exportLogs]);

  // Handle log click
  const handleLogClick = useCallback((log: LogEntry) => {
    console.log('Log details:', log);
  }, []);

  const filteredLogs = getFilteredLogs();

  return (
    <div className="system-page">
      <div className="system-content">
        {/* Left: Woden Status + Log Filter */}
        <div className="status-panel">
          <WodenStatus />

          {/* Log Filter */}
          <LogFilter
            filter={filter}
            onToggleLevel={toggleLevel}
            onToggleCategory={toggleCategory}
            onSearchChange={setSearchQuery}
            onReset={resetFilter}
            onExport={handleExport}
            onClear={clearLogs}
            isPaused={isPaused}
            onTogglePause={togglePause}
            logCount={logs.length}
            filteredCount={filteredLogs.length}
          />

          {/* Connection Status */}
          <TerminalPanel title="CONNECTION">
            <div className="connection-info">
              <div className="connection-row">
                <TerminalText dim>Stream:</TerminalText>
                <TerminalText variant={isPaused ? 'warning' : 'green'}>
                  {isPaused ? 'PAUSED' : 'LIVE'}
                </TerminalText>
              </div>
              <div className="connection-row">
                <TerminalText dim>WebSocket:</TerminalText>
                <TerminalText variant={isConnected ? 'green' : 'loss'}>
                  {isConnected ? 'CONNECTED' : 'DISCONNECTED'}
                </TerminalText>
              </div>
              <div className="connection-row">
                <TerminalText dim>Buffer:</TerminalText>
                <TerminalText>{logs.length} / 1000</TerminalText>
              </div>
            </div>
          </TerminalPanel>
        </div>

        {/* Right: Log Viewer */}
        <div className="logs-panel">
          <TerminalPanel
            title={`LOG STREAM ${isPaused ? '(PAUSED)' : ''}`}
            noPadding
          >
            <div className="log-container">
              <LogViewer
                logs={filteredLogs}
                autoScroll={!isPaused}
                onLogClick={handleLogClick}
              />
            </div>
          </TerminalPanel>
        </div>
      </div>

      {/* Keyboard hints */}
      <div className="keyboard-bar">
        <span className="key-hint">
          <kbd>Space</kbd> Pause/Resume
        </span>
        <span className="key-hint">
          <kbd>/</kbd> Search
        </span>
        <span className="key-hint">
          <kbd>c</kbd> Clear
        </span>
        <span className="key-hint">
          <kbd>e</kbd> Export
        </span>
      </div>

      <style jsx>{`
        .system-page {
          flex: 1;
          display: flex;
          flex-direction: column;
          overflow: hidden;
        }

        .system-content {
          flex: 1;
          display: grid;
          grid-template-columns: 320px 1fr;
          gap: 1rem;
          padding: 1rem;
          overflow: hidden;
        }

        .status-panel {
          display: flex;
          flex-direction: column;
          gap: 1rem;
          overflow-y: auto;
        }

        .logs-panel {
          display: flex;
          flex-direction: column;
          overflow: hidden;
        }

        .logs-panel :global(.terminal-panel) {
          display: flex;
          flex-direction: column;
          flex: 1;
          overflow: hidden;
        }

        .logs-panel :global(.terminal-panel-content) {
          flex: 1;
          overflow: hidden;
          padding: 0;
        }

        .log-container {
          height: 100%;
          overflow: hidden;
        }

        .connection-info {
          display: flex;
          flex-direction: column;
          gap: 0.375rem;
        }

        .connection-row {
          display: flex;
          justify-content: space-between;
          font-size: 0.8125rem;
        }

        .keyboard-bar {
          display: flex;
          justify-content: center;
          gap: 1.5rem;
          padding: 0.5rem 1rem;
          background-color: var(--bg-secondary, #111111);
          border-top: 1px solid var(--border-color, #333333);
        }

        .key-hint {
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 0.75rem;
          color: var(--text-dim, #666666);
          display: flex;
          align-items: center;
          gap: 0.25rem;
        }

        .key-hint kbd {
          display: inline-block;
          padding: 0.125rem 0.375rem;
          font-size: 0.75rem;
          background-color: var(--bg-secondary, #111111);
          border: 1px solid var(--border-color, #333333);
          border-radius: 2px;
          color: var(--terminal-green, #00ff41);
        }

        @media (max-width: 768px) {
          .system-content {
            grid-template-columns: 1fr;
            grid-template-rows: auto 1fr;
          }

          .status-panel {
            max-height: 300px;
          }
        }
      `}</style>
    </div>
  );
}
