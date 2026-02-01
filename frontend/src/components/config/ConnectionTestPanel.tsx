'use client';

import React, { useState, useCallback } from 'react';
import { TerminalPanel } from '@/components/shared/TerminalPanel';
import { TerminalButton } from '@/components/shared/TerminalButton';
import { TerminalSpinner } from '@/components/shared/TerminalSpinner';
import { TestResultsDisplay, TestResult } from './TestResultsDisplay';
import { TestLogViewer, LogEntry } from './TestLogViewer';

const API_BASE = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';
const WS_URL = process.env.NEXT_PUBLIC_WS_URL || 'ws://localhost:8765/ws';

interface ConnectionTest {
  id: string;
  name: string;
  description: string;
  endpoint: string;
  type: 'http' | 'websocket';
}

const CONNECTION_TESTS: ConnectionTest[] = [
  {
    id: 'database',
    name: 'Database',
    description: 'PostgreSQL connection',
    endpoint: '/health/database',
    type: 'http',
  },
  {
    id: 'broker',
    name: 'Broker API',
    description: 'Alpaca trading API',
    endpoint: '/health/broker',
    type: 'http',
  },
  {
    id: 'websocket',
    name: 'WebSocket',
    description: 'Real-time gateway',
    endpoint: WS_URL,
    type: 'websocket',
  },
  {
    id: 'gateway',
    name: 'API Gateway',
    description: 'Backend API server',
    endpoint: '/health',
    type: 'http',
  },
];

interface ConnectionTestPanelProps {
  onLog?: (entry: LogEntry) => void;
}

/**
 * ConnectionTestPanel - Tests health of system connections
 * Database, Broker API, WebSocket, and Gateway health checks
 */
