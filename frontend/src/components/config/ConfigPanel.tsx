'use client';

import React, { useState } from 'react';
import { TerminalPanel } from '@/components/shared/TerminalPanel';
import { TerminalText } from '@/components/shared/TerminalText';
import { TerminalInput, TerminalSelect } from '@/components/shared/TerminalInput';
import type { ConfigSetting } from '@/stores/configStore';

interface ConfigPanelProps {
  title: string;
  settings: ConfigSetting[];
  pendingChanges: Record<string, string | number | boolean>;
  onUpdateSetting: (key: string, value: string | number | boolean) => void;
}

/**
 * ConfigPanel - Settings panel for a configuration section
 * Renders appropriate input controls based on setting type
 */
export function ConfigPanel({
  title,
  settings,
  pendingChanges,
  onUpdateSetting,
}: ConfigPanelProps) {
  // Track visibility state for password fields
  const [visiblePasswords, setVisiblePasswords] = useState<Record<string, boolean>>({});

  const togglePasswordVisibility = (key: string) => {
    setVisiblePasswords((prev) => ({ ...prev, [key]: !prev[key] }));
  };

  const getValue = (setting: ConfigSetting) => {
    return setting.key in pendingChanges
      ? pendingChanges[setting.key]
      : setting.value;
  };

  const renderSetting = (setting: ConfigSetting) => {
    const value = getValue(setting);
    const isChanged = setting.key in pendingChanges;

    switch (setting.type) {
      case 'boolean':
        return (
          <div key={setting.key} className="setting-item">
            <div className="setting-header">
              <label className="setting-toggle">
                <input
                  type="checkbox"
                  checked={Boolean(value)}
                  onChange={(e) => onUpdateSetting(setting.key, e.target.checked)}
                  disabled={setting.readonly}
                />
                <span className={`toggle-switch ${Boolean(value) ? 'active' : ''}`}>
                  {Boolean(value) ? 'ON' : 'OFF'}
                </span>
              </label>
              <div className="setting-info">
                <span className={`setting-label ${isChanged ? 'changed' : ''}`}>
                  {setting.label}
                </span>
                {setting.readonly && <span className="readonly-badge">READ-ONLY</span>}
              </div>
            </div>
            <p className="setting-description">{setting.description}</p>
          </div>
        );

      case 'select':
        return (
          <div key={setting.key} className="setting-item">
            <div className="setting-info">
              <span className={`setting-label ${isChanged ? 'changed' : ''}`}>
                {setting.label}
              </span>
              {setting.readonly && <span className="readonly-badge">READ-ONLY</span>}
            </div>
            <p className="setting-description">{setting.description}</p>
            <TerminalSelect
              value={String(value)}
              onChange={(e) => onUpdateSetting(setting.key, e.target.value)}
              options={setting.options?.map((opt) => ({ value: opt, label: opt })) || []}
              disabled={setting.readonly}
            />
          </div>
        );

      case 'number':
        return (
          <div key={setting.key} className="setting-item">
            <div className="setting-info">
              <span className={`setting-label ${isChanged ? 'changed' : ''}`}>
                {setting.label}
              </span>
              {setting.readonly && <span className="readonly-badge">READ-ONLY</span>}
            </div>
            <p className="setting-description">{setting.description}</p>
            <TerminalInput
              type="number"
              value={String(value)}
              onChange={(e) => onUpdateSetting(setting.key, parseFloat(e.target.value))}
              disabled={setting.readonly}
            />
          </div>
        );

      case 'password':
        const isVisible = visiblePasswords[setting.key] || false;
        return (
          <div key={setting.key} className="setting-item">
            <div className="setting-info">
              <span className={`setting-label ${isChanged ? 'changed' : ''}`}>
                {setting.label}
              </span>
              {setting.readonly && <span className="readonly-badge">READ-ONLY</span>}
            </div>
            <p className="setting-description">{setting.description}</p>
            <div className="password-input-wrapper">
              <TerminalInput
                type={isVisible ? 'text' : 'password'}
                value={String(value)}
                onChange={(e) => onUpdateSetting(setting.key, e.target.value)}
                disabled={setting.readonly}
                placeholder="••••••••"
              />
              <button
                type="button"
                className={`visibility-toggle ${isVisible ? 'visible' : ''}`}
                onClick={() => togglePasswordVisibility(setting.key)}
                disabled={setting.readonly}
                aria-label={isVisible ? 'Hide password' : 'Show password'}
              >
                {isVisible ? '[HIDE]' : '[SHOW]'}
              </button>
            </div>
          </div>
        );

      case 'status': {
        const statusValue = String(value);
        // Support both database statuses (connected/disconnected/error) and server statuses (online/offline/connecting)
        const isOnline = statusValue === 'connected' || statusValue === 'online';
        const isError = statusValue === 'error' || statusValue === 'offline';
        const isConnecting = statusValue === 'connecting';
        const statusClass = isOnline ? 'status-connected'
          : isError ? 'status-error'
          : isConnecting ? 'status-connecting'
          : 'status-disconnected';
        const statusIcon = isOnline ? '●'
          : isError ? '✕'
          : isConnecting ? '◐'
          : '○';
        return (
          <div key={setting.key} className="setting-item">
            <div className="setting-info">
              <span className={`setting-label ${isChanged ? 'changed' : ''}`}>
                {setting.label}
              </span>
              {setting.readonly && <span className="readonly-badge">READ-ONLY</span>}
            </div>
            <p className="setting-description">{setting.description}</p>
            <div className={`status-indicator ${statusClass}`}>
              <span className="status-icon">{statusIcon}</span>
              <span className="status-text">{statusValue.toUpperCase()}</span>
            </div>
          </div>
        );
      }

      case 'text':
      default:
        return (
          <div key={setting.key} className="setting-item">
            <div className="setting-info">
              <span className={`setting-label ${isChanged ? 'changed' : ''}`}>
                {setting.label}
              </span>
              {setting.readonly && <span className="readonly-badge">READ-ONLY</span>}
            </div>
            <p className="setting-description">{setting.description}</p>
            <TerminalInput
              type="text"
              value={String(value)}
              onChange={(e) => onUpdateSetting(setting.key, e.target.value)}
              disabled={setting.readonly}
            />
          </div>
        );
    }
  };

  return (
    <TerminalPanel title={title}>
      <div className="config-settings">
        {settings.length === 0 ? (
          <div className="empty-state">
            <TerminalText dim>No settings in this section</TerminalText>
          </div>
        ) : (
          settings.map(renderSetting)
        )}
      </div>

      <style jsx>{`
        .config-settings {
          display: flex;
          flex-direction: column;
          gap: 1.25rem;
        }

        .setting-item {
          display: flex;
          flex-direction: column;
          gap: 0.375rem;
          padding-bottom: 1rem;
          border-bottom: 1px solid var(--border-color, #333333);
        }

        .setting-item:last-child {
          border-bottom: none;
          padding-bottom: 0;
        }

        .setting-header {
          display: flex;
          align-items: center;
          gap: 0.75rem;
        }

        .setting-toggle {
          display: flex;
          align-items: center;
          cursor: pointer;
        }

        .setting-toggle input {
          display: none;
        }

        .toggle-switch {
          display: inline-block;
          padding: 0.25rem 0.5rem;
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 0.75rem;
          font-weight: 600;
          border: 1px solid var(--border-color, #333333);
          background-color: var(--bg-primary, #0a0a0a);
          color: var(--text-dim, #666666);
          transition: all 0.15s ease;
        }

        .toggle-switch.active {
          border-color: var(--terminal-green, #00ff41);
          color: var(--terminal-green, #00ff41);
          background-color: rgba(0, 255, 65, 0.1);
        }

        .setting-info {
          display: flex;
          align-items: center;
          gap: 0.5rem;
        }

        .setting-label {
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 0.875rem;
          font-weight: 600;
          color: var(--text-primary, #e0e0e0);
        }

        .setting-label.changed {
          color: var(--terminal-amber, #ffb000);
        }

        .setting-label.changed::after {
          content: '*';
          margin-left: 0.25rem;
        }

        .readonly-badge {
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 0.625rem;
          padding: 0.125rem 0.375rem;
          background-color: var(--bg-primary, #0a0a0a);
          border: 1px solid var(--text-dim, #666666);
          color: var(--text-dim, #666666);
        }

        .setting-description {
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 0.75rem;
          color: var(--text-dim, #666666);
          margin: 0;
          line-height: 1.4;
        }

        .empty-state {
          padding: 2rem;
          text-align: center;
        }

        .password-input-wrapper {
          display: flex;
          gap: 0.5rem;
          align-items: stretch;
        }

        .password-input-wrapper :global(input) {
          flex: 1;
        }

        .visibility-toggle {
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 0.75rem;
          font-weight: 600;
          padding: 0 0.75rem;
          background-color: var(--bg-primary, #0a0a0a);
          border: 1px solid var(--border-color, #333333);
          color: var(--text-dim, #666666);
          cursor: pointer;
          transition: all 0.15s ease;
          white-space: nowrap;
        }

        .visibility-toggle:hover:not(:disabled) {
          border-color: var(--terminal-green, #00ff41);
          color: var(--terminal-green, #00ff41);
        }

        .visibility-toggle.visible {
          border-color: var(--terminal-amber, #ffb000);
          color: var(--terminal-amber, #ffb000);
        }

        .visibility-toggle:disabled {
          opacity: 0.5;
          cursor: not-allowed;
        }

        .status-indicator {
          display: inline-flex;
          align-items: center;
          gap: 0.5rem;
          padding: 0.375rem 0.75rem;
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 0.75rem;
          font-weight: 600;
          border: 1px solid var(--border-color, #333333);
          background-color: var(--bg-primary, #0a0a0a);
          width: fit-content;
        }

        .status-indicator.status-connected {
          border-color: var(--terminal-green, #00ff41);
          color: var(--terminal-green, #00ff41);
          background-color: rgba(0, 255, 65, 0.1);
        }

        .status-indicator.status-disconnected {
          border-color: var(--text-dim, #666666);
          color: var(--text-dim, #666666);
        }

        .status-indicator.status-error {
          border-color: var(--terminal-red, #ff3333);
          color: var(--terminal-red, #ff3333);
          background-color: rgba(255, 51, 51, 0.1);
        }

        .status-indicator.status-connecting {
          border-color: var(--terminal-amber, #ffb000);
          color: var(--terminal-amber, #ffb000);
          background-color: rgba(255, 176, 0, 0.1);
        }

        .status-icon {
          font-size: 0.625rem;
        }

        .status-indicator.status-connected .status-icon {
          animation: pulse 2s infinite;
        }

        .status-indicator.status-connecting .status-icon {
          animation: spin 1s linear infinite;
        }

        @keyframes pulse {
          0%, 100% { opacity: 1; }
          50% { opacity: 0.5; }
        }

        @keyframes spin {
          from { transform: rotate(0deg); }
          to { transform: rotate(360deg); }
        }
      `}</style>
    </TerminalPanel>
  );
}

export default ConfigPanel;
