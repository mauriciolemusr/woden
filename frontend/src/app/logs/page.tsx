'use client';

import React, { useEffect, useCallback } from 'react';
import { TerminalFrame } from '@/components/layout/TerminalFrame';
import { Header } from '@/components/layout/Header';
import { Navigation } from '@/components/layout/Navigation';
import { StatusBar } from '@/components/layout/StatusBar';
import { TerminalPanel } from '@/components/shared/TerminalPanel';
import { TerminalText } from '@/components/shared/TerminalText';
import { LogViewer } from '@/components/logs/LogViewer';
import { LogFilter } from '@/components/logs/LogFilter';
import { useLogStore, LogEntry, LogLevel, LogCategory } from '@/stores/logStore';
import { useWebSocket } from '@/hooks/useWebSocket';
import type { WSMessage } from '@/types/websocket';

// Generate mock logs for demonstration
function generateMockLogs(count: number): LogEntry[] {
  const levels: LogLevel[] = ['DEBUG', 'INFO', 'WARN', 'ERROR'];
  const categories: LogCategory[] = ['SYSTEM', 'TRADING', 'AI', 'BROKER', 'MESSAGING', 'EVOLUTION'];

  const messages = [
    { level: 'INFO', category: 'SYSTEM', message: 'WebSocket connection established' },
    { level: 'DEBUG', category: 'AI', message: 'Sending market analysis request for AAPL' },
    { level: 'INFO', category: 'AI', message: 'Received analysis response in 1.2s' },
    { level: 'INFO', category: 'TRADING', message: 'New proposal generated: BUY NVDA 50 @ $892.40' },
    { level: 'WARN', category: 'BROKER', message: 'Rate limit approaching (45/50 requests)' },
    { level: 'INFO', category: 'MESSAGING', message: 'Proposal notification sent via WhatsApp' },
    { level: 'DEBUG', category: 'TRADING', message: 'Calculating position size for NVDA' },
    { level: 'INFO', category: 'TRADING', message: 'User confirmed proposal via WhatsApp' },
    { level: 'INFO', category: 'BROKER', message: 'Order submitted: Buy 50 NVDA @ Market' },
    { level: 'INFO', category: 'BROKER', message: 'Order filled: 50 NVDA @ $892.35' },
    { level: 'INFO', category: 'TRADING', message: 'Stop loss set at $870.00 (-2.5%)' },
    { level: 'DEBUG', category: 'EVOLUTION', message: 'Recording trade for pattern analysis' },
    { level: 'INFO', category: 'EVOLUTION', message: 'Updated momentum_breakout confidence: 71%' },
    { level: 'WARN', category: 'TRADING', message: 'Daily loss at 60% of limit ($1,500/$2,500)' },
    { level: 'ERROR', category: 'BROKER', message: 'Connection timeout - retrying in 3s' },
    { level: 'INFO', category: 'SYSTEM', message: 'Broker connection restored' },
    { level: 'DEBUG', category: 'AI', message: 'Caching market data for GOOGL' },
    { level: 'INFO', category: 'TRADING', message: 'Position closed: MSFT +$312.50 (+1.2%)' },
  ];

  const logs: LogEntry[] = [];
  const now = Date.now();

  for (let i = 0; i < count; i++) {
    const msgData = messages[Math.floor(Math.random() * messages.length)];
    logs.push({
      id: `log_${now - i * 1000}_${Math.random().toString(36).substr(2, 6)}`,
      level: msgData.level as LogLevel,
      category: msgData.category as LogCategory,
      message: msgData.message,
      timestamp: new Date(now - i * (1000 + Math.random() * 5000)).toISOString(),
    });
  }

  return logs.reverse(); // Oldest first
}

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
    setLogs,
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

  // Load mock logs on mount for demonstration
  useEffect(() => {
    if (logs.length === 0) {
      const mockLogs = generateMockLogs(50);
      setLogs(mockLogs);

      // Simulate live log streaming
      const interval = setInterval(() => {
        const messages = [
          { level: 'DEBUG' as LogLevel, category: 'SYSTEM' as LogCategory, message: 'Health check passed' },
          { level: 'INFO' as LogLevel, category: 'AI' as LogCategory, message: 'Market analysis cycle completed' },
          { level: 'DEBUG' as LogLevel, category: 'BROKER' as LogCategory, message: 'Quote update received' },
        ];
        const msg = messages[Math.floor(Math.random() * messages.length)];
        addLog({
          id: `log_${Date.now()}_${Math.random().toString(36).substr(2, 6)}`,
          level: msg.level,
          category: msg.category,
          message: msg.message,
          timestamp: new Date().toISOString(),
        });
      }, 3000);

      return () => clearInterval(interval);
    }
  }, [logs.length, setLogs, addLog]);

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
    <TerminalFrame>
      <Header />
      <Navigation />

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
      </div>

      <StatusBar />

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
    </TerminalFrame>
  );
}
