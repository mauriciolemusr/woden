'use client';

import React from 'react';
import { useSystemStore } from '@/stores/systemStore';
import { TerminalPanel } from '@/components/shared/TerminalPanel';
import { TerminalText } from '@/components/shared/TerminalText';

interface StatusIndicatorProps {
  label: string;
  connected: boolean;
  status: string;
}

/**
 * StatusIndicator - Single status line with dot and label
 */
function StatusIndicator({ label, connected, status }: StatusIndicatorProps) {
  return (
    <div className="status-row">
      <span className={`status-dot ${connected ? 'connected' : 'disconnected'}`} />
      <TerminalText dim className="label">{label}</TerminalText>
      <TerminalText variant={connected ? 'green' : 'loss'} className="status">
        {status}
      </TerminalText>
      <style jsx>{`
        .status-row {
          display: flex;
          align-items: center;
          gap: 0.5rem;
          padding: 0.25rem 0;
        }
        .status-dot {
          width: 8px;
          height: 8px;
          border-radius: 50%;
        }
        .status-dot.connected {
          background-color: var(--terminal-green, #00ff41);
          box-shadow: 0 0 6px var(--terminal-green, #00ff41);
          animation: pulse 2s infinite;
        }
        .status-dot.disconnected {
          background-color: var(--color-loss, #ff3333);
          box-shadow: 0 0 6px var(--color-loss, #ff3333);
        }
        @keyframes pulse {
          0%, 100% { opacity: 1; }
          50% { opacity: 0.6; }
        }
        :global(.status-row .label) {
          flex: 1;
        }
        :global(.status-row .status) {
          font-size: 0.75rem;
          font-weight: 600;
          min-width: 60px;
          text-align: right;
        }
      `}</style>
    </div>
  );
}

/**
 * SystemStatus - Shows connection status for E*Trade, Claude, WS, Messaging
 */
export function SystemStatus() {
  const brokerConnected = useSystemStore((state) => state.brokerConnected);
  const claudeConnected = useSystemStore((state) => state.claudeConnected);
  const wsConnected = useSystemStore((state) => state.wsConnected);
  const messagingConnected = useSystemStore((state) => state.messagingConnected);

  const getStatusText = (connected: boolean, type: string) => {
    switch (type) {
      case 'broker':
        return connected ? 'CONN' : 'DISC';
      case 'claude':
        return connected ? 'READY' : 'OFFLINE';
      case 'ws':
        return connected ? 'STREAM' : 'DISC';
      case 'messaging':
        return connected ? 'ACTIVE' : 'DISC';
      default:
        return connected ? 'OK' : 'ERR';
    }
  };

  return (
    <TerminalPanel title="SYSTEM STATUS">
      <div className="status-container">
        <StatusIndicator
          label="E*Trade"
          connected={brokerConnected}
          status={getStatusText(brokerConnected, 'broker')}
        />
        <StatusIndicator
          label="Claude"
          connected={claudeConnected}
          status={getStatusText(claudeConnected, 'claude')}
        />
        <StatusIndicator
          label="WebSocket"
          connected={wsConnected}
          status={getStatusText(wsConnected, 'ws')}
        />
        <StatusIndicator
          label="Messaging"
          connected={messagingConnected}
          status={getStatusText(messagingConnected, 'messaging')}
        />
      </div>
      <style jsx>{`
        .status-container {
          display: flex;
          flex-direction: column;
        }
      `}</style>
    </TerminalPanel>
  );
}

export default SystemStatus;
