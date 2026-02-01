'use client';

import React, { useEffect, useRef } from 'react';
import { TerminalPanel } from '@/components/shared/TerminalPanel';

export interface LogEntry {
  timestamp: Date;
  level: 'info' | 'success' | 'warning' | 'error';
  message: string;
}

interface TestLogViewerProps {
  logs: LogEntry[];
  title?: string;
  maxHeight?: string;
  autoScroll?: boolean;
}

/**
 * TestLogViewer - Scrollable log viewer with timestamps and color-coded entries
 * Auto-scrolls to bottom as new logs arrive
 */
export function TestLogViewer({
  logs,
  title = 'TEST LOG',
  maxHeight = '300px',
  autoScroll = true,
}: TestLogViewerProps) {
  const scrollRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (autoScroll && scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [logs, autoScroll]);

  const formatTimestamp = (date: Date) => {
    return date.toLocaleTimeString('en-US', {
      hour12: false,
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
    }) + '.' + date.getMilliseconds().toString().padStart(3, '0');
  };

  const getLevelColor = (level: LogEntry['level']) => {
    switch (level) {
      case 'success':
        return 'var(--terminal-green, #00ff41)';
      case 'warning':
        return 'var(--terminal-amber, #ffb000)';
      case 'error':
        return 'var(--color-loss, #ff3333)';
      case 'info':
      default:
        return 'var(--text-dim, #666666)';
    }
  };

  const getLevelPrefix = (level: LogEntry['level']) => {
    switch (level) {
      case 'success':
        return '[OK]';
      case 'warning':
        return '[!!]';
      case 'error':
        return '[XX]';
      case 'info':
      default:
        return '[--]';
    }
  };

  return (
    <TerminalPanel title={title}>
      <div className="log-viewer" ref={scrollRef}>
        {logs.length === 0 ? (
          <div className="log-empty">
            <span className="prompt">&gt;</span> Waiting for test output...
          </div>
        ) : (
          logs.map((log, index) => (
            <div key={index} className="log-entry">
              <span className="log-timestamp">[{formatTimestamp(log.timestamp)}]</span>
              <span className="log-level" style={{ color: getLevelColor(log.level) }}>
                {getLevelPrefix(log.level)}
              </span>
              <span className="log-message" style={{ color: getLevelColor(log.level) }}>
                {log.message}
              </span>
            </div>
          ))
        )}
        <div className="log-cursor">
          <span className="cursor-char">_</span>
        </div>
      </div>

      <style jsx>{`
        .log-viewer {
          max-height: ${maxHeight};
          overflow-y: auto;
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 0.75rem;
          line-height: 1.5;
          background-color: var(--bg-primary, #0a0a0a);
          padding: 0.5rem;
          border: 1px solid var(--border-color, #333333);
        }

        .log-viewer::-webkit-scrollbar {
          width: 8px;
        }

        .log-viewer::-webkit-scrollbar-track {
          background: var(--bg-primary, #0a0a0a);
        }

        .log-viewer::-webkit-scrollbar-thumb {
          background: var(--border-color, #333333);
          border-radius: 0;
        }

        .log-viewer::-webkit-scrollbar-thumb:hover {
          background: var(--text-dim, #666666);
        }

        .log-empty {
          color: var(--text-dim, #666666);
          font-style: italic;
        }

        .prompt {
          color: var(--terminal-green, #00ff41);
        }

        .log-entry {
          display: flex;
          gap: 0.5rem;
          padding: 0.125rem 0;
          word-break: break-all;
        }

        .log-timestamp {
          color: var(--text-dim, #666666);
          flex-shrink: 0;
        }

        .log-level {
          flex-shrink: 0;
          font-weight: 600;
        }

        .log-message {
          flex: 1;
        }

        .log-cursor {
          display: inline-block;
          margin-top: 0.25rem;
        }

        .cursor-char {
          color: var(--terminal-green, #00ff41);
          animation: blink 1s step-end infinite;
        }

        @keyframes blink {
          0%, 100% {
            opacity: 1;
          }
          50% {
            opacity: 0;
          }
        }
      `}</style>
    </TerminalPanel>
  );
}

export default TestLogViewer;
