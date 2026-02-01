'use client';

/**
 * StatusBar - Terminal-style status bar with mode indicator and keyboard hints
 *
 * Shows current mode (normal, command, search), command buffer,
 * and helpful keyboard hints.
 */

import React from 'react';
import { useKeyboardNavContext } from '@/hooks/KeyboardNavProvider';

export function StatusBar() {
  const { state } = useKeyboardNavContext();
  const { mode, commandBuffer, searchQuery } = state;

  const getModeDisplay = () => {
    switch (mode) {
      case 'command':
        return (
          <span className="status-command">
            <span className="status-prefix">:</span>
            <span className="status-buffer">{commandBuffer}</span>
            <span className="status-cursor">|</span>
          </span>
        );
      case 'search':
        return (
          <span className="status-search">
            <span className="status-prefix">/</span>
            <span className="status-buffer">{searchQuery}</span>
            <span className="status-cursor">|</span>
          </span>
        );
      case 'help':
        return (
          <span className="status-help">
            <span className="status-mode-indicator">HELP</span>
            <span className="status-hint">Press ? or Esc to close</span>
          </span>
        );
      case 'input':
        return (
          <span className="status-input">
            <span className="status-mode-indicator">INPUT</span>
            <span className="status-hint">Esc to exit input mode</span>
          </span>
        );
      case 'normal':
      default:
        return (
          <span className="status-normal">
            <span className="status-ready">&gt; READY</span>
            <span className="status-hint">Press [?] for help | vim keys enabled</span>
          </span>
        );
    }
  };

  return (
    <footer className="terminal-statusbar">
      <div className="status-content">
        {getModeDisplay()}
      </div>
      <style jsx>{`
        .terminal-statusbar {
          background-color: var(--bg-secondary, #111111);
          border-top: 1px solid var(--border-color, #333333);
          padding: 0.375rem 1rem;
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 0.8125rem;
        }

        .status-content {
          display: flex;
          align-items: center;
        }

        .status-normal,
        .status-help,
        .status-input {
          display: flex;
          align-items: center;
          gap: 1rem;
        }

        .status-ready {
          color: var(--terminal-green, #00ff41);
          font-weight: 600;
        }

        .status-hint {
          color: var(--text-primary, #e0e0e0);
          opacity: 0.7;
        }

        .status-mode-indicator {
          color: var(--terminal-amber, #ffb000);
          font-weight: 600;
          padding: 0.125rem 0.5rem;
          background-color: rgba(255, 176, 0, 0.1);
          border-radius: 2px;
        }

        .status-command,
        .status-search {
          display: flex;
          align-items: center;
          color: var(--terminal-green, #00ff41);
        }

        .status-prefix {
          color: var(--terminal-amber, #ffb000);
          font-weight: 600;
          margin-right: 0.25rem;
        }

        .status-buffer {
          color: var(--text-primary, #e0e0e0);
        }

        .status-cursor {
          color: var(--terminal-green, #00ff41);
          animation: blink 1s step-end infinite;
        }

        @keyframes blink {
          0%, 50% {
            opacity: 1;
          }
          51%, 100% {
            opacity: 0;
          }
        }
      `}</style>
    </footer>
  );
}

export default StatusBar;
