'use client';

import { useState, useCallback, useEffect } from 'react';
import type { UseSettingsReturn, EnvVar } from '@/hooks/useSettings';

interface CredentialGroup {
  label: string;
  icon: React.ReactNode;
  keys: { envKey: string; label: string }[];
}

const CREDENTIAL_GROUPS: CredentialGroup[] = [
  {
    label: 'Claude AI',
    icon: <BrainSvg />,
    keys: [
      { envKey: 'ANTHROPIC_API_KEY', label: 'API Key' },
      { envKey: 'CLAUDE_MODEL', label: 'Model' },
      { envKey: 'CLAUDE_DAILY_SPEND_LIMIT', label: 'Daily Spend Limit ($)' },
    ],
  },
  {
    label: 'E*Trade',
    icon: <TrendingSvg />,
    keys: [
      { envKey: 'ETRADE_CONSUMER_KEY', label: 'Consumer Key' },
      { envKey: 'ETRADE_CONSUMER_SECRET', label: 'Consumer Secret' },
    ],
  },
  {
    label: 'Data',
    icon: <ChartSvg />,
    keys: [
      { envKey: 'FMP_API_KEY', label: 'FMP API Key' },
    ],
  },
  {
    label: 'Telegram',
    icon: <PhoneSvg />,
    keys: [
      { envKey: 'TELEGRAM_TOKEN', label: 'Bot Token' },
      { envKey: 'TELEGRAM_CHAT_ID', label: 'Chat ID' },
    ],
  },
  {
    label: 'Database',
    icon: <DatabaseSvg />,
    keys: [
      { envKey: 'DATABASE_URL', label: 'Database URL' },
    ],
  },
  {
    label: 'Ravens (Ollama)',
    icon: <RavenSvg />,
    keys: [
      { envKey: 'OLLAMA_API_KEY', label: 'Ollama Cloud API Key' },
    ],
  },
];

interface CredentialsTabProps {
  active: boolean;
  settings: UseSettingsReturn;
}

export function CredentialsTab({ active, settings }: CredentialsTabProps) {
  if (!active) return null;

  // Build a lookup of current env var values across all categories
  const envLookup: Record<string, EnvVar> = {};
  for (const vars of Object.values(settings.data.envVars)) {
    for (const v of vars) {
      envLookup[v.key] = v;
    }
  }

  return (
    <div className="space-y-4 p-3 animate-woden-fadein">
      <p className="text-xs text-woden-muted px-1">
        Credentials are encrypted and saved to the database. Changes to most keys require a restart.
      </p>

      {CREDENTIAL_GROUPS.map((group) => (
        <div key={group.label}>
          <div className="flex items-center gap-2 px-1 mb-1.5">
            <span className="text-woden-accent/70">{group.icon}</span>
            <span className="text-xs font-medium text-woden-text uppercase tracking-wider">{group.label}</span>
          </div>
          {group.label === 'E*Trade' && <ETradeAuth />}
          <div className="space-y-1">
            {group.keys.map((cred) => (
              <CredentialField
                key={cred.envKey}
                envKey={cred.envKey}
                label={cred.label}
                currentValue={envLookup[cred.envKey]?.value}
                sensitive={envLookup[cred.envKey]?.sensitive ?? true}
                restartRequired={envLookup[cred.envKey]?.restart_required ?? true}
                onSave={settings.updateCredential}
              />
            ))}
          </div>
        </div>
      ))}
    </div>
  );
}

// E*Trade OAuth connect widget
type AuthStatus = 'connected' | 'expired' | 'disconnected' | 'loading' | 'error';