export function ConnectionTestPanel({ onLog }: ConnectionTestPanelProps) {
  const [results, setResults] = useState<TestResult[]>(
    CONNECTION_TESTS.map((test) => ({
      name: test.name,
      status: 'pending' as const,
    }))
  );
  const [isRunning, setIsRunning] = useState(false);

  const log = useCallback(
    (level: LogEntry['level'], message: string) => {
      onLog?.({
        timestamp: new Date(),
        level,
        message,
      });
    },
    [onLog]
  );

  const updateResult = useCallback(
    (id: string, update: Partial<TestResult>) => {
      setResults((prev) =>
        prev.map((r) =>
          r.name === CONNECTION_TESTS.find((t) => t.id === id)?.name
            ? { ...r, ...update }
            : r
        )
      );
    },
    []
  );

  const testHttpEndpoint = async (test: ConnectionTest): Promise<boolean> => {
    const startTime = Date.now();
    try {
      log('info', `Testing ${test.name}...`);
      updateResult(test.id, { status: 'running' });

      const response = await fetch(`${API_BASE}${test.endpoint}`, {
        method: 'GET',
        headers: { 'Content-Type': 'application/json' },
        signal: AbortSignal.timeout(10000),
      });

      const duration = Date.now() - startTime;

      if (response.ok) {
        log('success', `${test.name}: OK (${duration}ms)`);
        updateResult(test.id, { status: 'passed', duration });
        return true;
      } else {
        const error = `HTTP ${response.status}`;
        log('error', `${test.name}: FAILED - ${error}`);
        updateResult(test.id, { status: 'failed', duration, error });
        return false;
      }
    } catch (err) {
      const duration = Date.now() - startTime;
      const error = err instanceof Error ? err.message : 'Connection failed';
      log('error', `${test.name}: FAILED - ${error}`);
      updateResult(test.id, { status: 'failed', duration, error });
      return false;
    }
  };

  const testWebSocket = async (test: ConnectionTest): Promise<boolean> => {
    const startTime = Date.now();
    return new Promise((resolve) => {
      log('info', `Testing ${test.name}...`);
      updateResult(test.id, { status: 'running' });

      const timeout = setTimeout(() => {
        const duration = Date.now() - startTime;
        log('error', `${test.name}: FAILED - Connection timeout`);
        updateResult(test.id, {
          status: 'failed',
          duration,
          error: 'Connection timeout',
        });
        resolve(false);
      }, 5000);

      try {
        const ws = new WebSocket(test.endpoint);

        ws.onopen = () => {
          clearTimeout(timeout);
          const duration = Date.now() - startTime;
          log('success', `${test.name}: OK (${duration}ms)`);
          updateResult(test.id, { status: 'passed', duration });
          ws.close();
          resolve(true);
        };

        ws.onerror = () => {
          clearTimeout(timeout);
          const duration = Date.now() - startTime;
          log('error', `${test.name}: FAILED - Connection error`);
          updateResult(test.id, {
            status: 'failed',
            duration,
            error: 'Connection error',
          });
          resolve(false);
        };
      } catch (err) {
        clearTimeout(timeout);
        const duration = Date.now() - startTime;
        const error = err instanceof Error ? err.message : 'Connection failed';
        log('error', `${test.name}: FAILED - ${error}`);
        updateResult(test.id, { status: 'failed', duration, error });
        resolve(false);
      }
    });
  };

  const runAllTests = async () => {
    setIsRunning(true);
    log('info', '═══════════════════════════════════════');
    log('info', 'Starting connection tests...');
    log('info', '═══════════════════════════════════════');

    // Reset all to pending
    setResults(
      CONNECTION_TESTS.map((test) => ({
        name: test.name,
        status: 'pending' as const,
      }))
    );

    let passed = 0;
    let failed = 0;

    for (const test of CONNECTION_TESTS) {
      let success: boolean;
      if (test.type === 'websocket') {
        success = await testWebSocket(test);
      } else {
        success = await testHttpEndpoint(test);
      }

      if (success) {
        passed++;
      } else {
        failed++;
      }

      // Small delay between tests
      await new Promise((r) => setTimeout(r, 250));
    }

    log('info', '═══════════════════════════════════════');
    log(
      passed === CONNECTION_TESTS.length ? 'success' : 'warning',
      `Tests complete: ${passed}/${CONNECTION_TESTS.length} passed`
    );
    log('info', '═══════════════════════════════════════');

    setIsRunning(false);
  };

  const runSingleTest = async (testId: string) => {
    const test = CONNECTION_TESTS.find((t) => t.id === testId);
    if (!test) return;

    setIsRunning(true);
    log('info', `Running single test: ${test.name}`);

    if (test.type === 'websocket') {
      await testWebSocket(test);
    } else {
      await testHttpEndpoint(test);
    }

    setIsRunning(false);
  };

  return (
    <div className="connection-test-panel">
      <TerminalPanel
        title="CONNECTION HEALTH CHECKS"
        headerActions={
          <TerminalButton
            variant="primary"
            size="sm"
            onClick={runAllTests}
            disabled={isRunning}
          >
            {isRunning ? (
              <>
                <TerminalSpinner size="sm" /> Testing...
              </>
            ) : (
              'Run All Tests'
            )}
          </TerminalButton>
        }
      >
        <div className="test-grid">
          {CONNECTION_TESTS.map((test) => {
            const result = results.find((r) => r.name === test.name);
            return (
              <div key={test.id} className="test-card">
                <div className="test-info">
                  <span className="test-name">{test.name}</span>
                  <span className="test-desc">{test.description}</span>
                </div>
                <div className="test-actions">
                  <TerminalButton
                    variant="ghost"
                    size="sm"
                    onClick={() => runSingleTest(test.id)}
                    disabled={isRunning}
                  >
                    Test
                  </TerminalButton>
                  <span
                    className={`status-indicator ${result?.status || 'pending'}`}
                  >
                    {result?.status === 'passed' && '●'}
                    {result?.status === 'failed' && '✕'}
                    {result?.status === 'running' && '◐'}
                    {result?.status === 'pending' && '○'}
                  </span>
                </div>
              </div>
            );
          })}
        </div>
      </TerminalPanel>

      <TestResultsDisplay results={results} title="CONNECTION TEST RESULTS" />

      <style jsx>{`
        .connection-test-panel {
          display: flex;
          flex-direction: column;
          gap: 1rem;
        }

        .test-grid {
          display: grid;
          grid-template-columns: repeat(auto-fill, minmax(200px, 1fr));
          gap: 0.75rem;
        }

        .test-card {
          display: flex;
          justify-content: space-between;
          align-items: center;
          padding: 0.75rem;
          background-color: var(--bg-primary, #0a0a0a);
          border: 1px solid var(--border-color, #333333);
          font-family: var(--font-mono, 'Fira Code', monospace);
        }

        .test-info {
          display: flex;
          flex-direction: column;
          gap: 0.125rem;
        }

        .test-name {
          font-size: 0.875rem;
          font-weight: 600;
          color: var(--text-primary, #e0e0e0);
        }

        .test-desc {
          font-size: 0.6875rem;
          color: var(--text-dim, #666666);
        }

        .test-actions {
          display: flex;
          align-items: center;
          gap: 0.5rem;
        }

        .status-indicator {
          font-size: 1rem;
          width: 1.5rem;
          text-align: center;
        }

        .status-indicator.passed {
          color: var(--terminal-green, #00ff41);
        }

        .status-indicator.failed {
          color: var(--color-loss, #ff3333);
        }

        .status-indicator.running {
          color: var(--terminal-amber, #ffb000);
          animation: pulse 0.5s infinite;
        }

        .status-indicator.pending {
          color: var(--text-dim, #666666);
        }

        @keyframes pulse {
          0%,
          100% {
            opacity: 1;
          }
          50% {
            opacity: 0.4;
          }
        }
      `}</style>
    </div>
  );
}

export default ConnectionTestPanel;
