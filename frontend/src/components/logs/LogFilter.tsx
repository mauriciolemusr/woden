'use client';

import React from 'react';
import { TerminalPanel } from '@/components/shared/TerminalPanel';
import { TerminalText } from '@/components/shared/TerminalText';
import { TerminalInput } from '@/components/shared/TerminalInput';
import { TerminalButton } from '@/components/shared/TerminalButton';
import type { LogLevel, LogCategory, LogFilter as LogFilterType } from '@/stores/logStore';

interface LogFilterProps {
  filter: LogFilterType;
  onToggleLevel: (level: LogLevel) => void;
  onToggleCategory: (category: LogCategory) => void;
  onSearchChange: (query: string) => void;
  onReset: () => void;
  onExport: () => void;
  onClear: () => void;
  isPaused: boolean;
  onTogglePause: () => void;
  logCount: number;
  filteredCount: number;
}

const LOG_LEVELS: LogLevel[] = ['DEBUG', 'INFO', 'WARN', 'ERROR'];
const LOG_CATEGORIES: LogCategory[] = ['SYSTEM', 'TRADING', 'AI', 'BROKER', 'MESSAGING', 'EVOLUTION'];

/**
 * LogFilter - Filter controls for log viewer
 * Allows filtering by level, category, and search query
 */
export function LogFilter({
  filter,
  onToggleLevel,
  onToggleCategory,
  onSearchChange,
  onReset,
  onExport,
  onClear,
  isPaused,
  onTogglePause,
  logCount,
  filteredCount,
}: LogFilterProps) {
  const getLevelColor = (level: LogLevel, isActive: boolean) => {
    if (!isActive) return 'var(--text-dim)';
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

  return (
    <TerminalPanel title="FILTERS">
      <div className="log-filter">
        {/* Search */}
        <div className="filter-section">
          <TerminalInput
            placeholder="Search logs..."
            value={filter.searchQuery}
            onChange={(e) => onSearchChange(e.target.value)}
          />
        </div>

        {/* Level filters */}
        <div className="filter-section">
          <span className="filter-label">Level</span>
          <div className="filter-buttons">
            {LOG_LEVELS.map((level) => {
              const isActive = filter.levels.includes(level);
              return (
                <button
                  key={level}
                  className={`filter-btn ${isActive ? 'active' : ''}`}
                  style={{
                    borderColor: getLevelColor(level, isActive),
                    color: getLevelColor(level, isActive),
                  }}
                  onClick={() => onToggleLevel(level)}
                >
                  {level}
                </button>
              );
            })}
          </div>
        </div>

        {/* Category filters */}
        <div className="filter-section">
          <span className="filter-label">Category</span>
          <div className="filter-buttons wrap">
            {LOG_CATEGORIES.map((category) => {
              const isActive = filter.categories.includes(category);
              return (
                <button
                  key={category}
                  className={`filter-btn ${isActive ? 'active' : ''}`}
                  onClick={() => onToggleCategory(category)}
                >
                  {category}
                </button>
              );
            })}
          </div>
        </div>

        {/* Stats */}
        <div className="filter-stats">
          <TerminalText dim>
            Showing {filteredCount} of {logCount} logs
          </TerminalText>
        </div>

        {/* Actions */}
        <div className="filter-actions">
          <TerminalButton
            variant={isPaused ? 'secondary' : 'ghost'}
            size="sm"
            onClick={onTogglePause}
          >
            {isPaused ? '▶ Resume' : '⏸ Pause'}
          </TerminalButton>
          <TerminalButton variant="ghost" size="sm" onClick={onReset}>
            Reset
          </TerminalButton>
          <TerminalButton variant="ghost" size="sm" onClick={onClear}>
            Clear
          </TerminalButton>
          <TerminalButton variant="primary" size="sm" onClick={onExport}>
            Export
          </TerminalButton>
        </div>
      </div>

      <style jsx>{`
        .log-filter {
          display: flex;
          flex-direction: column;
          gap: 1rem;
        }

        .filter-section {
          display: flex;
          flex-direction: column;
          gap: 0.375rem;
        }

        .filter-label {
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 0.6875rem;
          font-weight: 600;
          color: var(--terminal-amber, #ffb000);
          text-transform: uppercase;
          letter-spacing: 0.05em;
        }

        .filter-buttons {
          display: flex;
          gap: 0.375rem;
        }

        .filter-buttons.wrap {
          flex-wrap: wrap;
        }

        .filter-btn {
          padding: 0.25rem 0.5rem;
          background: transparent;
          border: 1px solid var(--border-color, #333333);
          color: var(--text-dim, #666666);
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 0.6875rem;
          font-weight: 600;
          text-transform: uppercase;
          cursor: pointer;
          transition: all 0.15s ease;
        }

        .filter-btn:hover {
          background-color: rgba(255, 255, 255, 0.05);
        }

        .filter-btn.active {
          background-color: rgba(255, 255, 255, 0.05);
        }

        .filter-stats {
          padding-top: 0.5rem;
          border-top: 1px solid var(--border-color, #333333);
          text-align: center;
          font-size: 0.75rem;
        }

        .filter-actions {
          display: flex;
          flex-wrap: wrap;
          gap: 0.5rem;
          padding-top: 0.5rem;
        }
      `}</style>
    </TerminalPanel>
  );
}

export default LogFilter;
