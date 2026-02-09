'use client';

import { useCallback, useEffect, useRef, useState } from 'react';

const API_BASE = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8765';

export type WhatsAppStatus = 'connected' | 'connecting' | 'disconnected' | 'disabled' | 'unknown';

interface WhatsAppStatusResponse {
  enabled: boolean;
  status: string;
  connected?: boolean;
  hasActiveQR?: boolean;
  qrExpiresIn?: number;
  message?: string;
}

interface QRResponse {
  hasQR: boolean;
  status: string;
  qrData?: string | null;
  qrAscii?: string | null;
  expiresIn?: number | null;
  message?: string | null;
}

export interface UseWhatsAppPairingReturn {
  status: WhatsAppStatus;
  qrData: string | null;
  qrAscii: string | null;
  expiresIn: number | null;
  isPolling: boolean;
  error: string | null;
  reconnect: () => Promise<void>;
  disconnect: () => Promise<void>;
}

export function useWhatsAppPairing(active: boolean): UseWhatsAppPairingReturn {
  const [status, setStatus] = useState<WhatsAppStatus>('unknown');
  const [qrData, setQrData] = useState<string | null>(null);
  const [qrAscii, setQrAscii] = useState<string | null>(null);
  const [expiresIn, setExpiresIn] = useState<number | null>(null);
  const [isPolling, setIsPolling] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const statusTimerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const qrTimerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const fastPollTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const fetchStatus = useCallback(async () => {
    try {
      const res = await fetch(`${API_BASE}/api/whatsapp/status`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data: WhatsAppStatusResponse = await res.json();

      if (!data.enabled) {
        setStatus('disabled');
      } else if (data.connected) {
        setStatus('connected');
        setQrData(null);
        setQrAscii(null);
        setExpiresIn(null);
      } else if (data.status === 'connecting' || data.hasActiveQR) {
        setStatus('connecting');
      } else {
        setStatus('disconnected');
        setQrData(null);
        setQrAscii(null);
        setExpiresIn(null);
      }
      setError(null);
    } catch (e) {
      if (e instanceof TypeError && e.message.includes('fetch')) {
        setStatus('unknown');
        setError('Backend unreachable');
      } else {
        setError(e instanceof Error ? e.message : 'Failed to fetch status');
      }
    }
  }, []);

  const fetchQR = useCallback(async () => {
    try {
      const res = await fetch(`${API_BASE}/api/whatsapp/qr`);
      if (!res.ok) {
        if (res.status === 503) {
          setError(null);
          return;
        }
        throw new Error(`HTTP ${res.status}`);
      }
      const data: QRResponse = await res.json();
      if (data.hasQR && data.qrData) {
        setQrData(data.qrData);
        setQrAscii(data.qrAscii ?? null);
        setExpiresIn(data.expiresIn ?? null);
      } else {
        setQrData(null);
        setQrAscii(null);
      }
      setError(null);
    } catch {
      // QR fetch failures are non-critical during connecting state
    }
  }, []);

  // Status polling — every 10s when active
  useEffect(() => {
    if (!active) {
      if (statusTimerRef.current) clearInterval(statusTimerRef.current);
      setIsPolling(false);
      return;
    }

    setIsPolling(true);
    fetchStatus();
    statusTimerRef.current = setInterval(fetchStatus, 10000);

    return () => {
      if (statusTimerRef.current) clearInterval(statusTimerRef.current);
      setIsPolling(false);
    };
  }, [active, fetchStatus]);

  // QR polling — every 3s, only when connecting (not disconnected)
  useEffect(() => {
    if (!active || status !== 'connecting') {
      if (qrTimerRef.current) clearInterval(qrTimerRef.current);
      return;
    }

    fetchQR();
    qrTimerRef.current = setInterval(fetchQR, 3000);

    return () => {
      if (qrTimerRef.current) clearInterval(qrTimerRef.current);
    };
  }, [active, status, fetchQR]);

  // Start fast status polling (1s intervals for 15s) after reconnect
  const startFastPoll = useCallback(() => {
    // Clear any existing fast poll
    if (fastPollTimerRef.current) clearTimeout(fastPollTimerRef.current);

    let elapsed = 0;
    const fastInterval = setInterval(() => {
      elapsed += 1000;
      fetchStatus();
      if (elapsed >= 15000) {
        clearInterval(fastInterval);
      }
    }, 1000);

    // Cleanup timeout
    fastPollTimerRef.current = setTimeout(() => {
      clearInterval(fastInterval);
      fastPollTimerRef.current = null;
    }, 16000);
  }, [fetchStatus]);

  // Cleanup fast poll on unmount
  useEffect(() => {
    return () => {
      if (fastPollTimerRef.current) clearTimeout(fastPollTimerRef.current);
    };
  }, []);

  const reconnect = useCallback(async () => {
    try {
      setError(null);
      const res = await fetch(`${API_BASE}/api/whatsapp/reconnect`, { method: 'POST' });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      setStatus('connecting');
      // Fast-poll status to catch the connecting → QR transition quickly
      startFastPoll();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Reconnect failed');
    }
  }, [startFastPoll]);

  const disconnect = useCallback(async () => {
    try {
      setError(null);
      const res = await fetch(`${API_BASE}/api/whatsapp/disconnect`, { method: 'POST' });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      setStatus('disconnected');
      setQrData(null);
      setQrAscii(null);
      setTimeout(fetchStatus, 1000);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Disconnect failed');
    }
  }, [fetchStatus]);

  return { status, qrData, qrAscii, expiresIn, isPolling, error, reconnect, disconnect };
}
