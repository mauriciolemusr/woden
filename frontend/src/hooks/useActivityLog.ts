'use client';

import { useCallback, useEffect, useState } from 'react';

const API_BASE = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8765';
const POLL_INTERVAL = 15_000;

export interface LogEntry {
  id: string;
  timestamp: string;
  level: string;
  category: string;
  message: string;
  source: string | null;
}

export interface UseActivityLogReturn {
  logs: LogEntry[];
  loading: boolean;
  error: string | null;
  refresh: () => Promise<void>;
}

export function useActivityLog(): UseActivityLogReturn {
  const [logs, setLogs] = useState<LogEntry[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetch(`${API_BASE}/api/logs/recent?minutes=60&limit=25`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      setLogs(data.logs ?? []);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to load activity');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    refresh();
    const id = setInterval(refresh, POLL_INTERVAL);
    return () => clearInterval(id);
  }, [refresh]);

  return { logs, loading, error, refresh };
}

export default useActivityLog;
