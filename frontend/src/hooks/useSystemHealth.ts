'use client';

import { useCallback, useEffect, useState } from 'react';

const API_BASE = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8765';
const POLL_INTERVAL = 60_000;

export type HealthStatus = 'healthy' | 'degraded' | 'unhealthy' | 'unknown';

export interface DiagnosticComponent {
  status: HealthStatus;
  message: string;
  latency_ms?: number;
  details?: Record<string, unknown>;
}

export interface DiagnosticsData {
  timestamp: string;
  uptime_seconds: number;
  backend_api: DiagnosticComponent;
  database: DiagnosticComponent;
  broker: DiagnosticComponent;
  claude_ai: DiagnosticComponent;
  market_data: DiagnosticComponent;
  heartbeat: DiagnosticComponent;
  messaging_gateway: DiagnosticComponent;
  env_completeness: DiagnosticComponent;
}

export interface UseSystemHealthReturn {
  data: DiagnosticsData | null;
  loading: boolean;
  error: string | null;
  refresh: () => Promise<void>;
}

export function useSystemHealth(autoPoll = true): UseSystemHealthReturn {
  const [data, setData] = useState<DiagnosticsData | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetch(`${API_BASE}/api/health/diagnostics`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const json = await res.json();
      setData(json);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to load diagnostics');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!autoPoll) return;
    refresh();
    const id = setInterval(refresh, POLL_INTERVAL);
    return () => clearInterval(id);
  }, [autoPoll, refresh]);

  return { data, loading, error, refresh };
}

export default useSystemHealth;
