'use client';

import React from 'react';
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
              type="password"
              value={String(value)}
              onChange={(e) => onUpdateSetting(setting.key, e.target.value)}
              disabled={setting.readonly}
              placeholder="••••••••"
            />
          </div>
        );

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
      `}</style>
    </TerminalPanel>
  );
}

export default ConfigPanel;
