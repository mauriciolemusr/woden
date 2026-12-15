'use client';

import { useSystemHealth, type HealthStatus } from '@/hooks/useSystemHealth';

const STATUS_DOT: Record<HealthStatus, string> = {
  healthy: 'bg-woden-profit',
  degraded: 'bg-yellow-400',
  unhealthy: 'bg-woden-loss',
  unknown: 'bg-woden-muted/50',
};

const COMPONENT_LABELS: Record<string, string> = {
  backend_api: 'Backend API',
  database: 'Database',
  broker: 'Broker',
  claude_ai: 'Claude AI',
  market_data: 'Market Data',
  heartbeat: 'Heartbeat',
  messaging_gateway: 'Telegram',
  env_completeness: 'Env Config',
};

const COMPONENT_KEYS = [
  'backend_api',
  'database',
  'broker',
  'claude_ai',
  'market_data',
  'heartbeat',
  'messaging_gateway',
  'env_completeness',
] as const;

function formatUptime(seconds: number): string {
  if (seconds < 60) return `${Math.floor(seconds)}s`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m`;
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  return `${h}h ${m}m`;
}

export default function SystemHealthPanel() {
  const { data, loading, error } = useSystemHealth();

  if (error) {
    return <p className="text-xs text-woden-loss">{error}</p>;
  }

  if (loading && !data) {
    return <p className="text-xs text-woden-muted animate-woden-pulse">Loading diagnostics...</p>;
  }

  if (!data) {
    return <p className="text-xs text-woden-muted py-4 text-center">No health data</p>;
  }

  return (
    <div className="space-y-3">
      {/* 2x4 component grid */}
      <div className="grid grid-cols-2 gap-2">
        {COMPONENT_KEYS.map((key) => {
          const component = data[key as keyof typeof data];
          if (!component || typeof component !== 'object' || !('status' in component)) return null;
          const c = component as { status: HealthStatus; message: string };
          return (
            <div
              key={key}
              className="flex items-start gap-2 rounded-md bg-woden-border/15 px-2.5 py-2"
            >
              <span
                className={`mt-1 h-2 w-2 shrink-0 rounded-full ${STATUS_DOT[c.status] ?? STATUS_DOT.unknown} ${
                  c.status === 'healthy' ? 'animate-woden-pulse' : ''
                }`}
              />
              <div className="min-w-0">
                <p className="text-[11px] font-medium text-woden-text leading-tight">
                  {COMPONENT_LABELS[key] ?? key}
                </p>
                <p className="text-[10px] text-woden-muted truncate leading-tight mt-0.5">
                  {c.message}
                </p>
              </div>
            </div>
          );
        })}
      </div>

      {/* Uptime */}
      <div className="border-t border-woden-border/30 pt-2 text-center">
        <span className="text-[10px] text-woden-muted">
          Uptime: {formatUptime(data.uptime_seconds)}
        </span>
      </div>
    </div>
  );
}
