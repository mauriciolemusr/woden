'use client';

import { useWatchlistData } from '@/hooks/useWatchlistData';

function formatPrice(value: number): string {
  return new Intl.NumberFormat('en-US', {
    style: 'currency',
    currency: 'USD',
    minimumFractionDigits: 2,
  }).format(value);
}

function formatChange(value: number | null): string {
  if (value == null) return '—';
  return `${value >= 0 ? '+' : ''}${value.toFixed(2)}`;
}

function formatChangePercent(value: number | null): string {
  if (value == null) return '';
  return `${value >= 0 ? '+' : ''}${value.toFixed(2)}%`;
}

function changeColor(value: number | null): string {
  if (value == null || value === 0) return 'text-woden-muted';
  return value > 0 ? 'text-woden-profit' : 'text-woden-loss';
}

function Arrow({ value }: { value: number | null }) {
  if (value == null || value === 0) return null;
  return (
    <span className={`text-[10px] ${changeColor(value)}`}>
      {value > 0 ? '\u25B2' : '\u25BC'}
    </span>
  );
}

export default function WatchlistPanel() {
  const { quotes, loading, error } = useWatchlistData();

  if (error) {
    return <p className="text-xs text-woden-loss">{error}</p>;
  }

  if (loading && quotes.length === 0) {
    return <p className="text-xs text-woden-muted animate-woden-pulse">Loading watchlist...</p>;
  }

  if (quotes.length === 0) {
    return (
      <p className="text-xs text-woden-muted py-4 text-center">
        Watchlist empty &mdash; ask Woden to add tickers
      </p>
    );
  }

  return (
    <div className="space-y-0.5">
      {quotes.map((q) => (
        <div
          key={q.symbol}
          className="flex items-center justify-between rounded px-2 py-1.5 transition-colors hover:bg-woden-border/20"
        >
          <span className="text-xs font-medium text-woden-text">{q.symbol}</span>
          <div className="flex items-center gap-3">
            <span className="text-xs font-tabular text-woden-text">
              {formatPrice(q.last_price)}
            </span>
            <div className="flex items-center gap-1 min-w-[80px] justify-end">
              <Arrow value={q.change} />
              <span className={`text-xs font-tabular ${changeColor(q.change)}`}>
                {formatChange(q.change)}
              </span>
              <span className={`text-[10px] font-tabular ${changeColor(q.change_percent)}`}>
                {formatChangePercent(q.change_percent)}
              </span>
            </div>
          </div>
        </div>
      ))}
    </div>
  );
}
