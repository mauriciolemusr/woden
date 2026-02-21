'use client';

import { usePositions } from '@/hooks/usePositions';

function formatCurrency(value: string | number): string {
  const num = typeof value === 'string' ? parseFloat(value) : value;
  if (isNaN(num)) return '$0.00';
  return new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' }).format(num);
}

function formatPercent(value: string | number): string {
  const num = typeof value === 'string' ? parseFloat(value) : value;
  if (isNaN(num)) return '0.00%';
  return `${num >= 0 ? '+' : ''}${num.toFixed(2)}%`;
}

function pnlColor(value: string | number): string {
  const num = typeof value === 'string' ? parseFloat(value) : value;
  if (isNaN(num) || num === 0) return 'text-woden-muted';
  return num > 0 ? 'text-woden-profit' : 'text-woden-loss';
}

export default function PositionsPanel() {
  const { summary, positions, loading, error } = usePositions();

  if (error) {
    return <p className="text-xs text-woden-loss">{error}</p>;
  }

  if (loading && !summary) {
    return <p className="text-xs text-woden-muted animate-woden-pulse">Loading positions...</p>;
  }

  return (
    <div className="space-y-3">
      {/* Summary row */}
      {summary && (
        <div className="grid grid-cols-3 gap-2">
          <div>
            <p className="text-[10px] uppercase tracking-wider text-woden-muted">Market Value</p>
            <p className="text-sm font-semibold font-tabular text-woden-text">
              {formatCurrency(summary.total_market_value)}
            </p>
          </div>
          <div>
            <p className="text-[10px] uppercase tracking-wider text-woden-muted">Unrealized</p>
            <p className={`text-sm font-semibold font-tabular ${pnlColor(summary.total_unrealized_pnl)}`}>
              {formatCurrency(summary.total_unrealized_pnl)}
            </p>
          </div>
          <div>
            <p className="text-[10px] uppercase tracking-wider text-woden-muted">Realized</p>
            <p className={`text-sm font-semibold font-tabular ${pnlColor(summary.total_realized_pnl)}`}>
              {formatCurrency(summary.total_realized_pnl)}
            </p>
          </div>
        </div>
      )}

      {/* Positions table */}
      {positions.length === 0 ? (
        <p className="text-xs text-woden-muted py-4 text-center">No open positions</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead>
              <tr className="border-b border-woden-border/30 text-[10px] uppercase tracking-wider text-woden-muted">
                <th className="pb-1.5 text-left font-medium">Symbol</th>
                <th className="pb-1.5 text-left font-medium">Side</th>
                <th className="pb-1.5 text-right font-medium">Qty</th>
                <th className="pb-1.5 text-right font-medium">Entry</th>
                <th className="pb-1.5 text-right font-medium">Current</th>
                <th className="pb-1.5 text-right font-medium">PnL%</th>
                <th className="pb-1.5 text-right font-medium">Stop</th>
              </tr>
            </thead>
            <tbody>
              {positions.map((pos) => (
                <tr
                  key={pos.id}
                  className="border-b border-woden-border/20 transition-colors hover:bg-woden-border/20"
                >
                  <td className="py-1.5 font-medium text-woden-text">{pos.symbol}</td>
                  <td className="py-1.5 text-woden-muted">{pos.side}</td>
                  <td className="py-1.5 text-right font-tabular text-woden-text">{pos.quantity}</td>
                  <td className="py-1.5 text-right font-tabular text-woden-muted">
                    {formatCurrency(pos.entry_price)}
                  </td>
                  <td className="py-1.5 text-right font-tabular text-woden-text">
                    {pos.current_price ? formatCurrency(pos.current_price) : '—'}
                  </td>
                  <td className={`py-1.5 text-right font-tabular ${pnlColor(pos.unrealized_pnl_percent)}`}>
                    {formatPercent(pos.unrealized_pnl_percent)}
                  </td>
                  <td className="py-1.5 text-right font-tabular text-woden-muted">
                    {pos.stop_price ? formatCurrency(pos.stop_price) : '—'}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
