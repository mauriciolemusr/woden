'use client';

export interface Position {
  symbol: string;
  quantity: number;
  avgCost: number;
  currentPrice: number;
  marketValue: number;
  pnl: number;
  pnlPercent: number;
}

function formatDollar(value: number): string {
  return new Intl.NumberFormat('en-US', {
    style: 'currency',
    currency: 'USD',
    minimumFractionDigits: 2,
  }).format(value);
}

function formatPercent(value: number): string {
  const sign = value >= 0 ? '+' : '';
  return `${sign}${value.toFixed(2)}%`;
}

function PnLCell({ value, formatted }: { value: number; formatted: string }) {
  const color = value >= 0 ? 'text-woden-profit' : 'text-woden-loss';
  return <span className={`${color} font-medium`}>{formatted}</span>;
}

export function PositionsTable({ positions }: { positions: Position[] }) {
  if (positions.length === 0) {
    return (
      <div className="text-woden-muted text-sm italic py-2">
        No open positions.
      </div>
    );
  }

  const totalValue = positions.reduce((sum, p) => sum + p.marketValue, 0);
  const totalPnL = positions.reduce((sum, p) => sum + p.pnl, 0);

  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm border-collapse">
        <thead>
          <tr className="text-woden-muted text-xs font-medium">
            <th className="text-left px-2 py-1.5 border-b border-woden-border">Symbol</th>
            <th className="text-right px-2 py-1.5 border-b border-woden-border">Qty</th>
            <th className="text-right px-2 py-1.5 border-b border-woden-border">Avg Cost</th>
            <th className="text-right px-2 py-1.5 border-b border-woden-border">Price</th>
            <th className="text-right px-2 py-1.5 border-b border-woden-border">Value</th>
            <th className="text-right px-2 py-1.5 border-b border-woden-border">P&L</th>
            <th className="text-right px-2 py-1.5 border-b border-woden-border">%</th>
          </tr>
        </thead>
        <tbody>
          {positions.map((p) => (
            <tr key={p.symbol} className="hover:bg-woden-surface/30 transition-colors">
              <td className="px-2 py-1.5 border-b border-woden-border/50 font-medium text-woden-text">
                {p.symbol}
              </td>
              <td className="text-right px-2 py-1.5 border-b border-woden-border/50 font-tabular">
                {p.quantity}
              </td>
              <td className="text-right px-2 py-1.5 border-b border-woden-border/50 font-tabular">
                {formatDollar(p.avgCost)}
              </td>
              <td className="text-right px-2 py-1.5 border-b border-woden-border/50 font-tabular">
                {formatDollar(p.currentPrice)}
              </td>
              <td className="text-right px-2 py-1.5 border-b border-woden-border/50 font-tabular">
                {formatDollar(p.marketValue)}
              </td>
              <td className="text-right px-2 py-1.5 border-b border-woden-border/50 font-tabular">
                <PnLCell value={p.pnl} formatted={formatDollar(p.pnl)} />
              </td>
              <td className="text-right px-2 py-1.5 border-b border-woden-border/50 font-tabular">
                <PnLCell value={p.pnlPercent} formatted={formatPercent(p.pnlPercent)} />
              </td>
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr className="font-medium text-woden-text">
            <td className="px-2 py-1.5" colSpan={4}>Total</td>
            <td className="text-right px-2 py-1.5 font-tabular">{formatDollar(totalValue)}</td>
            <td className="text-right px-2 py-1.5 font-tabular">
              <PnLCell value={totalPnL} formatted={formatDollar(totalPnL)} />
            </td>
            <td />
          </tr>
        </tfoot>
      </table>
    </div>
  );
}

export default PositionsTable;
