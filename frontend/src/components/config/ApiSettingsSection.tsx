'use client';

import React, { useState, useCallback } from 'react';
import { TerminalInput, TerminalSelect } from '@/components/shared/TerminalInput';
import { TerminalButton } from '@/components/shared/TerminalButton';
import { TerminalPanel } from '@/components/shared/TerminalPanel';
import type { ConfigSetting, ValidationError } from '@/stores/configStore';

interface ApiSettingsSectionProps {
  settings: ConfigSetting[];
  pendingChanges: Record<string, string | number | boolean>;
  validationErrors?: Record<string, ValidationError | null>;
  onUpdateSetting: (key: string, value: string | number | boolean) => void;
}

type ValidationStatus = 'idle' | 'validating' | 'valid' | 'invalid';

/**
 * ApiSettingsSection - API configuration with key validation
 * Provides ability to test Claude API connection before save
 */
export function ApiSettingsSection({
  settings,
  pendingChanges,
  validationErrors = {},
  onUpdateSetting,
}: ApiSettingsSectionProps) {
  const [isPasswordVisible, setIsPasswordVisible] = useState(false);
  const [validationStatus, setValidationStatus] = useState<ValidationStatus>('idle');
  const [validationMessage, setValidationMessage] = useState<string | null>(null);

  const apiKeySetting = settings.find((s) => s.key === 'api.anthropicApiKey');
  const modelSetting = settings.find((s) => s.key === 'api.claudeModel');

  const getApiKeyValue = (): string => {
    if ('api.anthropicApiKey' in pendingChanges) {
      return String(pendingChanges['api.anthropicApiKey']);
    }
    return apiKeySetting?.value ? String(apiKeySetting.value) : '';
  };

  const getModelValue = (): string => {
    if ('api.claudeModel' in pendingChanges) {
      return String(pendingChanges['api.claudeModel']);
    }
    return modelSetting?.value ? String(modelSetting.value) : '';
  };

  const handleValidateApiKey = useCallback(async () => {
    const apiKey = getApiKeyValue();

    if (!apiKey || apiKey.trim() === '') {
      setValidationStatus('invalid');
      setValidationMessage('API key is required');
      return;
    }

    setValidationStatus('validating');
    setValidationMessage(null);

    try {
      const response = await fetch('/api/health/ai/validate', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({ api_key: apiKey }),
      });

      const data = await response.json();

      if (data.status === 'healthy') {
        setValidationStatus('valid');
        setValidationMessage(`Valid! Response time: ${Math.round(data.latency_ms)}ms`);
      } else {
        setValidationStatus('invalid');
        setValidationMessage(data.message || 'API key validation failed');
      }
    } catch (error) {
      setValidationStatus('invalid');
      setValidationMessage(
        error instanceof Error ? error.message : 'Connection failed'
      );
    }
  }, [pendingChanges, apiKeySetting?.value]);

  const isApiKeyChanged = 'api.anthropicApiKey' in pendingChanges;
  const isModelChanged = 'api.claudeModel' in pendingChanges;
  const apiKeyError = validationErrors['api.anthropicApiKey'];
  const modelError = validationErrors['api.claudeModel'];

  if (!apiKeySetting && !modelSetting) {
    return null;
  }

  return (
    <TerminalPanel title="API SETTINGS">
      <div className="api-settings">
        {/* API Key Section */}
        {apiKeySetting && (
          <div className={`setting-item ${isApiKeyChanged ? 'changed' : ''} ${apiKeyError ? `has-${apiKeyError.type}` : ''}`}>
            <div className="setting-header">
              <span className="setting-label">{apiKeySetting.label}</span>
              {validationStatus === 'valid' && (
                <span className="validation-badge valid">✓ VERIFIED</span>
              )}
              {validationStatus === 'invalid' && (
                <span className="validation-badge invalid">✕ INVALID</span>
              )}
            </div>
            <p className="setting-desc">{apiKeySetting.description}</p>

            <div className="api-key-input-group">
              <div className="password-wrapper">
                <TerminalInput
                  type={isPasswordVisible ? 'text' : 'password'}
                  value={getApiKeyValue()}
                  onChange={(e) => {
                    onUpdateSetting('api.anthropicApiKey', e.target.value);
                    setValidationStatus('idle');
                    setValidationMessage(null);
                  }}
                  placeholder="sk-ant-..."
                />
                <button
                  type="button"
                  className={`reveal-btn ${isPasswordVisible ? 'visible' : ''}`}
                  onClick={() => setIsPasswordVisible(!isPasswordVisible)}
                >
                  {isPasswordVisible ? '◉ HIDE' : '○ SHOW'}
                </button>
              </div>

              <TerminalButton
                variant="ghost"
                size="sm"
                onClick={handleValidateApiKey}
                disabled={validationStatus === 'validating'}
              >
                {validationStatus === 'validating' ? 'TESTING...' : 'TEST KEY'}
              </TerminalButton>
            </div>

            {validationMessage && (
              <div className={`validation-result ${validationStatus}`}>
                &gt; {validationMessage}
              </div>
            )}

            {apiKeyError && (
              <div className={`validation-message ${apiKeyError.type}`}>
                &gt; {apiKeyError.message}
              </div>
            )}
          </div>
        )}

        {/* Model Selection */}
        {modelSetting && (
          <div className={`setting-item ${isModelChanged ? 'changed' : ''} ${modelError ? `has-${modelError.type}` : ''}`}>
            <div className="setting-header">
              <span className="setting-label">{modelSetting.label}</span>
            </div>
            <p className="setting-desc">{modelSetting.description}</p>
            <TerminalSelect
              value={getModelValue()}
              onChange={(e) => onUpdateSetting('api.claudeModel', e.target.value)}
              options={modelSetting.options?.map((opt) => ({ value: opt, label: opt })) || []}
            />
            {modelError && (
              <div className={`validation-message ${modelError.type}`}>
                &gt; {modelError.message}
              </div>
            )}
          </div>
        )}
      </div>

      <style jsx>{`
        .api-settings {
          display: flex;
          flex-direction: column;
        }

        .setting-item {
          display: flex;
          flex-direction: column;
          gap: 0.375rem;
          padding: 0.875rem 1rem;
          border-bottom: 1px solid var(--border-color, #333333);
          transition: background 0.15s ease, border-color 0.15s ease;
        }

        .setting-item:last-child {
          border-bottom: none;
        }

        .setting-item.changed {
          background: rgba(255, 176, 0, 0.03);
          border-left: 2px solid var(--terminal-amber, #ffb000);
          padding-left: calc(1rem - 2px);
        }

        .setting-item.has-error {
          border-left: 2px solid var(--terminal-red, #ff3333);
          padding-left: calc(1rem - 2px);
        }

        .setting-item.has-warning {
          border-left: 2px solid var(--terminal-amber, #ffb000);
          padding-left: calc(1rem - 2px);
        }

        .setting-header {
          display: flex;
          align-items: center;
          gap: 0.75rem;
        }

        .setting-label {
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 0.8125rem;
          font-weight: 600;
          color: var(--text-primary, #e0e0e0);
        }

        .setting-item.changed .setting-label::after {
          content: ' *';
          color: var(--terminal-amber, #ffb000);
        }

        .setting-desc {
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 0.6875rem;
          color: var(--text-dim, #666666);
          margin: 0;
          line-height: 1.5;
        }

        .api-key-input-group {
          display: flex;
          gap: 0.5rem;
          align-items: stretch;
        }

        .password-wrapper {
          display: flex;
          gap: 0.5rem;
          flex: 1;
        }

        .password-wrapper :global(input) {
          flex: 1;
        }

        .reveal-btn {
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 0.625rem;
          font-weight: 600;
          padding: 0 0.75rem;
          background: var(--bg-secondary, #111111);
          border: 1px solid var(--border-color, #333333);
          color: var(--text-dim, #666666);
          cursor: pointer;
          transition: all 0.15s ease;
          white-space: nowrap;
        }

        .reveal-btn:hover {
          border-color: var(--terminal-green, #00ff41);
          color: var(--terminal-green, #00ff41);
        }

        .reveal-btn.visible {
          border-color: var(--terminal-amber, #ffb000);
          color: var(--terminal-amber, #ffb000);
        }

        .validation-badge {
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 0.5625rem;
          font-weight: 700;
          padding: 0.125rem 0.375rem;
          letter-spacing: 0.05em;
        }

        .validation-badge.valid {
          background: rgba(0, 255, 65, 0.1);
          border: 1px solid var(--terminal-green, #00ff41);
          color: var(--terminal-green, #00ff41);
        }

        .validation-badge.invalid {
          background: rgba(255, 51, 51, 0.1);
          border: 1px solid var(--terminal-red, #ff3333);
          color: var(--terminal-red, #ff3333);
        }

        .validation-result {
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 0.6875rem;
          padding: 0.375rem 0.5rem;
          background: rgba(0, 0, 0, 0.3);
          border-left: 2px solid;
          margin-top: 0.25rem;
        }

        .validation-result.valid {
          color: var(--terminal-green, #00ff41);
          border-color: var(--terminal-green, #00ff41);
        }

        .validation-result.invalid {
          color: var(--terminal-red, #ff3333);
          border-color: var(--terminal-red, #ff3333);
        }

        .validation-result.validating {
          color: var(--terminal-amber, #ffb000);
          border-color: var(--terminal-amber, #ffb000);
        }

        .validation-message {
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 0.6875rem;
          padding: 0.375rem 0.5rem;
          background: rgba(0, 0, 0, 0.3);
          border-left: 2px solid;
          margin-top: 0.25rem;
        }

        .validation-message.error {
          color: var(--terminal-red, #ff3333);
          border-color: var(--terminal-red, #ff3333);
        }

        .validation-message.warning {
          color: var(--terminal-amber, #ffb000);
          border-color: var(--terminal-amber, #ffb000);
        }
      `}</style>
    </TerminalPanel>
  );
}

export default ApiSettingsSection;
