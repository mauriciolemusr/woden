'use client';

import { useCallback, useEffect, useState } from 'react';
import { useUIStore } from '@/stores/uiStore';

const API_BASE = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8765';

type BannerStep = 'idle' | 'loading' | 'awaiting_verifier' | 'submitting';

export function BrokerAuthBanner() {
  const brokerStatus = useUIStore((s) => s.brokerStatus);
  const brokerAuthorizeUrl = useUIStore((s) => s.brokerAuthorizeUrl);
  const setBrokerAuth = useUIStore((s) => s.setBrokerAuth);

  const [step, setStep] = useState<BannerStep>('idle');
  const [authorizeUrl, setAuthorizeUrl] = useState<string | null>(null);
  const [verifier, setVerifier] = useState('');
  const [error, setError] = useState<string | null>(null);

  // Check auth status on mount
  useEffect(() => {
    let cancelled = false;
    async function checkStatus() {
      try {
        const res = await fetch(`${API_BASE}/api/auth/status`);
        if (cancelled) return;
        const data = await res.json();
        if (data.authenticated) {
          setBrokerAuth('connected', data.token_info?.expires_at ?? null);
        } else {
          setBrokerAuth('expired');
        }
      } catch {
        if (!cancelled) setBrokerAuth('disconnected');
      }
    }
    checkStatus();
    return () => { cancelled = true; };
  }, [setBrokerAuth]);

  // If a WebSocket event provides an authorize_url, surface it
  useEffect(() => {
    if (brokerAuthorizeUrl) {
      setAuthorizeUrl(brokerAuthorizeUrl);
      setStep('awaiting_verifier');
    }
  }, [brokerAuthorizeUrl]);

  // Reset step when broker becomes connected
  useEffect(() => {
    if (brokerStatus === 'connected') {
      setStep('idle');
      setAuthorizeUrl(null);
      setVerifier('');
      setError(null);
    }
  }, [brokerStatus]);

  const handleStartAuth = useCallback(async () => {
    setStep('loading');
    setError(null);
    try {
      const res = await fetch(`${API_BASE}/api/auth/start`, { method: 'POST' });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail ?? 'Failed to start auth');
      setAuthorizeUrl(data.authorize_url);
      setStep('awaiting_verifier');
    } catch (e: any) {
      setError(e.message ?? 'Failed to start OAuth flow');
      setStep('idle');
    }
  }, []);

  const handleSubmitVerifier = useCallback(async () => {
    if (!verifier.trim()) return;
    setStep('submitting');
    setError(null);
    try {
      const res = await fetch(`${API_BASE}/api/auth/complete`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ verifier: verifier.trim() }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail ?? 'Failed to complete auth');
      // WebSocket event will set brokerStatus to connected,
      // but also update optimistically
      setBrokerAuth('connected', data.token_info?.expires_at ?? null);
    } catch (e: any) {
      setError(e.message ?? 'Verification failed');
      setStep('awaiting_verifier');
    }
  }, [verifier, setBrokerAuth]);

  // Don't render if broker is connected or still checking
  if (brokerStatus === 'connected' || brokerStatus === 'checking') {
    return null;
  }

  return (
    <div className="border-b border-woden-accent/30 bg-woden-accent/10 px-4 py-2.5 animate-woden-fadein">
      <div className="flex items-center gap-3">
        {/* Status indicator */}
        <span className="inline-block h-2 w-2 rounded-full bg-woden-accent animate-woden-pulse" />

        {step === 'idle' && (
          <div className="flex flex-1 items-center justify-between">
            <span className="text-sm text-woden-accent">
              E*Trade not connected
              {brokerStatus === 'expired' ? ' — session expired' : ''}
            </span>
            <button
              onClick={handleStartAuth}
              className="rounded bg-woden-accent/20 px-3 py-1 text-xs font-medium text-woden-accent transition-colors hover:bg-woden-accent/30"
            >
              Connect to E*Trade
            </button>
          </div>
        )}

        {step === 'loading' && (
          <span className="text-sm text-woden-accent">Starting OAuth flow...</span>
        )}

        {step === 'awaiting_verifier' && (
          <div className="flex flex-1 flex-col gap-2 sm:flex-row sm:items-center sm:gap-3">
            <div className="flex flex-1 flex-col gap-1">
              <span className="text-sm text-woden-accent">
                <a
                  href={authorizeUrl ?? '#'}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="underline decoration-woden-accent/50 underline-offset-2 transition-colors hover:text-woden-text"
                >
                  Click here to authorize on E*Trade
                </a>
                {' '}— then paste the verification code:
              </span>
            </div>
            <div className="flex items-center gap-2">
              <input
                type="text"
                value={verifier}
                onChange={(e) => setVerifier(e.target.value)}
                onKeyDown={(e) => e.key === 'Enter' && handleSubmitVerifier()}
                placeholder="Paste code here"
                className="w-40 rounded border border-woden-accent/30 bg-woden-surface px-2 py-1 text-xs text-woden-text placeholder:text-woden-muted focus:border-woden-accent focus:outline-none"
                autoFocus
              />
              <button
                onClick={handleSubmitVerifier}
                disabled={!verifier.trim()}
                className="rounded bg-woden-accent/20 px-3 py-1 text-xs font-medium text-woden-accent transition-colors hover:bg-woden-accent/30 disabled:opacity-40"
              >
                Verify
              </button>
            </div>
          </div>
        )}

        {step === 'submitting' && (
          <span className="text-sm text-woden-accent">Verifying...</span>
        )}
      </div>

      {error && (
        <p className="mt-1.5 text-xs text-woden-loss">{error}</p>
      )}
    </div>
  );
}

export default BrokerAuthBanner;
