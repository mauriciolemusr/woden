'use client';

import React, { useState, useEffect, useCallback } from 'react';

interface CountdownTimerProps {
  expiresAt: string | Date;
  onExpire?: () => void;
  warningThreshold?: number; // Seconds before expiry to show warning
  criticalThreshold?: number; // Seconds before expiry to show critical
  showProgress?: boolean;
  className?: string;
}

/**
 * CountdownTimer - Displays time remaining until expiration
 * Changes color as expiration approaches (green → amber → red)
 */
export function CountdownTimer({
  expiresAt,
  onExpire,
  warningThreshold = 120, // 2 minutes
  criticalThreshold = 30, // 30 seconds
  showProgress = false,
  className = '',
}: CountdownTimerProps) {
  const [remainingSeconds, setRemainingSeconds] = useState<number>(0);
  const [totalSeconds, setTotalSeconds] = useState<number>(0);
  const [isExpired, setIsExpired] = useState(false);

  const calculateRemaining = useCallback(() => {
    const expiry = new Date(expiresAt).getTime();
    const now = Date.now();
    const diff = Math.max(0, Math.floor((expiry - now) / 1000));
    return diff;
  }, [expiresAt]);

  useEffect(() => {
    // Calculate initial total for progress bar
    const initial = calculateRemaining();
    setTotalSeconds(initial);
    setRemainingSeconds(initial);

    const interval = setInterval(() => {
      const remaining = calculateRemaining();
      setRemainingSeconds(remaining);

      if (remaining <= 0 && !isExpired) {
        setIsExpired(true);
        onExpire?.();
        clearInterval(interval);
      }
    }, 1000);

    return () => clearInterval(interval);
  }, [expiresAt, calculateRemaining, onExpire, isExpired]);

  const formatTime = (seconds: number): string => {
    if (seconds <= 0) return '0:00';

    const mins = Math.floor(seconds / 60);
    const secs = seconds % 60;

    if (mins >= 60) {
      const hours = Math.floor(mins / 60);
      const remainingMins = mins % 60;
      return `${hours}:${remainingMins.toString().padStart(2, '0')}:${secs.toString().padStart(2, '0')}`;
    }

    return `${mins}:${secs.toString().padStart(2, '0')}`;
  };

  const getStatusClass = () => {
    if (isExpired) return 'expired';
    if (remainingSeconds <= criticalThreshold) return 'critical';
    if (remainingSeconds <= warningThreshold) return 'warning';
    return 'normal';
  };

  const progressPercent = totalSeconds > 0 ? (remainingSeconds / totalSeconds) * 100 : 0;

  return (
    <div className={`countdown-timer ${getStatusClass()} ${className}`}>
      {showProgress && (
        <div className="countdown-progress">
          <div
            className="countdown-progress-fill"
            style={{ width: `${progressPercent}%` }}
          />
        </div>
      )}
      <span className="countdown-value">
        {isExpired ? 'EXPIRED' : formatTime(remainingSeconds)}
      </span>
      {!isExpired && remainingSeconds <= criticalThreshold && (
        <span className="countdown-pulse" />
      )}
      <style jsx>{`
        .countdown-timer {
          display: inline-flex;
          align-items: center;
          gap: 0.5rem;
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 0.875rem;
          font-weight: 600;
          position: relative;
        }

        .countdown-timer.normal .countdown-value {
          color: var(--terminal-green, #00ff41);
        }

        .countdown-timer.warning .countdown-value {
          color: var(--terminal-amber, #ffb000);
        }

        .countdown-timer.critical .countdown-value {
          color: var(--color-loss, #ff3333);
          animation: blink 0.5s ease-in-out infinite;
        }

        .countdown-timer.expired .countdown-value {
          color: var(--color-loss, #ff3333);
          opacity: 0.7;
        }

        .countdown-progress {
          width: 60px;
          height: 4px;
          background-color: var(--bg-secondary, #111111);
          border: 1px solid var(--border-color, #333333);
          overflow: hidden;
        }

        .countdown-progress-fill {
          height: 100%;
          transition: width 1s linear;
        }

        .countdown-timer.normal .countdown-progress-fill {
          background-color: var(--terminal-green, #00ff41);
        }

        .countdown-timer.warning .countdown-progress-fill {
          background-color: var(--terminal-amber, #ffb000);
        }

        .countdown-timer.critical .countdown-progress-fill {
          background-color: var(--color-loss, #ff3333);
        }

        .countdown-pulse {
          position: absolute;
          right: -8px;
          width: 6px;
          height: 6px;
          border-radius: 50%;
          background-color: var(--color-loss, #ff3333);
          animation: pulse-glow 1s ease-in-out infinite;
        }

        @keyframes blink {
          0%, 100% { opacity: 1; }
          50% { opacity: 0.5; }
        }

        @keyframes pulse-glow {
          0%, 100% {
            opacity: 1;
            box-shadow: 0 0 5px var(--color-loss, #ff3333);
          }
          50% {
            opacity: 0.5;
            box-shadow: 0 0 10px var(--color-loss, #ff3333);
          }
        }
      `}</style>
    </div>
  );
}

/**
 * CountdownDisplay - Compact countdown for inline use
 */
export function CountdownDisplay({
  seconds,
  label = 'rem',
  className = '',
}: {
  seconds: number;
  label?: string;
  className?: string;
}) {
  const formatTime = (s: number): string => {
    const mins = Math.floor(s / 60);
    const secs = s % 60;
    return `${mins}:${secs.toString().padStart(2, '0')}`;
  };

  const getColorClass = () => {
    if (seconds <= 30) return 'text-terminal-loss';
    if (seconds <= 120) return 'text-terminal-warning';
    return 'text-terminal-green';
  };

  return (
    <span className={`font-mono ${getColorClass()} ${className}`}>
      {formatTime(seconds)} {label}
    </span>
  );
}

export default CountdownTimer;
