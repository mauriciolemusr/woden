'use client';

import React, { useRef, useEffect } from 'react';
import { TerminalText } from '@/components/shared/TerminalText';
import type { LogEntry, LogLevel, LogCategory } from '@/stores/logStore';

interface LogViewerProps {
  logs: LogEntry[];
  autoScroll?: boolean;
  onLogClick?: (log: LogEntry) => void;
}

/**
 * LogViewer - Real-time log stream display
 * Renders logs with color-coded levels and auto-scroll capability
 */
export function LogViewer({ logs, autoScroll = true, onLogClick }: LogViewerProps) {
  const containerRef = useRef<HTMLDivElement>(null);

  // Auto-scroll to bottom when new logs arrive
  useEffect(() => {
    if (autoScroll && containerRef.current) {
      containerRef.current.scrollTop = containerRef.current.scrollHeight;
    }
  }, [logs, autoScroll]);

  const getLevelColor = (level: LogLevel) => {
    switch (level) {
      case 'DEBUG':
        return 'var(--text-dim)';
      case 'INFO':
        return 'var(--terminal-green)';
      case 'WARN':
        return 'var(--terminal-amber)';
      case 'ERROR':
        return 'var(--color-loss)';
      default:
        return 'var(--text-primary)';
    }
  };

  const getCategoryColor = (category: LogCategory) => {
    switch (category) {
      case 'TRADING':
        return 'var(--terminal-green)';
      case 'AI':
        return 'var(--terminal-amber)';
      case 'BROKER':
        return 'var(--text-primary)';
      case 'MESSAGING':
        return 'var(--terminal-green-dim)';
      case 'EVOLUTION':
        return 'var(--terminal-amber)';
      case 'SYSTEM':
      default:
        return 'var(--text-dim)';
    }
  };

  const formatTime = (timestamp: string) => {
    const date = new Date(timestamp);
    return date.toLocaleTimeString('en-US', {
      hour12: false,
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
    });
  };

  return (
    <div className="log-viewer" ref={containerRef}>
      {logs.length === 0 ? (
        <div className="empty-state">
          <TerminalText dim>No logs to display</TerminalText>
        </div>
      ) : (
        logs.map((log) => (
          <div
            key={log.id}
            className="log-entry"
            onClick={() => onLogClick?.(log)}
          >
            <span className="log-time">{formatTime(log.timestamp)}</span>
            <span
              className="log-level"
              style={{ color: getLevelColor(log.level) }}
            >
              [{log.level.padEnd(5)}]
            </span>
            <span
              className="log-category"
              style={{ color: getCategoryColor(log.category) }}
            >
              [{log.category.padEnd(9)}]
            </span>
            <span className="log-message">{log.message}</span>
          </div>
        ))
      )}

      <style jsx>{`
        .log-viewer {
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 0.8125rem;
          line-height: 1.5;
          background-color: var(--bg-primary, #0a0a0a);
          height: 100%;
          overflow-y: auto;
          overflow-x: hidden;
        }

        .log-entry {
          display: flex;
          gap: 0.5rem;
          padding: 0.25rem 0.5rem;
          border-bottom: 1px solid var(--bg-secondary, #111111);
          cursor: pointer;
          transition: background-color 0.1s ease;
        }

        .log-entry:hover {
          background-color: var(--bg-secondary, #111111);
        }

        .log-time {
          color: var(--text-dim, #666666);
          flex-shrink: 0;
        }

        .log-level {
          font-weight: 600;
          flex-shrink: 0;
          min-width: 60px;
        }

        .log-category {
          flex-shrink: 0;
          min-width: 95px;
        }

        .log-message {
          color: var(--text-primary, #e0e0e0);
          word-break: break-word;
        }

        .empty-state {
          display: flex;
          align-items: center;
          justify-content: center;
          height: 100%;
          min-height: 200px;
        }
      `}</style>
    </div>
  );
}

export default LogViewer;
