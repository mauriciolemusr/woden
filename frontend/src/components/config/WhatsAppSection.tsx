'use client';

import React, { useState, useEffect, useCallback, useRef } from 'react';
import { TerminalPanel } from '@/components/shared/TerminalPanel';
import { TerminalText } from '@/components/shared/TerminalText';
import { TerminalButton } from '@/components/shared/TerminalButton';

/**
 * WhatsApp QR Authentication & Connection Management
 *
 * Displays QR code for WhatsApp authentication with auto-refresh,
 * shows connection status, and provides disconnect/reconnect controls.
 */

// API response types
interface QRCodeResponse {
  hasQR: boolean;
  status: string;
  message?: string;
  qrData?: string;
  qrAscii?: string;
  generatedAt?: number;
  expiresAt?: number;
  expiresIn?: number;
}

interface WhatsAppStatusResponse {
  enabled: boolean;
  status: string;
  connected?: boolean;
  hasActiveQR?: boolean;
  qrExpiresIn?: number;
  message?: string;
}

// Connection status type
type ConnectionStatus = 'connected' | 'connecting' | 'disconnected' | 'disabled' | 'error';

// API base URL
const API_BASE = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';

// Polling intervals
const QR_POLL_INTERVAL = 5000; // 5 seconds when waiting for QR
const STATUS_POLL_INTERVAL = 10000; // 10 seconds for status