function ETradeAuth() {
  const [status, setStatus] = useState<AuthStatus>('loading');
  const [expiresAt, setExpiresAt] = useState<string | null>(null);
  const [verifier, setVerifier] = useState('');
  const [showVerifier, setShowVerifier] = useState(false);
  const [feedback, setFeedback] = useState<{ type: 'success' | 'error'; msg: string } | null>(null);
  const [busy, setBusy] = useState(false);

  const API = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8765';

  const fetchStatus = useCallback(async () => {
    try {
      const res = await fetch(`${API}/api/auth/status`);
      if (!res.ok) { setStatus('error'); return; }
      const data = await res.json();
      if (data.authenticated) {
        setStatus('connected');
        setExpiresAt(data.token_info?.expires_at ?? null);
      } else if (data.token_info?.is_expired) {
        setStatus('expired');
      } else {
        setStatus('disconnected');
      }
    } catch {
      setStatus('error');
    }
  }, [API]);

  useEffect(() => { fetchStatus(); }, [fetchStatus]);

  const handleConnect = useCallback(async () => {
    setBusy(true);
    setFeedback(null);
    try {
      const res = await fetch(`${API}/api/auth/start`, { method: 'POST' });
      if (!res.ok) throw new Error((await res.json()).detail || 'Failed to start auth');
      const data = await res.json();
      window.open(data.authorize_url, '_blank', 'noopener');
      setShowVerifier(true);
    } catch (e: any) {
      setFeedback({ type: 'error', msg: e.message });
    } finally {
      setBusy(false);
    }
  }, [API]);

  const handleSubmitVerifier = useCallback(async () => {
    if (!verifier.trim()) return;
    setBusy(true);
    setFeedback(null);
    try {
      const res = await fetch(`${API}/api/auth/complete`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ verifier: verifier.trim() }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'Failed to complete auth');
      setFeedback({ type: 'success', msg: 'Connected to E*Trade' });
      setShowVerifier(false);
      setVerifier('');
      await fetchStatus();
    } catch (e: any) {
      setFeedback({ type: 'error', msg: e.message });
    } finally {
      setBusy(false);
    }
  }, [API, verifier, fetchStatus]);

  const statusLabel = {
    loading: 'Checking...',
    connected: 'Connected',
    expired: 'Expired',
    disconnected: 'Disconnected',
    error: 'Unavailable',
  }[status];

  const statusColor = {
    loading: 'text-woden-muted',
    connected: 'text-emerald-400',
    expired: 'text-amber-400',
    disconnected: 'text-woden-muted/60',
    error: 'text-red-400',
  }[status];

  const dotColor = {
    loading: 'bg-woden-muted',
    connected: 'bg-emerald-400',
    expired: 'bg-amber-400',
    disconnected: 'bg-woden-muted/40',
    error: 'bg-red-400',
  }[status];

  const showButton = status !== 'loading';
  const buttonLabel = status === 'connected' ? 'Reconnect' : status === 'expired' ? 'Reconnect' : 'Connect';

  return (
    <div className="rounded-lg bg-woden-bg/60 px-3 py-2.5 mb-1 animate-woden-fadein">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <span className={`inline-block w-1.5 h-1.5 rounded-full ${dotColor}`} />
          <span className={`text-xs font-medium ${statusColor}`}>{statusLabel}</span>
          {status === 'connected' && expiresAt && (
            <span className="text-[10px] text-woden-muted">
              expires {new Date(expiresAt).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}
            </span>
          )}
        </div>
        {showButton && !showVerifier && (
          <button
            onClick={handleConnect}
            disabled={busy}
            className="rounded px-2.5 py-0.5 text-[11px] font-medium text-woden-accent transition-colors hover:bg-woden-accent/10 disabled:opacity-40"
          >
            {busy ? '...' : buttonLabel}
          </button>
        )}
      </div>

      {showVerifier && (
        <div className="mt-2 flex items-center gap-2 animate-woden-fadein">
          <input
            type="text"
            value={verifier}
            onChange={(e) => setVerifier(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') handleSubmitVerifier();
              if (e.key === 'Escape') { setShowVerifier(false); setVerifier(''); }
            }}
            placeholder="Paste verifier code from E*Trade"
            autoFocus
            className="flex-1 rounded border border-woden-accent/30 bg-woden-bg px-2 py-1 text-sm text-woden-text outline-none placeholder:text-woden-muted/40 focus:border-woden-accent"
          />
          <button
            onClick={handleSubmitVerifier}
            disabled={busy || !verifier.trim()}
            className="rounded bg-woden-accent/20 px-2.5 py-1 text-xs font-medium text-woden-accent transition-colors hover:bg-woden-accent/30 disabled:opacity-40"
          >
            {busy ? '...' : 'Submit'}
          </button>
          <button
            onClick={() => { setShowVerifier(false); setVerifier(''); setFeedback(null); }}
            className="rounded px-2 py-1 text-xs text-woden-muted transition-colors hover:text-woden-text"
          >
            Cancel
          </button>
        </div>
      )}

      {feedback && (
        <p className={`mt-1.5 text-[11px] animate-woden-fadein ${
          feedback.type === 'success' ? 'text-emerald-400' : 'text-red-400'
        }`}>
          {feedback.msg}
        </p>
      )}
    </div>
  );
}

interface CredentialFieldProps {
  envKey: string;
  label: string;
  currentValue?: string;
  sensitive: boolean;
  restartRequired: boolean;
  onSave: (key: string, value: string) => Promise<{ success: boolean; restart_required: boolean; message: string }>;
}

