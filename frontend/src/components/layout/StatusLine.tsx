'use client';

import { useEffect, useState } from 'react';
import type { ConnectionState } from '@/hooks/useWebSocket';

interface StatusLineProps {
  connectionState: ConnectionState;
  accountValue?: number;
  dailyPnL?: number;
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

export default function StatusLine({
  connectionState,
  accountValue = 48_250.0,
  dailyPnL = 312.5,
}: StatusLineProps) {
  const pnlColor = dailyPnL >= 0 ? 'text-woden-profit' : 'text-woden-loss';

  return (
    <header className="flex items-center justify-between border-b border-woden-border bg-woden-surface/60 px-4 py-1.5 text-xs font-medium text-woden-muted backdrop-blur-sm">
      <div className="flex items-center gap-4">
        <span className="rounded bg-woden-accent/15 px-1.5 py-0.5 text-woden-accent">
          SUPERVISED
        </span>
        <ConnectionDot state={connectionState} />
      </div>

      <div className="flex items-center gap-4 font-tabular">
        <span className="hidden sm:inline text-woden-text/70">
          <Clock />
        </span>
        <span className="text-woden-text">{formatCurrency(accountValue)}</span>
        <span className={pnlColor}>{formatPnL(dailyPnL)}</span>
      </div>
    </header>
  );
}
