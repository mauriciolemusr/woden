'use client';

import { useEffect } from 'react';
import { useSystemHealth, type DiagnosticComponent, type HealthStatus } from '@/hooks/useSystemHealth';
import { WhatsAppPairing } from './WhatsAppPairing';

const STATUS_COLORS: Record<HealthStatus, string> = {
  healthy: 'bg-emerald-400',
  degraded: 'bg-amber-400',
  unhealthy: 'bg-red-400',
  unknown: 'bg-zinc-500',
};

const STATUS_RING: Record<HealthStatus, string> = {
  healthy: 'ring-emerald-400/20',
  degraded: 'ring-amber-400/20',
  unhealthy: 'ring-red-400/20',
  unknown: 'ring-zinc-500/20',
};

function StatusDot({ status }: { status: HealthStatus }) {
  return (
    <span className="relative flex h-2.5 w-2.5">
      {status === 'healthy' && (
        <span className={`absolute inline-flex h-full w-full animate-ping rounded-full ${STATUS_COLORS[status]} opacity-30`} />
      )}
      <span className={`relative inline-flex h-2.5 w-2.5 rounded-full ${STATUS_COLORS[status]} ring-2 ${STATUS_RING[status]}`} />
    </span>
  );
}

function DiagnosticCard({
  label,
  icon,
  component,
}: {
  label: string;
  icon: React.ReactNode;
  component: DiagnosticComponent;
}) {
  return (
    <div className="flex items-center gap-3 rounded-lg bg-woden-bg/60 px-3 py-2.5 transition-colors hover:bg-woden-bg/80">
      <span className="text-woden-accent/70">{icon}</span>
      <div className="flex-1 min-w-0">
        <div className="flex items-center gap-2">
          <span className="text-sm font-medium text-woden-text">{label}</span>
          {component.latency_ms != null && (
            <span className="text-[10px] text-woden-muted tabular-nums">{component.latency_ms}ms</span>
          )}
        </div>
        <p className="text-xs text-woden-muted truncate">{component.message}</p>
      </div>
      <StatusDot status={component.status} />
    </div>
  );
}

// Icons
function ServerIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
      <rect width="20" height="8" x="2" y="2" rx="2" ry="2" /><rect width="20" height="8" x="2" y="14" rx="2" ry="2" /><line x1="6" x2="6.01" y1="6" y2="6" /><line x1="6" x2="6.01" y1="18" y2="18" />
    </svg>
  );
}

function DatabaseIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
      <ellipse cx="12" cy="5" rx="9" ry="3" /><path d="M3 5V19A9 3 0 0 0 21 19V5" /><path d="M3 12A9 3 0 0 0 21 12" />
    </svg>
  );
}

function TrendingIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
      <polyline points="22 7 13.5 15.5 8.5 10.5 2 17" /><polyline points="16 7 22 7 22 13" />
    </svg>
  );
}

function BrainIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
      <path d="M12 5a3 3 0 1 0-5.997.125 4 4 0 0 0-2.526 5.77 4 4 0 0 0 .556 6.588A4 4 0 1 0 12 18Z" />
      <path d="M12 5a3 3 0 1 1 5.997.125 4 4 0 0 1 2.526 5.77 4 4 0 0 1-.556 6.588A4 4 0 1 1 12 18Z" />
    </svg>
  );
}

function ChartIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
      <line x1="12" x2="12" y1="20" y2="10" /><line x1="18" x2="18" y1="20" y2="4" /><line x1="6" x2="6" y1="20" y2="16" />
    </svg>
  );
}

function HeartbeatIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
      <path d="M22 12h-2.48a2 2 0 0 0-1.93 1.46l-2.35 8.36a.25.25 0 0 1-.48 0L9.24 2.18a.25.25 0 0 0-.48 0l-2.35 8.36A2 2 0 0 1 4.49 12H2" />
    </svg>
  );
}

function PhoneIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
      <path d="M22 16.92v3a2 2 0 0 1-2.18 2 19.79 19.79 0 0 1-8.63-3.07 19.5 19.5 0 0 1-6-6 19.79 19.79 0 0 1-3.07-8.67A2 2 0 0 1 4.11 2h3a2 2 0 0 1 2 1.72c.127.96.361 1.903.7 2.81a2 2 0 0 1-.45 2.11L8.09 9.91a16 16 0 0 0 6 6l1.27-1.27a2 2 0 0 1 2.11-.45c.907.339 1.85.573 2.81.7A2 2 0 0 1 22 16.92z" />
    </svg>
  );
}

function ChecklistIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
      <path d="M11 18H3" /><path d="M11 12H3" /><path d="M11 6H3" /><path d="m15 18 2 2 4-4" /><path d="m15 12 2 2 4-4" /><path d="m15 6 2 2 4-4" />
    </svg>
  );
}

function RefreshIcon() {
  return (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <path d="M21 12a9 9 0 1 1-9-9c2.52 0 4.93 1 6.74 2.74L21 8" /><path d="M21 3v5h-5" />
    </svg>
  );
}

interface DiagnosticsTabProps {
  active: boolean;
}

export function DiagnosticsTab({ active }: DiagnosticsTabProps) {
  const { data, loading, error, refresh } = useSystemHealth();

  useEffect(() => {
    if (active && !data) refresh();
  }, [active, data, refresh]);

  if (!active) return null;

  const fallback: DiagnosticComponent = { status: 'unknown', message: 'Not checked yet' };

  return (
    <div className="space-y-2 p-3 animate-woden-fadein">
      {/* Header row with refresh button */}
      <div className="flex items-center justify-between mb-1">
        <span className="text-xs text-woden-muted uppercase tracking-wider">System Status</span>
        <button
          onClick={refresh}
          disabled={loading}
          className="flex items-center gap-1.5 rounded-md bg-woden-bg/60 px-2.5 py-1 text-xs text-woden-muted transition-colors hover:bg-woden-border/40 hover:text-woden-text disabled:opacity-50"
        >
          <span className={loading ? 'animate-spin' : ''}>
            <RefreshIcon />
          </span>
          {loading ? 'Checking...' : 'Run Diagnostics'}
        </button>
      </div>

      {error && (
        <div className="rounded-lg border border-woden-loss/30 bg-woden-loss/10 px-3 py-2 text-xs text-woden-loss">
          {error}
        </div>
      )}

      {/* Uptime */}
      {data ? (
        <div className="text-[11px] text-woden-muted px-1">
          Uptime: {formatUptime(data.uptime_seconds)}
        </div>
      ) : null}

      {/* Status cards */}
      <div className="space-y-1.5">
        <DiagnosticCard label="Backend API" icon={<ServerIcon />} component={data?.backend_api ?? fallback} />
        <DiagnosticCard label="Database" icon={<DatabaseIcon />} component={data?.database ?? fallback} />
        <DiagnosticCard label="E*Trade Broker" icon={<TrendingIcon />} component={data?.broker ?? fallback} />
        <DiagnosticCard label="Claude AI" icon={<BrainIcon />} component={data?.claude_ai ?? fallback} />
        <DiagnosticCard label="Market Data (FMP)" icon={<ChartIcon />} component={data?.market_data ?? fallback} />
        <DiagnosticCard label="Heartbeat Engine" icon={<HeartbeatIcon />} component={data?.heartbeat ?? fallback} />
        <DiagnosticCard label="WhatsApp Gateway" icon={<PhoneIcon />} component={data?.whatsapp_gateway ?? fallback} />
        <DiagnosticCard label="Env Completeness" icon={<ChecklistIcon />} component={data?.env_completeness ?? fallback} />
      </div>

      {/* WhatsApp Pairing */}
      <WhatsAppPairing active={active} />

      {/* Missing env vars detail */}
      {data?.env_completeness?.details?.missing_required ? (
        <div className="rounded-lg bg-red-500/5 border border-red-500/20 px-3 py-2 mt-2">
          <p className="text-xs font-medium text-red-400 mb-1">Missing required:</p>
          <div className="flex flex-wrap gap-1">
            {(data.env_completeness.details.missing_required as string[]).map((k: string) => (
              <span key={k} className="rounded bg-red-500/10 px-1.5 py-0.5 text-[10px] text-red-300 font-mono">{k}</span>
            ))}
          </div>
        </div>
      ) : null}
    </div>
  );
}

function formatUptime(seconds: number): string {
  const d = Math.floor(seconds / 86400);
  const h = Math.floor((seconds % 86400) / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  if (d > 0) return `${d}d ${h}h ${m}m`;
  if (h > 0) return `${h}h ${m}m`;
  return `${m}m`;
}

export default DiagnosticsTab;