function CredentialField({ envKey, label, currentValue, sensitive, restartRequired, onSave }: CredentialFieldProps) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState('');
  const [saving, setSaving] = useState(false);
  const [feedback, setFeedback] = useState<{ type: 'success' | 'error'; msg: string } | null>(null);

  const handleEdit = useCallback(() => {
    setDraft('');
    setEditing(true);
    setFeedback(null);
  }, []);

  const handleCancel = useCallback(() => {
    setEditing(false);
    setDraft('');
    setFeedback(null);
  }, []);

  const handleSave = useCallback(async () => {
    if (!draft.trim()) {
      handleCancel();
      return;
    }
    setSaving(true);
    setFeedback(null);
    const result = await onSave(envKey, draft.trim());
    setSaving(false);
    if (result.success) {
      setEditing(false);
      setDraft('');
      setFeedback({ type: 'success', msg: result.restart_required ? 'Saved (restart required)' : 'Saved' });
      setTimeout(() => setFeedback(null), 3000);
    } else {
      setFeedback({ type: 'error', msg: result.message });
    }
  }, [draft, envKey, onSave, handleCancel]);

  const displayValue = currentValue || (sensitive ? '' : 'not set');

  return (
    <div className="rounded-lg bg-woden-bg/60 px-3 py-2 transition-colors hover:bg-woden-bg/80">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2 min-w-0">
          <span className="text-sm text-woden-text/80 truncate">{label}</span>
          {restartRequired && (
            <span className="shrink-0 rounded-full bg-amber-500/15 px-1.5 py-0.5 text-[9px] font-medium text-amber-400">
              Restart
            </span>
          )}
        </div>
        {!editing && (
          <div className="flex items-center gap-2 shrink-0">
            <span className="text-xs text-woden-muted font-mono truncate max-w-[140px]">
              {displayValue || <span className="italic text-woden-muted/60">not set</span>}
            </span>
            <button
              onClick={handleEdit}
              className="rounded px-2 py-0.5 text-[11px] text-woden-accent transition-colors hover:bg-woden-accent/10"
            >
              Edit
            </button>
          </div>
        )}
      </div>

      {editing && (
        <div className="mt-2 flex items-center gap-2 animate-woden-fadein">
          <input
            type={sensitive ? 'password' : 'text'}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') handleSave();
              if (e.key === 'Escape') handleCancel();
            }}
            placeholder={`Enter new ${label.toLowerCase()}`}
            autoFocus
            className="flex-1 rounded border border-woden-accent/30 bg-woden-bg px-2 py-1 text-sm text-woden-text outline-none placeholder:text-woden-muted/40 focus:border-woden-accent"
          />
          <button
            onClick={handleSave}
            disabled={saving || !draft.trim()}
            className="rounded bg-woden-accent/20 px-2.5 py-1 text-xs font-medium text-woden-accent transition-colors hover:bg-woden-accent/30 disabled:opacity-40"
          >
            {saving ? '...' : 'Save'}
          </button>
          <button
            onClick={handleCancel}
            className="rounded px-2 py-1 text-xs text-woden-muted transition-colors hover:text-woden-text"
          >
            Cancel
          </button>
        </div>
      )}

      {feedback && (
        <p className={`mt-1 text-[11px] animate-woden-fadein ${
          feedback.type === 'success' ? 'text-emerald-400' : 'text-red-400'
        }`}>
          {feedback.msg}
        </p>
      )}
    </div>
  );
}

// Small SVG icons
function BrainSvg() {
  return (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
      <path d="M12 5a3 3 0 1 0-5.997.125 4 4 0 0 0-2.526 5.77 4 4 0 0 0 .556 6.588A4 4 0 1 0 12 18Z" />
      <path d="M12 5a3 3 0 1 1 5.997.125 4 4 0 0 1 2.526 5.77 4 4 0 0 1-.556 6.588A4 4 0 1 1 12 18Z" />
    </svg>
  );
}

function TrendingSvg() {
  return (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
      <polyline points="22 7 13.5 15.5 8.5 10.5 2 17" /><polyline points="16 7 22 7 22 13" />
    </svg>
  );
}

function ChartSvg() {
  return (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
      <line x1="12" x2="12" y1="20" y2="10" /><line x1="18" x2="18" y1="20" y2="4" /><line x1="6" x2="6" y1="20" y2="16" />
    </svg>
  );
}

function PhoneSvg() {
  return (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
      <path d="M22 16.92v3a2 2 0 0 1-2.18 2 19.79 19.79 0 0 1-8.63-3.07 19.5 19.5 0 0 1-6-6 19.79 19.79 0 0 1-3.07-8.67A2 2 0 0 1 4.11 2h3a2 2 0 0 1 2 1.72c.127.96.361 1.903.7 2.81a2 2 0 0 1-.45 2.11L8.09 9.91a16 16 0 0 0 6 6l1.27-1.27a2 2 0 0 1 2.11-.45c.907.339 1.85.573 2.81.7A2 2 0 0 1 22 16.92z" />
    </svg>
  );
}

function DatabaseSvg() {
  return (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
      <ellipse cx="12" cy="5" rx="9" ry="3" /><path d="M3 5V19A9 3 0 0 0 21 19V5" /><path d="M3 12A9 3 0 0 0 21 12" />
    </svg>
  );
}

function RavenSvg() {
  return (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
      <path d="M12 2C8 2 4 5 4 9c0 2 1 4 3 5.5L4 22h16l-3-7.5c2-1.5 3-3.5 3-5.5 0-4-4-7-8-7z" />
      <path d="M12 2v7" /><path d="M9 6l3 3 3-3" />
    </svg>
  );
}

export default CredentialsTab;
