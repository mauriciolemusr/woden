'use client';

import { useEffect, useState } from 'react';
import { useUIStore } from '@/stores/uiStore';
import { useSettings } from '@/hooks/useSettings';
import { DiagnosticsTab } from './DiagnosticsTab';
import { TradingTab } from './TradingTab';
import { CredentialsTab } from './CredentialsTab';
import { NotificationsTab } from './NotificationsTab';

type TabId = 'diagnostics' | 'trading' | 'credentials' | 'notifications';

interface TabDef {
  id: TabId;
  label: string;
  icon: React.ReactNode;
}

const TABS: TabDef[] = [
  { id: 'diagnostics', label: 'Diagnostics', icon: <PulseIcon /> },
  { id: 'trading', label: 'Trading', icon: <ShieldIcon /> },
  { id: 'credentials', label: 'Credentials', icon: <KeyIcon /> },
  { id: 'notifications', label: 'Alerts', icon: <BellIcon /> },
];

function CloseIcon() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <path d="M18 6 6 18" />
      <path d="m6 6 12 12" />
    </svg>
  );
}

function PulseIcon() {
  return (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <path d="M22 12h-2.48a2 2 0 0 0-1.93 1.46l-2.35 8.36a.25.25 0 0 1-.48 0L9.24 2.18a.25.25 0 0 0-.48 0l-2.35 8.36A2 2 0 0 1 4.49 12H2" />
    </svg>
  );
}

function ShieldIcon() {
  return (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <path d="M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z" />
    </svg>
  );
}

function KeyIcon() {
  return (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <path d="m15.5 7.5 2.3 2.3a1 1 0 0 0 1.4 0l2.1-2.1a1 1 0 0 0 0-1.4L19 4" />
      <path d="m21 2-9.6 9.6" />
      <circle cx="7.5" cy="15.5" r="5.5" />
    </svg>
  );
}

function BellIcon() {
  return (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9" /><path d="M10.3 21a1.94 1.94 0 0 0 3.4 0" />
    </svg>
  );
}

export function SettingsPanel() {
  const isOpen = useUIStore((s) => s.settingsOpen);
  const closeSettings = useUIStore((s) => s.closeSettings);
  const settingsHook = useSettings(isOpen);
  const [activeTab, setActiveTab] = useState<TabId>('diagnostics');

  // Escape key to close
  useEffect(() => {
    if (!isOpen) return;
    const handler = (e: KeyboardEvent) => {
      if (e.key === 'Escape') closeSettings();
    };
    window.addEventListener('keydown', handler);
    return () => window.removeEventListener('keydown', handler);
  }, [isOpen, closeSettings]);

  if (!isOpen) return null;

  const { loading, error } = settingsHook;

  return (
    <>
      {/* Backdrop */}
      <div
        className="fixed inset-0 z-40 bg-black/60 transition-opacity"
        onClick={closeSettings}
      />

      {/* Panel */}
      <div className="fixed right-0 top-0 z-50 flex h-full w-full max-w-[480px] flex-col bg-woden-surface shadow-2xl animate-woden-slidein-right">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-woden-border px-4 py-3">
          <h2 className="text-base font-semibold text-woden-accent">Control Panel</h2>
          <button
            onClick={closeSettings}
            className="rounded p-1 text-woden-muted transition-colors hover:bg-woden-border/50 hover:text-woden-text"
          >
            <CloseIcon />
          </button>
        </div>

        {/* Tab bar */}
        <div className="flex border-b border-woden-border">
          {TABS.map((tab) => (
            <button
              key={tab.id}
              onClick={() => setActiveTab(tab.id)}
              className={`
                flex flex-1 items-center justify-center gap-1.5 px-2 py-2.5 text-xs font-medium transition-colors
                ${activeTab === tab.id
                  ? 'border-b-2 border-woden-accent text-woden-accent'
                  : 'text-woden-muted hover:text-woden-text hover:bg-woden-border/20'
                }
              `}
            >
              <span className={activeTab === tab.id ? 'text-woden-accent' : 'text-woden-muted'}>{tab.icon}</span>
              <span className="hidden sm:inline">{tab.label}</span>
            </button>
          ))}
        </div>

        {/* Body */}
        <div className="flex-1 overflow-y-auto">
          {loading && activeTab !== 'diagnostics' && (
            <div className="flex items-center justify-center py-12">
              <span className="text-sm text-woden-muted animate-woden-pulse">Loading...</span>
            </div>
          )}

          {error && activeTab !== 'diagnostics' && (
            <div className="mx-4 mt-4 rounded border border-woden-loss/30 bg-woden-loss/10 px-3 py-2 text-sm text-woden-loss">
              {error}
            </div>
          )}

          <DiagnosticsTab active={activeTab === 'diagnostics'} />

          {!loading && !error && (
            <>
              <TradingTab active={activeTab === 'trading'} settings={settingsHook} />
              <CredentialsTab active={activeTab === 'credentials'} settings={settingsHook} />
              <NotificationsTab active={activeTab === 'notifications'} settings={settingsHook} />
            </>
          )}
        </div>

        {/* Footer */}
        <div className="border-t border-woden-border px-4 py-2 text-[11px] text-woden-muted">
          Credentials save to DB (encrypted). Runtime settings save automatically.
        </div>
      </div>
    </>
  );
}

export default SettingsPanel;
