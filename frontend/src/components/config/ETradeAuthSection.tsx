'use client';

import React, { useState, useEffect, useCallback } from 'react';
import { TerminalPanel } from '@/components/shared/TerminalPanel';
import { TerminalText } from '@/components/shared/TerminalText';
import { TerminalButton } from '@/components/shared/TerminalButton';
import { TerminalInput } from '@/components/shared/TerminalInput';
import { TerminalBadge } from '@/components/shared/TerminalBadge';
import { TerminalSpinner } from '@/components/shared/TerminalSpinner';

interface AuthStatus {
  authenticated: boolean;
  token_info: {
    expires_at?: string;
    is_expired?: boolean;
  } | null;
  message: string;
}

interface OAuthStartResponse {
  authorize_url: string;
  oauth_token: string;
  message: string;
}

type AuthFlowState = 'idle' | 'started' | 'verifying';

/**
 * ETradeAuthSection - OAuth authentication UI for E*Trade
 * Handles the full OAuth 1.0a flow: start -> authorize -> complete
 */
export function ETradeAuthSection() {
  // Auth status state
  const [authStatus, setAuthStatus] = useState<AuthStatus | null>(null);
  const [isLoadingStatus, setIsLoadingStatus] = useState(true);
  const [statusError, setStatusError] = useState<string | null>(null);

  // OAuth flow state
  const [flowState, setFlowState] = useState<AuthFlowState>('idle');
  const [authorizeUrl, setAuthorizeUrl] = useState<string | null>(null);
  const [verifierCode, setVerifierCode] = useState('');

  // Loading states for actions
  const [isStarting, setIsStarting] = useState(false);
  const [isCompleting, setIsCompleting] = useState(false);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [isRevoking, setIsRevoking] = useState(false);

  // Error state
  const [actionError, setActionError] = useState<string | null>(null);

  // Fetch auth status
  const fetchAuthStatus = useCallback(async () => {
    setIsLoadingStatus(true);
    setStatusError(null);
    try {
      const response = await fetch('/api/auth/status');
      if (!response.ok) {
        throw new Error(`Failed to fetch auth status: ${response.statusText}`);
      }
      const data: AuthStatus = await response.json();
      setAuthStatus(data);
    } catch (error) {
      setStatusError(error instanceof Error ? error.message : 'Unknown error');
      setAuthStatus(null);
    } finally {
      setIsLoadingStatus(false);
    }
  }, []);

  // Fetch status on mount
  useEffect(() => {
    fetchAuthStatus();
  }, [fetchAuthStatus]);

  // Start OAuth flow
  const handleStartOAuth = async () => {
    setIsStarting(true);
    setActionError(null);
    try {
      const response = await fetch('/api/auth/start', {
        method: 'POST',
      });
      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        throw new Error(errorData.detail || `Failed to start OAuth: ${response.statusText}`);
      }
      const data: OAuthStartResponse = await response.json();
      setAuthorizeUrl(data.authorize_url);
      setFlowState('started');
    } catch (error) {
      setActionError(error instanceof Error ? error.message : 'Failed to start OAuth');
    } finally {
      setIsStarting(false);
    }
  };

  // Complete OAuth flow
  const handleCompleteOAuth = async () => {
    if (!verifierCode.trim()) {
      setActionError('Please enter the verification code');
      return;
    }

    setIsCompleting(true);
    setActionError(null);
    try {
      const response = await fetch('/api/auth/complete', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({ verifier: verifierCode.trim() }),
      });
      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        throw new Error(errorData.detail || `Failed to complete OAuth: ${response.statusText}`);
      }
      // Reset flow state and refresh status
      setFlowState('idle');
      setAuthorizeUrl(null);
      setVerifierCode('');
      await fetchAuthStatus();
    } catch (error) {
      setActionError(error instanceof Error ? error.message : 'Failed to complete OAuth');
    } finally {
      setIsCompleting(false);
    }
  };

  // Refresh token
  const handleRefreshToken = async () => {
    setIsRefreshing(true);
    setActionError(null);
    try {
      const response = await fetch('/api/auth/refresh', {
        method: 'POST',
      });
      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        throw new Error(errorData.detail || `Failed to refresh token: ${response.statusText}`);
      }
      await fetchAuthStatus();
    } catch (error) {
      setActionError(error instanceof Error ? error.message : 'Failed to refresh token');
    } finally {
      setIsRefreshing(false);
    }
  };

  // Revoke/disconnect
  const handleRevoke = async () => {
    setIsRevoking(true);
    setActionError(null);
    try {
      const response = await fetch('/api/auth/revoke', {
        method: 'POST',
      });
      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        throw new Error(errorData.detail || `Failed to revoke token: ${response.statusText}`);
      }
      // Reset flow state
      setFlowState('idle');
      setAuthorizeUrl(null);
      setVerifierCode('');
      await fetchAuthStatus();
    } catch (error) {
      setActionError(error instanceof Error ? error.message : 'Failed to disconnect');
    } finally {
      setIsRevoking(false);
    }
  };

  // Cancel OAuth flow
  const handleCancelFlow = () => {
    setFlowState('idle');
    setAuthorizeUrl(null);
    setVerifierCode('');
    setActionError(null);
  };

  // Format expiry time for display
  const formatExpiry = (expiresAt?: string) => {
    if (!expiresAt) return 'Unknown';
    try {
      const expiryDate = new Date(expiresAt);
      const now = new Date();
      const diffMs = expiryDate.getTime() - now.getTime();

      if (diffMs <= 0) return 'Expired';

      const diffMins = Math.floor(diffMs / (1000 * 60));
      const diffHours = Math.floor(diffMins / 60);
      const remainingMins = diffMins % 60;

      if (diffHours > 0) {
        return `${diffHours}h ${remainingMins}m remaining`;
      }
      return `${diffMins}m remaining`;
    } catch {
      return expiresAt;
    }
  };

  const isConnected = authStatus?.authenticated === true;
  const isAnyActionLoading = isStarting || isCompleting || isRefreshing || isRevoking;

  return (
    <TerminalPanel title="E*TRADE AUTHENTICATION">
      <div className="etrade-auth-section">
        {/* Status Section */}
        <div className="auth-status-row">
          <TerminalText variant="amber" bold>STATUS:</TerminalText>
          {isLoadingStatus ? (
            <TerminalSpinner size="sm" label="Checking..." />
          ) : statusError ? (
            <TerminalText variant="loss">{statusError}</TerminalText>
          ) : (
            <TerminalBadge
              status={isConnected ? 'connected' : 'disconnected'}
              label={isConnected ? 'AUTHENTICATED' : 'NOT AUTHENTICATED'}
            />
          )}
        </div>

        {/* Token Info (when connected) */}
        {isConnected && authStatus?.token_info?.expires_at && (
          <div className="token-info">
            <div className="token-info-row">
              <TerminalText dim>Token Expiry:</TerminalText>
              <TerminalText variant="green">
                {formatExpiry(authStatus.token_info.expires_at)}
              </TerminalText>
            </div>
          </div>
        )}

        {/* Error Display */}
        {actionError && (
          <div className="error-message">
            <TerminalText variant="loss">[ERROR] {actionError}</TerminalText>
          </div>
        )}

        {/* OAuth Flow: Started State - Show URL and Verifier Input */}
        {flowState === 'started' && authorizeUrl && (
          <div className="oauth-flow">
            <div className="oauth-step">
              <TerminalText variant="amber" bold>STEP 1:</TerminalText>
              <TerminalText> Click the link below to authorize with E*Trade:</TerminalText>
            </div>

            <div className="authorize-url">
              <a
                href={authorizeUrl}
                target="_blank"
                rel="noopener noreferrer"
                className="auth-link"
              >
                [OPEN E*TRADE AUTHORIZATION]
              </a>
            </div>

            <div className="oauth-step">
              <TerminalText variant="amber" bold>STEP 2:</TerminalText>
              <TerminalText> Enter the verification code from E*Trade:</TerminalText>
            </div>

            <div className="verifier-input">
              <TerminalInput
                type="text"
                value={verifierCode}
                onChange={(e) => setVerifierCode(e.target.value)}
                placeholder="Enter verification code..."
                disabled={isCompleting}
              />
            </div>

            <div className="flow-actions">
              <TerminalButton
                variant="primary"
                onClick={handleCompleteOAuth}
                disabled={isCompleting || !verifierCode.trim()}
                loading={isCompleting}
              >
                {isCompleting ? 'Authenticating...' : 'Complete Authentication'}
              </TerminalButton>
              <TerminalButton
                variant="ghost"
                onClick={handleCancelFlow}
                disabled={isCompleting}
              >
                Cancel
              </TerminalButton>
            </div>
          </div>
        )}

        {/* Actions Section */}
        {flowState === 'idle' && (
          <div className="auth-actions">
            {!isConnected ? (
              <TerminalButton
                variant="primary"
                onClick={handleStartOAuth}
                disabled={isAnyActionLoading || isLoadingStatus}
                loading={isStarting}
              >
                {isStarting ? 'Starting...' : 'Connect E*Trade'}
              </TerminalButton>
            ) : (
              <>
                <TerminalButton
                  variant="secondary"
                  onClick={handleRefreshToken}
                  disabled={isAnyActionLoading}
                  loading={isRefreshing}
                >
                  {isRefreshing ? 'Refreshing...' : 'Refresh Token'}
                </TerminalButton>
                <TerminalButton
                  variant="danger"
                  onClick={handleRevoke}
                  disabled={isAnyActionLoading}
                  loading={isRevoking}
                >
                  {isRevoking ? 'Disconnecting...' : 'Disconnect'}
                </TerminalButton>
              </>
            )}
          </div>
        )}

        <style jsx>{`
          .etrade-auth-section {
            display: flex;
            flex-direction: column;
            gap: 1rem;
          }

          .auth-status-row {
            display: flex;
            align-items: center;
            gap: 0.75rem;
          }

          .token-info {
            padding: 0.75rem;
            background-color: rgba(0, 255, 65, 0.05);
            border: 1px solid var(--border-color, #333333);
          }

          .token-info-row {
            display: flex;
            align-items: center;
            gap: 0.5rem;
          }

          .error-message {
            padding: 0.5rem 0.75rem;
            background-color: rgba(255, 51, 51, 0.1);
            border: 1px solid var(--color-loss, #ff3333);
          }

          .oauth-flow {
            display: flex;
            flex-direction: column;
            gap: 1rem;
            padding: 1rem;
            background-color: rgba(255, 176, 0, 0.05);
            border: 1px solid var(--terminal-amber, #ffb000);
          }

          .oauth-step {
            display: flex;
            align-items: center;
            gap: 0.5rem;
          }

          .authorize-url {
            padding: 0.75rem;
            background-color: var(--bg-primary, #0a0a0a);
            border: 1px dashed var(--terminal-green, #00ff41);
            text-align: center;
          }

          .auth-link {
            font-family: var(--font-mono, 'Fira Code', monospace);
            font-size: 0.875rem;
            font-weight: 600;
            color: var(--terminal-green, #00ff41);
            text-decoration: none;
            cursor: pointer;
            transition: all 0.15s ease;
          }

          .auth-link:hover {
            color: var(--terminal-amber, #ffb000);
            text-shadow: 0 0 5px rgba(0, 255, 65, 0.3);
          }

          .verifier-input {
            max-width: 400px;
          }

          .flow-actions {
            display: flex;
            gap: 0.75rem;
            margin-top: 0.5rem;
          }

          .auth-actions {
            display: flex;
            gap: 0.75rem;
            margin-top: 0.5rem;
          }
        `}</style>
      </div>
    </TerminalPanel>
  );
}

export default ETradeAuthSection;
