'use client';

import React from 'react';

type BadgeStatus = 'connected' | 'disconnected' | 'warning' | 'error';

interface TerminalBadgeProps {
  status: BadgeStatus;
  label?: string;
  className?: string;
  showDot?: boolean;
  size?: 'sm' | 'md' | 'lg';
}

/**
 * TerminalBadge - Status indicator badge with terminal styling
 * Shows a colored status dot and optional label
 */
export function TerminalBadge({
  status,
  label,
  className = '',
  showDot = true,
  size = 'md',
}: TerminalBadgeProps) {
  const getStatusLabel = () => {
    if (label) return label;
    switch (status) {
      case 'connected':
        return 'CONNECTED';
      case 'disconnected':
        return 'DISCONNECTED';
      case 'warning':
        return 'WARNING';
      case 'error':
        return 'ERROR';
      default:
        return '';
    }
  };

  return (
    <div className={`terminal-badge ${status} ${size} ${className}`}>
      {showDot && <span className="badge-dot" />}
      <span className="badge-label">{getStatusLabel()}</span>
      <style jsx>{`
        .terminal-badge {
          display: inline-flex;
          align-items: center;
          gap: 0.375rem;
          font-family: var(--font-mono, 'Fira Code', monospace);
          text-transform: uppercase;
          letter-spacing: 0.05em;
        }

        /* Sizes */
        .terminal-badge.sm {
          font-size: 0.625rem;
        }

        .terminal-badge.sm .badge-dot {
          width: 6px;
          height: 6px;
        }

        .terminal-badge.md {
          font-size: 0.75rem;
        }

        .terminal-badge.md .badge-dot {
          width: 8px;
          height: 8px;
        }

        .terminal-badge.lg {
          font-size: 0.875rem;
        }

        .terminal-badge.lg .badge-dot {
          width: 10px;
          height: 10px;
        }

        .badge-dot {
          border-radius: 50%;
          flex-shrink: 0;
        }

        .badge-label {
          font-weight: 600;
        }

        /* Status variants */
        .terminal-badge.connected .badge-dot {
          background-color: var(--terminal-green, #00ff41);
          box-shadow: 0 0 5px var(--terminal-green, #00ff41);
          animation: pulse-connected 2s infinite;
        }

        .terminal-badge.connected .badge-label {
          color: var(--terminal-green, #00ff41);
        }

        .terminal-badge.disconnected .badge-dot {
          background-color: var(--color-loss, #ff3333);
          box-shadow: 0 0 5px var(--color-loss, #ff3333);
        }

        .terminal-badge.disconnected .badge-label {
          color: var(--color-loss, #ff3333);
        }

        .terminal-badge.warning .badge-dot {
          background-color: var(--color-warning, #ffcc00);
          box-shadow: 0 0 5px var(--color-warning, #ffcc00);
          animation: pulse-warning 1s infinite;
        }

        .terminal-badge.warning .badge-label {
          color: var(--color-warning, #ffcc00);
        }

        .terminal-badge.error .badge-dot {
          background-color: var(--color-loss, #ff3333);
          box-shadow: 0 0 8px var(--color-loss, #ff3333);
          animation: pulse-error 0.5s infinite;
        }

        .terminal-badge.error .badge-label {
          color: var(--color-loss, #ff3333);
        }

        @keyframes pulse-connected {
          0%, 100% {
            opacity: 1;
          }
          50% {
            opacity: 0.6;
          }
        }

        @keyframes pulse-warning {
          0%, 100% {
            opacity: 1;
          }
          50% {
            opacity: 0.5;
          }
        }

        @keyframes pulse-error {
          0%, 100% {
            opacity: 1;
            transform: scale(1);
          }
          50% {
            opacity: 0.7;
            transform: scale(1.1);
          }
        }
      `}</style>
    </div>
  );
}

/**
 * ConnectionBadge - Specialized badge for connection status
 */
export function ConnectionBadge({
  isConnected,
  className = '',
}: {
  isConnected: boolean;
  className?: string;
}) {
  return (
    <TerminalBadge
      status={isConnected ? 'connected' : 'disconnected'}
      className={className}
    />
  );
}

export default TerminalBadge;
