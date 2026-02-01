'use client';

// Force dynamic rendering to prevent SSG issues with client-side stores
export const dynamic = 'force-dynamic';

import React, { useState, useCallback } from 'react';
import { TerminalPanel } from '@/components/shared/TerminalPanel';
import { TerminalText } from '@/components/shared/TerminalText';
import { TerminalButton } from '@/components/shared/TerminalButton';
import { ConfigPanel } from '@/components/config/ConfigPanel';
import { ConnectionTestPanel } from '@/components/config/ConnectionTestPanel';
import { TradeFlowTestPanel } from '@/components/config/TradeFlowTestPanel';
import { TestLogViewer, LogEntry } from '@/components/config/TestLogViewer';
import { WhatsAppSection } from '@/components/config/WhatsAppSection';
import { useConfigStore, defaultSections, defaultSettings } from '@/stores/configStore';

/**
 * SystemTestSection - Container for system test panels
 * Shows connection tests, trade flow tests, and combined logs
 */
function SystemTestSection() {
  const [logs, setLogs] = useState<LogEntry[]>([]);

  const handleLog = useCallback((entry: LogEntry) => {
    setLogs((prev) => [...prev, entry]);
  }, []);

  const clearLogs = useCallback(() => {
    setLogs([]);
  }, []);

  return (
    <div className="system-test-section">
      <TerminalPanel
        title="SYSTEM TEST"
        headerActions={
          <TerminalButton variant="ghost" size="sm" onClick={clearLogs}>
            Clear Logs
          </TerminalButton>
        }
      >
        <div className="test-description">
          <p>
            Run diagnostics to verify system health and test the complete trade flow.
            All trade tests run in <strong>PAPER MODE</strong> - no real trades will be executed.
          </p>
        </div>
      </TerminalPanel>

      <div className="test-panels">
        <ConnectionTestPanel onLog={handleLog} />
        <TradeFlowTestPanel onLog={handleLog} />
      </div>

      <TestLogViewer logs={logs} title="TEST OUTPUT" maxHeight="400px" />

      <style jsx>{`
        .system-test-section {
          display: flex;
          flex-direction: column;
          gap: 1rem;
        }

        .test-description {
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 0.8125rem;
          color: var(--text-dim, #666666);
        }

        .test-description p {
          margin: 0;
        }

        .test-description strong {
          color: var(--terminal-amber, #ffb000);
        }

        .test-panels {
          display: flex;
          flex-direction: column;
          gap: 1rem;
        }
      `}</style>
    </div>
  );
}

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
    setSelectedSection,
    setSections,
    setSettings,
    updateSetting,
    saveChanges,
    discardChanges,
  } = useConfigStore();

  // Initialize store with defaults on mount
  React.useEffect(() => {
    if (sections.length === 0) {
      setSections(defaultSections);
    }
    if (settings.length === 0) {
      setSettings(defaultSettings);
    }
  }, [sections.length, settings.length, setSections, setSettings]);

  // Get settings for selected section
  const sectionSettings = settings.filter((s) => s.category === selectedSection);
  const selectedSectionData = sections.find((s) => s.id === selectedSection);

  // Check if we're in a special section
  const isSystemTestSection = selectedSection === 'system-test';
  const isMessagingSection = selectedSection === 'messaging';

  return (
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

          {/* Settings Panel or Special Sections */}
          <div className="settings-panel">
            {isSystemTestSection ? (
              <SystemTestSection />
            ) : isMessagingSection ? (
              <div className="messaging-section">
                <WhatsAppSection />
                {/* Standard messaging settings below WhatsApp */}
                {selectedSectionData && sectionSettings.length > 0 && (
                  <ConfigPanel
                    title="MESSAGING SETTINGS"
                    settings={sectionSettings}
                    pendingChanges={pendingChanges}
                    onUpdateSetting={updateSetting}
                  />
                )}
              </div>
            ) : (
              selectedSectionData && (
                <ConfigPanel
                  title={`${selectedSectionData.name.toUpperCase()} SETTINGS`}
                  settings={sectionSettings}
                  pendingChanges={pendingChanges}
                  onUpdateSetting={updateSetting}
                />
              )
            )}
          </div>
        </div>

        {/* Actions Bar */}
        {hasUnsavedChanges && !isSystemTestSection && !isMessagingSection && (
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

        .messaging-section {
          display: flex;
          flex-direction: column;
          gap: 1rem;
        }
        `}</style>
    </div>
  );
}
