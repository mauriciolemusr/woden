'use client';

import React, { useEffect } from 'react';
import { TerminalFrame } from '@/components/layout/TerminalFrame';
import { Header } from '@/components/layout/Header';
import { Navigation } from '@/components/layout/Navigation';
import { StatusBar } from '@/components/layout/StatusBar';
import { TerminalPanel } from '@/components/shared/TerminalPanel';
import { TerminalText } from '@/components/shared/TerminalText';
import { TerminalButton } from '@/components/shared/TerminalButton';
import { ConfigPanel } from '@/components/config/ConfigPanel';
import { useConfigStore, ConfigSection, ConfigSetting } from '@/stores/configStore';

// Mock configuration data
const MOCK_SECTIONS: ConfigSection[] = [
  { id: 'trading', name: 'Trading', description: 'Trading parameters and limits', icon: '📊' },
  { id: 'broker', name: 'Broker', description: 'E*Trade connection settings', icon: '🏦' },
  { id: 'messaging', name: 'Messaging', description: 'WhatsApp, Discord, Telegram settings', icon: '📱' },
  { id: 'ai', name: 'AI', description: 'Claude API configuration', icon: '🤖' },
  { id: 'notifications', name: 'Notifications', description: 'Alert preferences', icon: '🔔' },
  { id: 'system', name: 'System', description: 'System and debug settings', icon: '⚙️' },
];

const MOCK_SETTINGS: ConfigSetting[] = [
  // Trading settings
  {
    key: 'trading_mode',
    label: 'Trading Mode',
    description: 'Current trading mode (SUPERVISED requires confirmation, PAPER is simulated, LIVE is real money)',
    type: 'select',
    value: 'SUPERVISED',
    options: ['SUPERVISED', 'PAPER', 'LIVE'],
    category: 'trading',
  },
  {
    key: 'max_position_pct',
    label: 'Max Position Size (%)',
    description: 'Maximum percentage of portfolio for a single position',
    type: 'number',
    value: 5,
    category: 'trading',
  },
  {
    key: 'max_daily_loss',
    label: 'Max Daily Loss ($)',
    description: 'Stop trading for the day if this loss is reached',
    type: 'number',
    value: 2500,
    category: 'trading',
  },
  {
    key: 'max_positions',
    label: 'Max Concurrent Positions',
    description: 'Maximum number of open positions at once',
    type: 'number',
    value: 5,
    category: 'trading',
  },
  {
    key: 'min_confidence',
    label: 'Min Confidence to Propose (%)',
    description: 'Minimum AI confidence required to generate a proposal',
    type: 'number',
    value: 65,
    category: 'trading',
  },
  {
    key: 'confirmation_timeout',
    label: 'Confirmation Timeout (sec)',
    description: 'Time before a proposal expires if not confirmed',
    type: 'number',
    value: 600,
    category: 'trading',
  },

  // Broker settings
  {
    key: 'broker_api_key',
    label: 'API Key',
    description: 'E*Trade API consumer key',
    type: 'password',
    value: '••••••••',
    category: 'broker',
  },
  {
    key: 'broker_api_secret',
    label: 'API Secret',
    description: 'E*Trade API consumer secret',
    type: 'password',
    value: '••••••••',
    category: 'broker',
  },
  {
    key: 'broker_sandbox',
    label: 'Use Sandbox',
    description: 'Connect to E*Trade sandbox environment instead of production',
    type: 'boolean',
    value: true,
    category: 'broker',
  },
  {
    key: 'broker_account_id',
    label: 'Account ID',
    description: 'E*Trade account ID for trading',
    type: 'text',
    value: '',
    category: 'broker',
    readonly: true,
  },

  // Messaging settings
  {
    key: 'whatsapp_enabled',
    label: 'WhatsApp Enabled',
    description: 'Enable WhatsApp notifications and trading confirmations',
    type: 'boolean',
    value: true,
    category: 'messaging',
  },
  {
    key: 'discord_enabled',
    label: 'Discord Enabled',
    description: 'Enable Discord bot for notifications',
    type: 'boolean',
    value: false,
    category: 'messaging',
  },
  {
    key: 'telegram_enabled',
    label: 'Telegram Enabled',
    description: 'Enable Telegram bot for notifications',
    type: 'boolean',
    value: false,
    category: 'messaging',
  },
  {
    key: 'whatsapp_number',
    label: 'WhatsApp Number',
    description: 'Your WhatsApp phone number for confirmations',
    type: 'text',
    value: '',
    category: 'messaging',
  },

  // AI settings
  {
    key: 'ai_model',
    label: 'Claude Model',
    description: 'Claude model to use for analysis',
    type: 'select',
    value: 'claude-sonnet-4-20250514',
    options: ['claude-sonnet-4-20250514', 'claude-3-opus-20240229', 'claude-3-haiku-20240307'],
    category: 'ai',
  },
  {
    key: 'ai_temperature',
    label: 'Temperature',
    description: 'AI response randomness (0.0 = deterministic, 1.0 = creative)',
    type: 'number',
    value: 0.3,
    category: 'ai',
  },
  {
    key: 'ai_max_tokens',
    label: 'Max Tokens',
    description: 'Maximum tokens for AI responses',
    type: 'number',
    value: 4096,
    category: 'ai',
  },

  // Notification settings
  {
    key: 'notify_proposals',
    label: 'Proposal Notifications',
    description: 'Send notifications when new proposals are generated',
    type: 'boolean',
    value: true,
    category: 'notifications',
  },
  {
    key: 'notify_executions',
    label: 'Execution Notifications',
    description: 'Send notifications when trades are executed',
    type: 'boolean',
    value: true,
    category: 'notifications',
  },
  {
    key: 'notify_stops',
    label: 'Stop Loss Notifications',
    description: 'Send notifications when stop losses are triggered',
    type: 'boolean',
    value: true,
    category: 'notifications',
  },
  {
    key: 'notify_expiry',
    label: 'Expiry Warnings',
    description: 'Send reminders before proposals expire',
    type: 'boolean',
    value: true,
    category: 'notifications',
  },

  // System settings
  {
    key: 'log_level',
    label: 'Log Level',
    description: 'Minimum log level to display',
    type: 'select',
    value: 'INFO',
    options: ['DEBUG', 'INFO', 'WARN', 'ERROR'],
    category: 'system',
  },
  {
    key: 'auto_reconnect',
    label: 'Auto Reconnect',
    description: 'Automatically reconnect on connection loss',
    type: 'boolean',
    value: true,
    category: 'system',
  },
  {
    key: 'debug_mode',
    label: 'Debug Mode',
    description: 'Enable debug logging and additional diagnostic info',
    type: 'boolean',
    value: false,
    category: 'system',
  },
];

