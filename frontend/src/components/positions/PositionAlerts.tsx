'use client';

import React from 'react';
import { useSystemStore } from '@/stores/systemStore';
import { TerminalPanel } from '@/components/shared/TerminalPanel';
import { TerminalText } from '@/components/shared/TerminalText';
import type { Alert, Position } from '@/types/trading';

interface PositionAlertsProps {
  selectedPosition?: Position | null;
}

/**
 * AlertItem - Single alert display
 */
function AlertItem({ alert }: { alert: Alert }) {
  const formatTime = (timestamp: string) => {
    const date = new Date(timestamp);
    return date.toLocaleTimeString('en-US', {
      hour: '2-digit',
      minute: '2-digit',
      hour12: false,
    });
  };

  const getVariant = () => {
    switch (alert.level) {
      case 'error':
        return 'loss';
      case 'warning':
        return 'warning';
      default:
        return 'green';
    }
  };

  const getTypeIcon = () => {
    switch (alert.type) {
      case 'STOP':
        return '⚠';
      case 'PRICE':
        return '📊';
      case 'SIGNAL':
        return '📡';
      case 'SYSTEM':
        return '⚙';
      default:
        return '•';
    }
  };

  return (
    <div className="alert-item">
      <span className="alert-icon">{getTypeIcon()}</span>
      <div className="alert-content">
        <div className="alert-header">
          {alert.symbol && (
            <TerminalText variant="amber" className="alert-symbol">
              {alert.symbol}
            </TerminalText>
          )}
          <TerminalText variant={getVariant()} className="alert-message">
            {alert.message}
          </TerminalText>
        </div>
        <TerminalText dim className="alert-time">
          {formatTime(alert.timestamp)}
        </TerminalText>
      </div>
      <style jsx>{`
        .alert-item {
          display: flex;
          align-items: flex-start;
          gap: 0.5rem;
          padding: 0.5rem;
          border-bottom: 1px solid rgba(51, 51, 51, 0.5);
        }
        .alert-item:last-child {
          border-bottom: none;
        }
        .alert-icon {
          font-size: 0.85rem;
          flex-shrink: 0;
        }
        .alert-content {
          flex: 1;
          min-width: 0;
        }
        .alert-header {
          display: flex;
          gap: 0.5rem;
          align-items: center;
          font-size: 0.85rem;
        }
        :global(.alert-symbol) {
          font-weight: 600;
        }
        :global(.alert-message) {
          flex: 1;
        }
        :global(.alert-time) {
          font-size: 0.7rem;
          margin-top: 0.25rem;
        }
      `}</style>
    </div>
  );
}

/**
 * PositionAlerts - Panel showing signals and alerts for positions
 */
export function PositionAlerts({ selectedPosition }: PositionAlertsProps) {
  const alerts = useSystemStore((state) => state.alerts);

  // Filter alerts for selected position or show all
  const filteredAlerts = selectedPosition
    ? alerts.filter((a) => a.symbol === selectedPosition.symbol)
    : alerts.filter((a) => a.type !== 'SYSTEM').slice(0, 10);

  const title = selectedPosition
    ? `ALERTS: ${selectedPosition.symbol}`
    : 'POSITION ALERTS';

  return (
    <TerminalPanel title={title}>
      <div className="alerts-container">
        {filteredAlerts.length === 0 ? (
          <div className="no-alerts">
            <TerminalText dim>
              {selectedPosition
                ? `No alerts for ${selectedPosition.symbol}`
                : 'No active alerts'}
            </TerminalText>
          </div>
        ) : (
          filteredAlerts.map((alert) => (
            <AlertItem key={alert.id} alert={alert} />
          ))
        )}
      </div>

      {/* Quick position actions if selected */}
      {selectedPosition && (
        <div className="position-actions">
          <div className="action-separator" />
          <div className="actions-row">
            <TerminalText dim>Actions:</TerminalText>
            <span className="action-hint">
              <kbd>c</kbd> Close
            </span>
            <span className="action-hint">
              <kbd>s</kbd> Set Stop
            </span>
            <span className="action-hint">
              <kbd>t</kbd> Take Profit
            </span>
          </div>
        </div>
      )}

      <style jsx>{`
        .alerts-container {
          max-height: 200px;
          overflow-y: auto;
        }
        .no-alerts {
          text-align: center;
          padding: 1.5rem;
        }
        .position-actions {
          margin-top: 0.75rem;
        }
        .action-separator {
          border-top: 1px solid var(--border-color, #333333);
          margin-bottom: 0.75rem;
        }
        .actions-row {
          display: flex;
          align-items: center;
          gap: 1rem;
          font-size: 0.75rem;
        }
        .action-hint {
          display: flex;
          align-items: center;
          gap: 0.25rem;
          color: var(--text-primary, #e0e0e0);
        }
        .action-hint kbd {
          padding: 2px 6px;
          background-color: var(--bg-tertiary, #1a1a1a);
          border: 1px solid var(--border-color, #333333);
          border-radius: 3px;
          color: var(--terminal-amber, #ffb000);
          font-size: 0.7rem;
        }
      `}</style>
    </TerminalPanel>
  );
}

export default PositionAlerts;