export function WhatsAppSection() {
  // State
  const [status, setStatus] = useState<ConnectionStatus>('disconnected');
  const [qrAscii, setQrAscii] = useState<string | null>(null);
  const [qrExpiresIn, setQrExpiresIn] = useState<number | null>(null);
  const [message, setMessage] = useState<string>('Checking connection status...');
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Refs for intervals
  const qrPollRef = useRef<NodeJS.Timeout | null>(null);
  const statusPollRef = useRef<NodeJS.Timeout | null>(null);
  const expiryCountdownRef = useRef<NodeJS.Timeout | null>(null);

  /**
   * Fetch WhatsApp status from backend
   */
  const fetchStatus = useCallback(async () => {
    try {
      const response = await fetch(`${API_BASE}/api/whatsapp/status`);
      if (!response.ok) {
        throw new Error(`Status check failed: ${response.status}`);
      }
      const data: WhatsAppStatusResponse = await response.json();

      if (!data.enabled) {
        setStatus('disabled');
        setMessage('WhatsApp integration not enabled in gateway');
        setQrAscii(null);
        return;
      }

      setStatus(data.status as ConnectionStatus);
      setError(null);

      if (data.connected) {
        setMessage('WhatsApp connected successfully');
        setQrAscii(null);
        setQrExpiresIn(null);
      } else if (data.hasActiveQR) {
        setQrExpiresIn(data.qrExpiresIn ? Math.floor(data.qrExpiresIn / 1000) : null);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to fetch status');
      setStatus('error');
    }
  }, []);

  /**
   * Fetch QR code from backend
   */
  const fetchQR = useCallback(async () => {
    try {
      const response = await fetch(`${API_BASE}/api/whatsapp/qr`);
      if (!response.ok) {
        if (response.status === 503) {
          setStatus('disabled');
          setMessage('WhatsApp integration not enabled');
          return;
        }
        throw new Error(`QR fetch failed: ${response.status}`);
      }

      const data: QRCodeResponse = await response.json();

      if (data.status === 'connected') {
        setStatus('connected');
        setMessage('WhatsApp connected successfully');
        setQrAscii(null);
        setQrExpiresIn(null);
        return;
      }

      if (data.hasQR && data.qrAscii) {
        setQrAscii(data.qrAscii);
        setQrExpiresIn(data.expiresIn ? Math.floor(data.expiresIn / 1000) : null);
        setMessage('Scan QR code with WhatsApp on your phone');
        setStatus('connecting');
      } else {
        setMessage(data.message || 'Waiting for QR code...');
        setStatus(data.status as ConnectionStatus);
      }

      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to fetch QR code');
    }
  }, []);

  /**
   * Disconnect WhatsApp session
   */
  const handleDisconnect = async () => {
    setIsLoading(true);
    setError(null);

    try {
      const response = await fetch(`${API_BASE}/api/whatsapp/disconnect`, {
        method: 'POST',
      });

      if (!response.ok) {
        throw new Error(`Disconnect failed: ${response.status}`);
      }

      setStatus('disconnected');
      setQrAscii(null);
      setQrExpiresIn(null);
      setMessage('WhatsApp disconnected');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to disconnect');
    } finally {
      setIsLoading(false);
    }
  };

  /**
   * Reconnect WhatsApp (initiate new QR flow)
   */
  const handleReconnect = async () => {
    setIsLoading(true);
    setError(null);

    try {
      const response = await fetch(`${API_BASE}/api/whatsapp/reconnect`, {
        method: 'POST',
      });

      if (!response.ok) {
        throw new Error(`Reconnect failed: ${response.status}`);
      }

      setStatus('connecting');
      setMessage('Reconnecting, waiting for QR code...');
      // Immediately poll for QR
      await fetchQR();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to reconnect');
    } finally {
      setIsLoading(false);
    }
  };

  // Set up polling based on connection status
  useEffect(() => {
    // Clear existing intervals
    if (qrPollRef.current) clearInterval(qrPollRef.current);
    if (statusPollRef.current) clearInterval(statusPollRef.current);

    // Initial fetch
    fetchStatus();

    if (status === 'connecting' || status === 'disconnected') {
      // Poll for QR when connecting or disconnected
      fetchQR();
      qrPollRef.current = setInterval(fetchQR, QR_POLL_INTERVAL);
    } else {
      // Poll for status when connected or disabled
      statusPollRef.current = setInterval(fetchStatus, STATUS_POLL_INTERVAL);
    }

    return () => {
      if (qrPollRef.current) clearInterval(qrPollRef.current);
      if (statusPollRef.current) clearInterval(statusPollRef.current);
    };
  }, [status, fetchQR, fetchStatus]);

  // Countdown timer for QR expiry
  useEffect(() => {
    if (expiryCountdownRef.current) clearInterval(expiryCountdownRef.current);

    if (qrExpiresIn !== null && qrExpiresIn > 0) {
      expiryCountdownRef.current = setInterval(() => {
        setQrExpiresIn((prev) => {
          if (prev === null || prev <= 1) {
            // QR expired, fetch new one
            fetchQR();
            return null;
          }
          return prev - 1;
        });
      }, 1000);
    }

    return () => {
      if (expiryCountdownRef.current) clearInterval(expiryCountdownRef.current);
    };
  }, [qrExpiresIn, fetchQR]);

  // Status indicator color
  const getStatusColor = (): 'green' | 'amber' | 'loss' | 'dim' => {
    switch (status) {
      case 'connected':
        return 'green';
      case 'connecting':
        return 'amber';
      case 'error':
        return 'loss';
      default:
        return 'dim';
    }
  };

  // Format expiry countdown
  const formatExpiry = (seconds: number): string => {
    const mins = Math.floor(seconds / 60);
    const secs = seconds % 60;
    return `${mins}:${secs.toString().padStart(2, '0')}`;
  };

  return (
    <TerminalPanel title="WHATSAPP CONNECTION">
      <div className="whatsapp-section">
        {/* Status Display */}
        <div className="status-row">
          <TerminalText dim>STATUS:</TerminalText>
          <TerminalText variant={getStatusColor()} bold>
            {status.toUpperCase()}
          </TerminalText>
        </div>

        {/* Message */}
        <div className="message-row">
          <TerminalText dim>{message}</TerminalText>
        </div>

        {/* Error Display */}
        {error && (
          <div className="error-row">
            <TerminalText variant="loss">[ERROR] {error}</TerminalText>
          </div>
        )}

        {/* QR Code Display */}
        {qrAscii && status === 'connecting' && (
          <div className="qr-section">
            <div className="qr-header">
              <TerminalText variant="amber" bold>
                SCAN WITH WHATSAPP
              </TerminalText>
              {qrExpiresIn !== null && (
                <TerminalText dim>
                  Expires in: {formatExpiry(qrExpiresIn)}
                </TerminalText>
              )}
            </div>

            <div className="qr-instructions">
              <TerminalText dim>
                1. Open WhatsApp on your phone
              </TerminalText>
              <TerminalText dim>
                2. Go to Settings &gt; Linked Devices
              </TerminalText>
              <TerminalText dim>
                3. Tap &quot;Link a Device&quot;
              </TerminalText>
              <TerminalText dim>
                4. Point your phone at this QR code
              </TerminalText>
            </div>

            <div className="qr-container">
              <pre className="qr-code">{qrAscii}</pre>
            </div>
          </div>
        )}

        {/* Connected State */}
        {status === 'connected' && (
          <div className="connected-section">
            <div className="connected-indicator">
              <span className="pulse-dot" />
              <TerminalText variant="green">
                Session Active
              </TerminalText>
            </div>
          </div>
        )}

        {/* Actions */}
        <div className="actions-row">
          {status === 'connected' && (
            <TerminalButton
              variant="danger"
              size="sm"
              onClick={handleDisconnect}
              disabled={isLoading}
            >
              Disconnect
            </TerminalButton>
          )}

          {(status === 'disconnected' || status === 'error') && (
            <TerminalButton
              variant="primary"
              size="sm"
              onClick={handleReconnect}
              disabled={isLoading}
            >
              {isLoading ? 'Connecting...' : 'Connect'}
            </TerminalButton>
          )}

          {status === 'connecting' && (
            <TerminalButton
              variant="ghost"
              size="sm"
              onClick={handleDisconnect}
              disabled={isLoading}
            >
              Cancel
            </TerminalButton>
          )}
        </div>
      </div>

      <style jsx>{`
        .whatsapp-section {
          display: flex;
          flex-direction: column;
          gap: 0.75rem;
        }

        .status-row {
          display: flex;
          align-items: center;
          gap: 0.5rem;
        }

        .message-row {
          padding-left: 0.25rem;
        }

        .error-row {
          padding: 0.5rem;
          background-color: rgba(255, 51, 51, 0.1);
          border-left: 2px solid var(--color-loss, #ff3333);
        }

        .qr-section {
          display: flex;
          flex-direction: column;
          gap: 0.75rem;
          margin-top: 0.5rem;
          padding-top: 0.75rem;
          border-top: 1px solid var(--border-color, #333333);
        }

        .qr-header {
          display: flex;
          justify-content: space-between;
          align-items: center;
        }

        .qr-instructions {
          display: flex;
          flex-direction: column;
          gap: 0.25rem;
          padding-left: 0.5rem;
        }

        .qr-container {
          display: flex;
          justify-content: center;
          background-color: var(--bg-primary, #0a0a0a);
          padding: 1rem;
          border: 1px solid var(--border-color, #333333);
          overflow-x: auto;
        }

        .qr-code {
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 0.5rem;
          line-height: 0.55rem;
          color: var(--terminal-green, #00ff41);
          margin: 0;
          white-space: pre;
          letter-spacing: 0;
        }

        .connected-section {
          padding: 1rem;
          text-align: center;
          border: 1px solid var(--terminal-green, #00ff41);
          background-color: rgba(0, 255, 65, 0.05);
        }

        .connected-indicator {
          display: flex;
          align-items: center;
          justify-content: center;
          gap: 0.5rem;
        }

        .pulse-dot {
          width: 8px;
          height: 8px;
          border-radius: 50%;
          background-color: var(--terminal-green, #00ff41);
          animation: pulse 2s ease-in-out infinite;
        }

        @keyframes pulse {
          0%, 100% {
            opacity: 1;
            box-shadow: 0 0 0 0 rgba(0, 255, 65, 0.4);
          }
          50% {
            opacity: 0.7;
            box-shadow: 0 0 0 8px rgba(0, 255, 65, 0);
          }
        }

        .actions-row {
          display: flex;
          gap: 0.5rem;
          margin-top: 0.5rem;
          padding-top: 0.75rem;
          border-top: 1px solid var(--border-color, #333333);
        }
      `}</style>
    </TerminalPanel>
  );
}

export default WhatsAppSection;
