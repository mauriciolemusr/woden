'use client';

import React from 'react';

interface Column<T> {
  key: keyof T | string;
  header: string;
  width?: string;
  align?: 'left' | 'center' | 'right';
  render?: (value: unknown, row: T) => React.ReactNode;
}

interface TerminalTableProps<T> {
  columns: Column<T>[];
  data: T[];
  keyField: keyof T;
  onRowClick?: (row: T) => void;
  selectedKey?: string | number | null;
  emptyMessage?: string;
  className?: string;
  compact?: boolean;
}

/**
 * TerminalTable - ASCII-styled table component
 * Supports custom column renderers, row selection, and click handlers
 */
export function TerminalTable<T extends Record<string, unknown>>({
  columns,
  data,
  keyField,
  onRowClick,
  selectedKey,
  emptyMessage = 'No data available',
  className = '',
  compact = false,
}: TerminalTableProps<T>) {
  const getNestedValue = (obj: T, path: string): unknown => {
    return path.split('.').reduce((acc, part) => {
      if (acc && typeof acc === 'object') {
        return (acc as Record<string, unknown>)[part];
      }
      return undefined;
    }, obj as unknown);
  };

  return (
    <div className={`terminal-table-wrapper ${className}`}>
      <table className={`terminal-table ${compact ? 'compact' : ''}`}>
        <thead>
          <tr>
            {columns.map((col) => (
              <th
                key={String(col.key)}
                style={{ width: col.width, textAlign: col.align || 'left' }}
              >
                {col.header}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {data.length === 0 ? (
            <tr className="empty-row">
              <td colSpan={columns.length}>
                <div className="empty-message">{emptyMessage}</div>
              </td>
            </tr>
          ) : (
            data.map((row) => {
              const rowKey = row[keyField] as string | number;
              const isSelected = selectedKey === rowKey;

              return (
                <tr
                  key={rowKey}
                  onClick={() => onRowClick?.(row)}
                  className={`${onRowClick ? 'clickable' : ''} ${isSelected ? 'selected' : ''}`}
                >
                  {columns.map((col) => {
                    const value = getNestedValue(row, String(col.key));
                    const content = col.render ? col.render(value, row) : String(value ?? '');

                    return (
                      <td
                        key={String(col.key)}
                        style={{ textAlign: col.align || 'left' }}
                      >
                        {content}
                      </td>
                    );
                  })}
                </tr>
              );
            })
          )}
        </tbody>
      </table>
      <style jsx>{`
        .terminal-table-wrapper {
          overflow-x: auto;
        }

        .terminal-table {
          width: 100%;
          border-collapse: collapse;
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 0.875rem;
        }

        .terminal-table.compact {
          font-size: 0.8125rem;
        }

        .terminal-table.compact th,
        .terminal-table.compact td {
          padding: 0.375rem 0.5rem;
        }

        .terminal-table th {
          text-align: left;
          padding: 0.5rem 0.75rem;
          border-bottom: 1px solid var(--border-color, #333333);
          color: var(--terminal-amber, #ffb000);
          font-weight: 600;
          font-size: 0.75rem;
          text-transform: uppercase;
          letter-spacing: 0.05em;
          white-space: nowrap;
        }

        .terminal-table td {
          padding: 0.5rem 0.75rem;
          border-bottom: 1px solid var(--bg-secondary, #111111);
          color: var(--text-primary, #e0e0e0);
          white-space: nowrap;
        }

        .terminal-table tbody tr {
          transition: background-color 0.1s ease;
        }

        .terminal-table tbody tr:hover {
          background-color: var(--bg-secondary, #111111);
        }

        .terminal-table tbody tr.clickable {
          cursor: pointer;
        }

        .terminal-table tbody tr.selected {
          background-color: rgba(0, 255, 65, 0.1);
        }

        .terminal-table tbody tr.selected td {
          border-color: var(--terminal-green-dim, #00cc33);
        }

        .empty-row td {
          padding: 2rem;
          border-bottom: none;
        }

        .empty-message {
          text-align: center;
          color: var(--text-dim, #666666);
          font-style: italic;
        }
      `}</style>
    </div>
  );
}

export default TerminalTable;
