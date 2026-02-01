'use client';

import React from 'react';
import { TerminalPanel } from '@/components/shared/TerminalPanel';

export interface TestResult {
  name: string;
  status: 'pending' | 'running' | 'passed' | 'failed';
  duration?: number; // in milliseconds
  error?: string;
}

interface TestResultsDisplayProps {
  results: TestResult[];
  title?: string;
}

/**
 * TestResultsDisplay - Shows test results with pass/fail badges and timing
 * Color-coded status indicators with terminal styling
 */
export function TestResultsDisplay({
  results,
  title = 'TEST RESULTS',
}: TestResultsDisplayProps) {
  const getStatusBadge = (status: TestResult['status']) => {
    switch (status) {
      case 'passed':
        return { text: 'PASS', color: 'var(--terminal-green, #00ff41)' };
      case 'failed':
        return { text: 'FAIL', color: 'var(--color-loss, #ff3333)' };
      case 'running':
        return { text: 'RUN.', color: 'var(--terminal-amber, #ffb000)' };
      case 'pending':
      default:
        return { text: '----', color: 'var(--text-dim, #666666)' };
    }
  };

  const formatDuration = (ms: number | undefined) => {
    if (ms === undefined) return '---';
    if (ms < 1000) return `${ms}ms`;
    return `${(ms / 1000).toFixed(2)}s`;
  };

  const passedCount = results.filter((r) => r.status === 'passed').length;
  const failedCount = results.filter((r) => r.status === 'failed').length;
  const totalCount = results.length;

  return (
    <TerminalPanel title={title}>
      <div className="results-container">
        {/* Summary header */}
        <div className="results-summary">
          <span className="summary-label">SUMMARY:</span>
          <span className="summary-passed">{passedCount} PASSED</span>
          <span className="summary-separator">|</span>
          <span className="summary-failed">{failedCount} FAILED</span>
          <span className="summary-separator">|</span>
          <span className="summary-total">{totalCount} TOTAL</span>
        </div>

        {/* Results list */}
        <div className="results-list">
          {results.map((result, index) => {
            const badge = getStatusBadge(result.status);
            return (
              <div key={index} className="result-item">
                <span
                  className="result-badge"
                  style={{
                    color: badge.color,
                    borderColor: badge.color,
                  }}
                >
                  [{badge.text}]
                </span>
                <span className="result-name">{result.name}</span>
                <span className="result-duration">
                  {formatDuration(result.duration)}
                </span>
                {result.status === 'running' && (
                  <span className="running-indicator">
                    <span className="spinner">|</span>
                  </span>
                )}
              </div>
            );
          })}
        </div>

        {/* Failed test details */}
        {failedCount > 0 && (
          <div className="failed-details">
            <div className="failed-header">FAILURES:</div>
            {results
              .filter((r) => r.status === 'failed' && r.error)
              .map((result, index) => (
                <div key={index} className="failed-item">
                  <span className="failed-name">× {result.name}</span>
                  <span className="failed-error">{result.error}</span>
                </div>
              ))}
          </div>
        )}
      </div>

      <style jsx>{`
        .results-container {
          display: flex;
          flex-direction: column;
          gap: 1rem;
          font-family: var(--font-mono, 'Fira Code', monospace);
        }

        .results-summary {
          display: flex;
          align-items: center;
          gap: 0.75rem;
          padding: 0.5rem 0.75rem;
          background-color: var(--bg-primary, #0a0a0a);
          border: 1px solid var(--border-color, #333333);
          font-size: 0.75rem;
        }

        .summary-label {
          color: var(--terminal-amber, #ffb000);
          font-weight: 600;
        }

        .summary-passed {
          color: var(--terminal-green, #00ff41);
          font-weight: 600;
        }

        .summary-failed {
          color: var(--color-loss, #ff3333);
          font-weight: 600;
        }

        .summary-total {
          color: var(--text-primary, #e0e0e0);
        }

        .summary-separator {
          color: var(--text-dim, #666666);
        }

        .results-list {
          display: flex;
          flex-direction: column;
          gap: 0.375rem;
        }

        .result-item {
          display: flex;
          align-items: center;
          gap: 0.75rem;
          padding: 0.375rem 0.5rem;
          background-color: rgba(0, 0, 0, 0.2);
          border-left: 2px solid var(--border-color, #333333);
          font-size: 0.8125rem;
        }

        .result-badge {
          font-weight: 700;
          flex-shrink: 0;
          min-width: 4rem;
          text-align: center;
        }

        .result-name {
          flex: 1;
          color: var(--text-primary, #e0e0e0);
        }

        .result-duration {
          color: var(--text-dim, #666666);
          font-size: 0.75rem;
          min-width: 5rem;
          text-align: right;
        }

        .running-indicator {
          width: 1rem;
        }

        .spinner {
          display: inline-block;
          color: var(--terminal-amber, #ffb000);
          animation: spin 0.3s linear infinite;
        }

        @keyframes spin {
          0% { content: '|'; }
          25% { content: '/'; }
          50% { content: '-'; }
          75% { content: '\\'; }
        }

        .failed-details {
          padding: 0.75rem;
          background-color: rgba(255, 51, 51, 0.05);
          border: 1px solid var(--color-loss, #ff3333);
        }

        .failed-header {
          color: var(--color-loss, #ff3333);
          font-weight: 600;
          font-size: 0.75rem;
          margin-bottom: 0.5rem;
        }

        .failed-item {
          display: flex;
          flex-direction: column;
          gap: 0.25rem;
          padding: 0.375rem 0;
          border-bottom: 1px solid rgba(255, 51, 51, 0.2);
        }

        .failed-item:last-child {
          border-bottom: none;
        }

        .failed-name {
          color: var(--color-loss, #ff3333);
          font-size: 0.8125rem;
        }

        .failed-error {
          color: var(--text-dim, #666666);
          font-size: 0.75rem;
          padding-left: 1rem;
        }
      `}</style>
    </TerminalPanel>
  );
}

export default TestResultsDisplay;
