'use client';

// Force dynamic rendering to prevent SSG issues with client-side stores
export const dynamic = 'force-dynamic';

import React, { useEffect, useCallback } from 'react';
import { TerminalPanel } from '@/components/shared/TerminalPanel';
import { TerminalText } from '@/components/shared/TerminalText';
import { LogViewer } from '@/components/logs/LogViewer';
import { LogFilter } from '@/components/logs/LogFilter';
import { useLogStore, LogEntry, LogLevel, LogCategory } from '@/stores/logStore';
import { useWebSocket } from '@/hooks/useWebSocket';
import type { WSMessage } from '@/types/websocket';

/**
 * LogsPage - Real-time log viewer
 * Displays streaming logs with filtering and export capabilities
 */
export default function LogsPage() {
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

  const { isConnected, subscribe, unsubscribe } = useWebSocket({
    onMessage: handleWebSocketMessage,
  });

  // Handle incoming WebSocket messages
  function handleWebSocketMessage(message: WSMessage) {
    if (message.type === 'log.entry') {
      const logData = message.data;
      addLog({
        id: `log_${Date.now()}_${Math.random().toString(36).substr(2, 6)}`,
        level: logData.level as LogLevel,
        category: logData.category as LogCategory,
        message: logData.message,
        timestamp: logData.timestamp,
      });
    }
  }

  // Subscribe to logs channel on mount
  useEffect(() => {
    if (isConnected) {
      subscribe(['logs']);
    }
    return () => {
      if (isConnected) {
        unsubscribe(['logs']);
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

  // Handle log click (show details)
  const handleLogClick = useCallback((log: LogEntry) => {
    console.log('Log details:', log);
    // Could open a modal with full log details including metadata
  }, []);

  const filteredLogs = getFilteredLogs();

  return (
    <div className="logs-page">
        <div className="logs-content">
          {/* Filter Panel */}
          <div className="filter-panel">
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
            <TerminalPanel title="STATUS">
              <div className="status-info">
                <div className="status-row">
                  <TerminalText dim>Stream:</TerminalText>
                  <TerminalText variant={isPaused ? 'warning' : 'green'}>
                    {isPaused ? 'PAUSED' : 'LIVE'}
                  </TerminalText>
                </div>
                <div className="status-row">
                  <TerminalText dim>Connection:</TerminalText>
                  <TerminalText variant={isConnected ? 'green' : 'loss'}>
                    {isConnected ? 'CONNECTED' : 'DISCONNECTED'}
                  </TerminalText>
                </div>
                <div className="status-row">
                  <TerminalText dim>Buffer:</TerminalText>
                  <TerminalText>{logs.length} / 1000</TerminalText>
                </div>
              </div>
            </TerminalPanel>
          </div>

          {/* Log Viewer */}
          <div className="viewer-panel">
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
          .logs-page {
          flex: 1;
          display: flex;
          flex-direction: column;
          overflow: hidden;
        }

        .logs-content {
          flex: 1;
          display: grid;
          grid-template-columns: 280px 1fr;
          gap: 1rem;
          padding: 1rem;
          overflow: hidden;
        }

        .filter-panel {
          display: flex;
          flex-direction: column;
          gap: 1rem;
          overflow: auto;
        }

        .viewer-panel {
          display: flex;
          flex-direction: column;
          overflow: hidden;
        }

        .viewer-panel :global(.terminal-panel) {
          display: flex;
          flex-direction: column;
          flex: 1;
          overflow: hidden;
        }

        .viewer-panel :global(.terminal-panel-content) {
          flex: 1;
          overflow: hidden;
          padding: 0;
        }

        .log-container {
          height: 100%;
          overflow: hidden;
        }

        .status-info {
          display: flex;
          flex-direction: column;
          gap: 0.375rem;
        }

        .status-row {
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
        `}</style>
    </div>
  );
}
