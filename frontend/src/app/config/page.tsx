'use client';

// Force dynamic rendering to prevent SSG issues with client-side stores
export const dynamic = 'force-dynamic';

import React, { useState, useCallback, useEffect, useMemo } from 'react';
import { TerminalPanel } from '@/components/shared/TerminalPanel';
import { TerminalText } from '@/components/shared/TerminalText';
import { TerminalButton } from '@/components/shared/TerminalButton';
import { ConfigPanel } from '@/components/config/ConfigPanel';
import { ConnectionTestPanel } from '@/components/config/ConnectionTestPanel';
import { TradeFlowTestPanel } from '@/components/config/TradeFlowTestPanel';
import { TestLogViewer, LogEntry } from '@/components/config/TestLogViewer';
import { WhatsAppSection } from '@/components/config/WhatsAppSection';
import { SystemCoreVisualization, SatelliteData, SystemStatus } from '@/components/config/SystemCoreVisualization';
import { ConfigSectionCard, SectionStatus } from '@/components/config/ConfigSectionCard';
import { SettingsGroup } from '@/components/config/SettingsGroup';
import { DiagnosticsPanel, DiagnosticLog } from '@/components/config/DiagnosticsPanel';
import { ApiSettingsSection } from '@/components/config/ApiSettingsSection';
import { useConfigStore, defaultSections, defaultSettings } from '@/stores/configStore';

/**
 * SystemTestSection - Container for system test panels
 * Shows connection tests, trade flow tests, and combined logs
 */