/**
 * ConfigPage - System configuration view
 * Allows viewing and editing system settings organized by category
 */
export default function ConfigPage() {
  const {
    sections,
    settings,
    selectedSection,
    hasUnsavedChanges,
    pendingChanges,
    setSections,
    setSettings,
    setSelectedSection,
    updateSetting,
    saveChanges,
    discardChanges,
  } = useConfigStore();

  // Load initial data
  useEffect(() => {
    if (sections.length === 0) {
      setSections(MOCK_SECTIONS);
    }
    if (settings.length === 0) {
      setSettings(MOCK_SETTINGS);
    }
  }, [sections.length, settings.length, setSections, setSettings]);

  // Get settings for selected section
  const sectionSettings = settings.filter((s) => s.category === selectedSection);
  const selectedSectionData = sections.find((s) => s.id === selectedSection);

  return (
    <TerminalFrame>
      <Header />
      <Navigation />

      <div className="config-page">
        <div className="config-content">
          {/* Section Navigation */}
          <div className="section-nav">
            <TerminalPanel title="SECTIONS">
              <div className="section-list">
                {sections.map((section) => (
                  <button
                    key={section.id}
                    className={`section-item ${selectedSection === section.id ? 'active' : ''}`}
                    onClick={() => setSelectedSection(section.id)}
                  >
                    <span className="section-icon">{section.icon}</span>
                    <div className="section-info">
                      <span className="section-name">{section.name}</span>
                      <span className="section-desc">{section.description}</span>
                    </div>
                  </button>
                ))}
              </div>
            </TerminalPanel>
          </div>

          {/* Settings Panel */}
          <div className="settings-panel">
            {selectedSectionData && (
              <ConfigPanel
                title={`${selectedSectionData.name.toUpperCase()} SETTINGS`}
                settings={sectionSettings}
                pendingChanges={pendingChanges}
                onUpdateSetting={updateSetting}
              />
            )}
          </div>
        </div>

        {/* Actions Bar */}
        {hasUnsavedChanges && (
          <div className="actions-bar">
            <TerminalText variant="warning">
              You have unsaved changes
            </TerminalText>
            <div className="action-buttons">
              <TerminalButton variant="ghost" onClick={discardChanges}>
                Discard
              </TerminalButton>
              <TerminalButton variant="primary" onClick={saveChanges}>
                Save Changes
              </TerminalButton>
            </div>
          </div>
        )}
      </div>

      <StatusBar />

      <style jsx>{`
        .config-page {
          flex: 1;
          display: flex;
          flex-direction: column;
          overflow: hidden;
        }

        .config-content {
          flex: 1;
          display: grid;
          grid-template-columns: 280px 1fr;
          gap: 1rem;
          padding: 1rem;
          overflow: hidden;
        }

        .section-nav {
          overflow: auto;
        }

        .section-list {
          display: flex;
          flex-direction: column;
          gap: 0.25rem;
        }

        .section-item {
          display: flex;
          align-items: center;
          gap: 0.75rem;
          padding: 0.75rem;
          background: transparent;
          border: 1px solid transparent;
          cursor: pointer;
          text-align: left;
          transition: all 0.15s ease;
        }

        .section-item:hover {
          background-color: var(--bg-primary, #0a0a0a);
          border-color: var(--border-color, #333333);
        }

        .section-item.active {
          background-color: rgba(0, 255, 65, 0.05);
          border-color: var(--terminal-green, #00ff41);
        }

        .section-icon {
          font-size: 1.25rem;
          width: 2rem;
          text-align: center;
        }

        .section-info {
          display: flex;
          flex-direction: column;
          gap: 0.125rem;
          min-width: 0;
        }

        .section-name {
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 0.875rem;
          font-weight: 600;
          color: var(--text-primary, #e0e0e0);
        }

        .section-item.active .section-name {
          color: var(--terminal-green, #00ff41);
        }

        .section-desc {
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 0.6875rem;
          color: var(--text-dim, #666666);
          white-space: nowrap;
          overflow: hidden;
          text-overflow: ellipsis;
        }

        .settings-panel {
          overflow: auto;
        }

        .actions-bar {
          display: flex;
          justify-content: space-between;
          align-items: center;
          padding: 0.75rem 1rem;
          background-color: var(--bg-secondary, #111111);
          border-top: 1px solid var(--terminal-amber, #ffb000);
        }

        .action-buttons {
          display: flex;
          gap: 0.75rem;
        }
      `}</style>
    </TerminalFrame>
  );
}
