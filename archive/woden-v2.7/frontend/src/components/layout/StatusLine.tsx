'use client';

import { useEffect, useState } from 'react';
import type { ConnectionState } from '@/hooks/useWebSocket';
import { useUIStore } from '@/stores/uiStore';

interface StatusLineProps {
  connectionState: ConnectionState;
  accountValue?: number | null;
  dailyPnL?: number | null;
}

function formatCurrency(value: number): string {
  return value.toLocaleString('en-US', {
    style: 'currency',
    currency: 'USD',
    minimumFractionDigits: 2,
  });
}

function formatPnL(value: number): string {
  const sign = value >= 0 ? '+' : '';
  return sign + formatCurrency(value);
}

function Clock() {
  const [time, setTime] = useState('');

  useEffect(() => {
    function update() {
      setTime(
        new Date().toLocaleTimeString('en-US', {
          hour: '2-digit',
          minute: '2-digit',
          timeZoneName: 'short',
        })
      );
    }
    update();
    const id = setInterval(update, 10_000);
    return () => clearInterval(id);
  }, []);

  if (!time) return null;
  return <span>{time}</span>;
}

function ConnectionDot({ state }: { state: ConnectionState }) {
  const color =
    state === 'connected'
      ? 'bg-woden-profit'
      : state === 'reconnecting'
        ? 'bg-yellow-400'
        : 'bg-woden-loss';

  const label =
    state === 'connected'
      ? 'Connected'
      : state === 'reconnecting'
        ? 'Reconnecting'
        : 'Disconnected';

  return (
    <span className="flex items-center gap-1.5">
      <span className={`inline-block h-1.5 w-1.5 rounded-full ${color}`} />
      <span className="hidden sm:inline">{label}</span>
    </span>
  );
}

function BrokerDot() {
  const brokerStatus = useUIStore((s) => s.brokerStatus);

  const color =
    brokerStatus === 'connected'
      ? 'bg-woden-profit'
      : brokerStatus === 'checking'
        ? 'bg-yellow-400'
        : 'bg-woden-muted';

  const label =
    brokerStatus === 'connected'
      ? 'Broker'
      : brokerStatus === 'checking'
        ? 'Broker checking'
        : 'Broker offline';

  return (
    <span className="flex items-center gap-1.5" title={label}>
      <span className={`inline-block h-1.5 w-1.5 rounded-full ${color}`} />
      <span className="hidden sm:inline">{label}</span>
    </span>
  );
}

function GearIcon({ className }: { className?: string }) {
  return (
    <svg
      className={className}
      width="14"
      height="14"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z" />
      <circle cx="12" cy="12" r="3" />
    </svg>
  );
}

export default function StatusLine({
  connectionState,
  accountValue = null,
  dailyPnL = null,
}: StatusLineProps) {
  const pnlColor = dailyPnL == null || dailyPnL >= 0 ? 'text-woden-profit' : 'text-woden-loss';
  const openSettings = useUIStore((s) => s.openSettings);

  return (
    <header className="flex items-center justify-between border-b border-woden-border bg-woden-surface/60 px-4 py-1.5 text-xs font-medium text-woden-muted backdrop-blur-sm">
      <div className="flex items-center gap-4">
        <span className="rounded bg-woden-accent/15 px-1.5 py-0.5 text-woden-accent">
          SUPERVISED
        </span>
        <button
          onClick={openSettings}
          className="rounded p-1 text-woden-muted transition-colors hover:bg-woden-border/50 hover:text-woden-accent"
          title="Settings"
        >
          <GearIcon />
        </button>
        <ConnectionDot state={connectionState} />
        <BrokerDot />
      </div>

      <div className="flex items-center gap-4 font-tabular">
        <span className="hidden sm:inline text-woden-text/70">
          <Clock />
        </span>
        <span className="text-woden-text">
          {accountValue != null ? formatCurrency(accountValue) : '—'}
        </span>
        <span className={pnlColor}>
          {dailyPnL != null ? formatPnL(dailyPnL) : '—'}
        </span>
      </div>
    </header>
  );
}
