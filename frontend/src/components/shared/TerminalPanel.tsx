'use client';

import React from 'react';

interface TerminalPanelProps {
  title?: string;
  children: React.ReactNode;
  className?: string;
  headerActions?: React.ReactNode;
  noPadding?: boolean;
  collapsible?: boolean;
  defaultCollapsed?: boolean;
}

/**
 * TerminalPanel - Container component with ASCII-style border and optional title
 * Used for grouping related content in the terminal UI
 */
export function TerminalPanel({
  title,
  children,
  className = '',
  headerActions,
  noPadding = false,
  collapsible = false,
  defaultCollapsed = false,
}: TerminalPanelProps) {
  const [isCollapsed, setIsCollapsed] = React.useState(defaultCollapsed);

  return (
    <div className={`terminal-panel ${className}`}>
      {title && (
        <div className="terminal-panel-header">
          <div className="terminal-panel-title-wrapper">
            {collapsible && (
              <button
                onClick={() => setIsCollapsed(!isCollapsed)}
                className="terminal-panel-collapse-btn"
                aria-label={isCollapsed ? 'Expand' : 'Collapse'}
              >
                {isCollapsed ? '▶' : '▼'}
              </button>
            )}
            <h3 className="terminal-panel-title">{title}</h3>
          </div>
          {headerActions && (
            <div className="terminal-panel-actions">{headerActions}</div>
          )}
        </div>
      )}
      {!isCollapsed && (
        <div className={`terminal-panel-content ${noPadding ? 'p-0' : 'p-3'}`}>
          {children}
        </div>
      )}
      <style jsx>{`
        .terminal-panel {
          background-color: var(--bg-secondary, #111111);
          border: 1px solid var(--border-color, #333333);
          font-family: var(--font-mono, 'Fira Code', monospace);
        }

        .terminal-panel-header {
          display: flex;
          align-items: center;
          justify-content: space-between;
          padding: 0.5rem 0.75rem;
          border-bottom: 1px solid var(--border-color, #333333);
          background-color: rgba(0, 0, 0, 0.2);
        }

        .terminal-panel-title-wrapper {
          display: flex;
          align-items: center;
          gap: 0.5rem;
        }

        .terminal-panel-collapse-btn {
          background: none;
          border: none;
          color: var(--terminal-amber, #ffb000);
          cursor: pointer;
          font-size: 0.75rem;
          padding: 0;
          display: flex;
          align-items: center;
          justify-content: center;
          width: 1rem;
          height: 1rem;
        }

        .terminal-panel-collapse-btn:hover {
          color: var(--terminal-green, #00ff41);
        }

        .terminal-panel-title {
          color: var(--terminal-amber, #ffb000);
          font-size: 0.75rem;
          font-weight: 600;
          text-transform: uppercase;
          letter-spacing: 0.05em;
          margin: 0;
        }

        .terminal-panel-actions {
          display: flex;
          align-items: center;
          gap: 0.5rem;
        }

        .terminal-panel-content {
          color: var(--text-primary, #e0e0e0);
          font-size: 0.875rem;
        }
      `}</style>
    </div>
  );
}

/**
 * TerminalCard - Clickable card variant of TerminalPanel
 */
export function TerminalCard({
  children,
  className = '',
  onClick,
  isSelected = false,
  isActive = false,
}: {
  children: React.ReactNode;
  className?: string;
  onClick?: () => void;
  isSelected?: boolean;
  isActive?: boolean;
}) {
  return (
    <div
      className={`terminal-card ${isSelected ? 'selected' : ''} ${isActive ? 'active' : ''} ${className}`}
      onClick={onClick}
      role={onClick ? 'button' : undefined}
      tabIndex={onClick ? 0 : undefined}
    >
      {children}
      <style jsx>{`
        .terminal-card {
          background-color: var(--bg-secondary, #111111);
          border: 1px solid var(--border-color, #333333);
          padding: 0.75rem;
          font-family: var(--font-mono, 'Fira Code', monospace);
          transition: all 0.15s ease;
          cursor: ${onClick ? 'pointer' : 'default'};
        }

        .terminal-card:hover {
          border-color: var(--terminal-green-dim, #00cc33);
          background-color: rgba(0, 255, 65, 0.02);
        }

        .terminal-card.selected {
          border-color: var(--terminal-green, #00ff41);
          box-shadow: 0 0 5px rgba(0, 255, 65, 0.2);
        }

        .terminal-card.active {
          border-color: var(--terminal-amber, #ffb000);
          box-shadow: 0 0 5px rgba(255, 176, 0, 0.2);
        }
      `}</style>
    </div>
  );
}

export default TerminalPanel;
