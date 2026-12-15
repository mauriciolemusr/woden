'use client';

import { useCallback, useEffect, useState } from 'react';

const API_BASE = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8765';

export interface EnvVar {
  key: string;
  value: string;
  sensitive: boolean;
  restart_required: boolean;
}

export interface NotificationPrefs {
  telegram_enabled: boolean;
  quiet_hours_enabled: boolean;
  quiet_hours_start: string | null;
  quiet_hours_end: string | null;
  notify_proposals: boolean;
  notify_fills: boolean;
  notify_stop_triggers: boolean;
  notify_daily_summary: boolean;
}

export interface SettingsData {
  config: {
    environment: string;
    trading_mode: string;
    is_sandbox: boolean;
    trading: Record<string, unknown>;
    broker_status: string;
    server: Record<string, unknown>;
    logging: Record<string, unknown>;
  } | null;
  envVars: Record<string, EnvVar[]>;
  notifications: NotificationPrefs | null;
}

export interface CredentialUpdateResult {
  success: boolean;
  restart_required: boolean;
  message: string;
}

export interface UseSettingsReturn {
  data: SettingsData;
  loading: boolean;
  error: string | null;
  refetch: () => void;
  updateSetting: (key: string, value: unknown) => Promise<boolean>;
  updateNotification: (key: string, value: unknown) => Promise<boolean>;
  updateCredential: (key: string, value: string) => Promise<CredentialUpdateResult>;
}

export function useSettings(enabled: boolean): UseSettingsReturn {
  const [data, setData] = useState<SettingsData>({
    config: null,
    envVars: {},
    notifications: null,
  });
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const fetchAll = useCallback(async () => {
    if (!enabled) return;
    setLoading(true);
    setError(null);

    try {
      const [configRes, envRes, notifRes] = await Promise.all([
        fetch(`${API_BASE}/api/config`),
        fetch(`${API_BASE}/api/config/environment-vars`),
        fetch(`${API_BASE}/api/config/notifications`),
      ]);

      const config = configRes.ok ? await configRes.json() : null;
      const envVars = envRes.ok ? await envRes.json() : {};
      const notifications = notifRes.ok ? await notifRes.json() : null;

      setData({ config, envVars, notifications });
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to load settings');
    } finally {
      setLoading(false);
    }
  }, [enabled]);

  useEffect(() => {
    fetchAll();
  }, [fetchAll]);

  const updateSetting = useCallback(async (key: string, value: unknown): Promise<boolean> => {
    try {
      const res = await fetch(`${API_BASE}/api/config/value`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ key, value }),
      });
      if (!res.ok) return false;
      // Re-fetch to get updated state
      await fetchAll();
      return true;
    } catch {
      return false;
    }
  }, [fetchAll]);

  const updateNotification = useCallback(async (key: string, value: unknown): Promise<boolean> => {
    try {
      const res = await fetch(`${API_BASE}/api/config/notifications`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ [key]: value }),
      });
      if (!res.ok) return false;
      await fetchAll();
      return true;
    } catch {
      return false;
    }
  }, [fetchAll]);

  const updateCredential = useCallback(async (key: string, value: string): Promise<CredentialUpdateResult> => {
    try {
      const res = await fetch(`${API_BASE}/api/config/credential`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ key, value }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({ detail: 'Request failed' }));
        return { success: false, restart_required: false, message: err.detail || 'Failed to save' };
      }
      const result = await res.json();
      await fetchAll();
      return { success: result.success, restart_required: result.restart_required, message: result.message };
    } catch {
      return { success: false, restart_required: false, message: 'Network error' };
    }
  }, [fetchAll]);

  return { data, loading, error, refetch: fetchAll, updateSetting, updateNotification, updateCredential };
}

export default useSettings;