function SystemTestSection({ onLog }: { onLog: (entry: LogEntry) => void }) {
  const [logs, setLogs] = useState<LogEntry[]>([]);

  const handleLog = useCallback((entry: LogEntry) => {
    setLogs((prev) => [...prev, entry]);
    onLog(entry);
  }, [onLog]);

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
 * Industrial command center dashboard design
 */
export default function ConfigPage() {
  const {
    sections,
    settings,
    selectedSection,
    hasUnsavedChanges,
    pendingChanges,
    validationErrors,
    systemHealth,
    sectionHealth,
    isLoading,
    isSaving,
    loadError,
    saveError,
    setSelectedSection,
    setSections,
    setSettings,
    updateSetting,
    saveChanges,
    discardChanges,
    updateConnectionStatus,
    updateSectionHealth,
    loadConfig,
    clearErrors,
  } = useConfigStore();

  // Diagnostic logs state
  const [diagnosticLogs, setDiagnosticLogs] = useState<DiagnosticLog[]>([]);
  const [isTestRunning, setIsTestRunning] = useState(false);
  const [showErrorToast, setShowErrorToast] = useState(false);

  useEffect(() => {
    // Initialize sections with defaults
    if (sections.length === 0) {
      setSections(defaultSections);
    }
    if (settings.length === 0) {
      setSettings(defaultSettings);
    }
    // Load config from backend on mount
    loadConfig();
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // Show error toast when there's an error
  useEffect(() => {
    if (loadError || saveError) {
      setShowErrorToast(true);
      // Auto-dismiss after 5 seconds
      const timer = setTimeout(() => {
        setShowErrorToast(false);
        clearErrors();
      }, 5000);
      return () => clearTimeout(timer);
    }
  }, [loadError, saveError, clearErrors]);

  // Initialize section health and system health on mount
  useEffect(() => {
    // Compute section health based on settings
    sections.forEach((section) => {
      const sectionSettings = settings.filter((s) => s.category === section.id);
      if (sectionSettings.length === 0 && section.id !== 'system-test') {
        updateSectionHealth(section.id, { status: 'pending', completionPercentage: 0 });
        return;
      }

      // Check if all settings have values
      const configuredCount = sectionSettings.filter((s) => {
        if (s.type === 'boolean') return true; // Booleans are always "configured"
        if (s.type === 'status') return true; // Status fields are read-only
        return s.value !== '' && s.value !== null && s.value !== undefined;
      }).length;

      const percentage = sectionSettings.length > 0
        ? Math.round((configuredCount / sectionSettings.length) * 100)
        : 100;

      // Determine status
      let status: SectionStatus = 'pending';
      if (section.id === 'system-test') {
        status = 'configured';
      } else if (percentage === 100) {
        status = 'configured';
      } else if (percentage > 0) {
        status = 'needs-attention';
      }

      updateSectionHealth(section.id, { status, completionPercentage: percentage });
    });

    // Simulate initial connection status (in real app, this would come from health checks)
    updateConnectionStatus('gateway', 'online', 45);
    updateConnectionStatus('database', 'online', 12);
    updateConnectionStatus('websocket', 'online', 8);
    updateConnectionStatus('broker', 'online', 120);
  }, [sections, settings, updateSectionHealth, updateConnectionStatus]);

  // Get settings for selected section
  const sectionSettings = settings.filter((s) => s.category === selectedSection);
  const selectedSectionData = sections.find((s) => s.id === selectedSection);

  // Check if we're in a special section
  const isSystemTestSection = selectedSection === 'system-test';
  const isMessagingSection = selectedSection === 'messaging';
  const isApiSection = selectedSection === 'api';

  // Map system health to satellites
  const satellites: SatelliteData[] = useMemo(() => [
    { id: 'database', name: 'DB', status: systemHealth.connections.database, latency: systemHealth.latencies.database },
    { id: 'broker', name: 'BROKER', status: systemHealth.connections.broker, latency: systemHealth.latencies.broker },
    { id: 'websocket', name: 'WS', status: systemHealth.connections.websocket, latency: systemHealth.latencies.websocket },
    { id: 'gateway', name: 'API', status: systemHealth.connections.gateway, latency: systemHealth.latencies.gateway },
  ], [systemHealth]);

  // Map section health to cards
  const getSectionStatus = (sectionId: string): SectionStatus => {
    const health = sectionHealth.find((s) => s.id === sectionId);
    return health?.status || 'pending';
  };

  const getSectionCompletion = (sectionId: string): number => {
    const health = sectionHealth.find((s) => s.id === sectionId);
    return health?.completionPercentage || 0;
  };

  // Handle satellite click
  const handleSatelliteClick = useCallback((id: string) => {
    // Map satellite IDs to sections
    const sectionMap: Record<string, string> = {
      database: 'database',
      broker: 'trading',
      websocket: 'server',
      gateway: 'server',
    };
    const targetSection = sectionMap[id];
    if (targetSection) {
      setSelectedSection(targetSection);
    }
  }, [setSelectedSection]);

  // Handle log from test sections
  const handleLog = useCallback((entry: LogEntry) => {
    setDiagnosticLogs((prev) => [...prev, {
      timestamp: entry.timestamp,
      level: entry.level,
      message: entry.message,
    }]);
  }, []);

  // Handle run tests from diagnostics panel
  const handleRunTests = useCallback(() => {
    setSelectedSection('system-test');
    setIsTestRunning(true);
    // Auto-reset after a delay (actual tests will control this)
    setTimeout(() => setIsTestRunning(false), 5000);
  }, [setSelectedSection]);

  // Handle export config
  const handleExportConfig = useCallback(() => {
    const configData = {
      settings: settings.filter((s) => !s.readonly && !s.masked),
      exportedAt: new Date().toISOString(),
    };
    const blob = new Blob([JSON.stringify(configData, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `woden-config-${new Date().toISOString().split('T')[0]}.json`;
    a.click();
    URL.revokeObjectURL(url);

    setDiagnosticLogs((prev) => [...prev, {
      timestamp: new Date(),
      level: 'success',
      message: 'Configuration exported successfully',
    }]);
  }, [settings]);

  // Handle reset defaults
  const handleResetDefaults = useCallback(() => {
    discardChanges();
    setDiagnosticLogs((prev) => [...prev, {
      timestamp: new Date(),
      level: 'info',
      message: 'Configuration reset to defaults',
    }]);
  }, [discardChanges]);

  return (
    <div className="config-page">
      {/* Loading Overlay */}
      {isLoading && (
        <div className="loading-overlay">
          <div className="loading-spinner">
            <div className="spinner-ring"></div>
            <span className="spinner-text">LOADING CONFIG...</span>
          </div>
        </div>
      )}

      {/* Error Toast */}
      {showErrorToast && (loadError || saveError) && (
        <div className="error-toast" onClick={() => { setShowErrorToast(false); clearErrors(); }}>
          <span className="error-icon">!</span>
          <span className="error-message">{loadError || saveError}</span>
          <span className="error-dismiss">×</span>
        </div>
      )}

      {/* Top Row: System Core + Diagnostics */}
      <div className="top-row">
        <div className="core-section">
          <TerminalPanel title="SYSTEM CORE">
            <SystemCoreVisualization
              systemStatus={systemHealth.overall as SystemStatus}
              satellites={satellites}
              onSatelliteClick={handleSatelliteClick}
              healthPercentage={systemHealth.percentage}
            />
          </TerminalPanel>
        </div>
        <div className="diagnostics-section">
          <DiagnosticsPanel
            logs={diagnosticLogs}
            onRunTests={handleRunTests}
            onExportConfig={handleExportConfig}
            onResetDefaults={handleResetDefaults}
            isTestRunning={isTestRunning}
          />
        </div>
      </div>

      {/* Middle Row: Section Cards Grid */}
      <div className="sections-grid">
        {sections.map((section) => (
          <ConfigSectionCard
            key={section.id}
            id={section.id}
            name={section.name}
            description={section.description}
            icon={section.icon}
            status={getSectionStatus(section.id)}
            completionPercentage={getSectionCompletion(section.id)}
            isSelected={selectedSection === section.id}
            onClick={() => setSelectedSection(section.id)}
          />
        ))}
      </div>

      {/* Bottom Row: Selected Section Settings */}
      <div className="settings-section">
        {isSystemTestSection ? (
          <SystemTestSection onLog={handleLog} />
        ) : isMessagingSection ? (
          <div className="messaging-section">
            <WhatsAppSection />
            {selectedSectionData && sectionSettings.length > 0 && (
              <SettingsGroup
                title="MESSAGING SETTINGS"
                settings={sectionSettings}
                pendingChanges={pendingChanges}
                validationErrors={validationErrors}
                onUpdateSetting={updateSetting}
              />
            )}
          </div>
        ) : isApiSection ? (
          <ApiSettingsSection
            settings={sectionSettings}
            pendingChanges={pendingChanges}
            validationErrors={validationErrors}
            onUpdateSetting={updateSetting}
          />
        ) : (
          selectedSectionData && (
            <SettingsGroup
              title={`${selectedSectionData.name.toUpperCase()} SETTINGS`}
              settings={sectionSettings}
              pendingChanges={pendingChanges}
              validationErrors={validationErrors}
              onUpdateSetting={updateSetting}
            />
          )
        )}
      </div>

      {/* Actions Bar */}
      {hasUnsavedChanges && !isSystemTestSection && (
        <div className="actions-bar">
          <TerminalText variant="warning">
            You have unsaved changes
          </TerminalText>
          <div className="action-buttons">
            <TerminalButton variant="ghost" onClick={discardChanges} disabled={isSaving}>
              Discard
            </TerminalButton>
            <TerminalButton variant="primary" onClick={saveChanges} disabled={isSaving}>
              {isSaving ? 'Saving...' : 'Save Changes'}
            </TerminalButton>
          </div>
        </div>
      )}

      <style jsx>{`
        .config-page {
          flex: 1;
          display: flex;
          flex-direction: column;
          gap: 1rem;
          padding: 1rem;
          overflow: auto;
          position: relative;

          /* Custom CSS variables for config dashboard */
          --core-glow-healthy: rgba(0, 255, 65, 0.4);
          --core-glow-warning: rgba(255, 176, 0, 0.4);
          --core-glow-critical: rgba(255, 51, 51, 0.4);
          --satellite-orbit-duration: 20s;
          --card-lift-distance: -4px;
        }

        /* Loading Overlay */
        .loading-overlay {
          position: absolute;
          top: 0;
          left: 0;
          right: 0;
          bottom: 0;
          background: rgba(0, 0, 0, 0.85);
          display: flex;
          align-items: center;
          justify-content: center;
          z-index: 100;
        }

        .loading-spinner {
          display: flex;
          flex-direction: column;
          align-items: center;
          gap: 1rem;
        }

        .spinner-ring {
          width: 48px;
          height: 48px;
          border: 3px solid var(--text-dim, #666666);
          border-top-color: var(--terminal-amber, #ffb000);
          border-radius: 50%;
          animation: spin 1s linear infinite;
        }

        @keyframes spin {
          to {
            transform: rotate(360deg);
          }
        }

        .spinner-text {
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 0.875rem;
          color: var(--terminal-amber, #ffb000);
          letter-spacing: 0.1em;
        }

        /* Error Toast */
        .error-toast {
          position: fixed;
          top: 1rem;
          right: 1rem;
          display: flex;
          align-items: center;
          gap: 0.75rem;
          padding: 0.75rem 1rem;
          background: rgba(255, 51, 51, 0.15);
          border: 1px solid var(--terminal-red, #ff3333);
          border-radius: 4px;
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 0.8125rem;
          color: var(--terminal-red, #ff3333);
          cursor: pointer;
          z-index: 200;
          animation: slideIn 0.3s ease-out;
        }

        @keyframes slideIn {
          from {
            transform: translateX(100%);
            opacity: 0;
          }
          to {
            transform: translateX(0);
            opacity: 1;
          }
        }

        .error-icon {
          display: flex;
          align-items: center;
          justify-content: center;
          width: 20px;
          height: 20px;
          background: var(--terminal-red, #ff3333);
          color: black;
          border-radius: 50%;
          font-weight: bold;
          font-size: 0.75rem;
        }

        .error-message {
          max-width: 300px;
          overflow: hidden;
          text-overflow: ellipsis;
          white-space: nowrap;
        }

        .error-dismiss {
          font-size: 1.25rem;
          opacity: 0.7;
          transition: opacity 0.2s;
        }

        .error-toast:hover .error-dismiss {
          opacity: 1;
        }

        .top-row {
          display: grid;
          grid-template-columns: 1fr 1fr;
          gap: 1rem;
          min-height: 280px;
        }

        .core-section {
          display: flex;
        }

        .core-section :global(.terminal-panel) {
          flex: 1;
        }

        .diagnostics-section {
          display: flex;
        }

        .sections-grid {
          display: grid;
          grid-template-columns: repeat(auto-fill, minmax(180px, 1fr));
          gap: 0.75rem;
        }

        .settings-section {
          flex: 1;
          min-height: 200px;
        }

        .messaging-section {
          display: flex;
          flex-direction: column;
          gap: 1rem;
        }

        .actions-bar {
          display: flex;
          justify-content: space-between;
          align-items: center;
          padding: 0.75rem 1rem;
          background-color: var(--bg-secondary, #111111);
          border-top: 1px solid var(--terminal-amber, #ffb000);
          position: sticky;
          bottom: 0;
          margin: 0 -1rem -1rem;
        }

        .action-buttons {
          display: flex;
          gap: 0.75rem;
        }

        /* Responsive adjustments */
        @media (max-width: 900px) {
          .top-row {
            grid-template-columns: 1fr;
          }

          .sections-grid {
            grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
          }
        }

        @media (max-width: 600px) {
          .sections-grid {
            grid-template-columns: repeat(2, 1fr);
          }
        }
      `}</style>
    </div>
  );
}
