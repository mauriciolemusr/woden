'use client';

import { type ReactNode } from 'react';
import PositionsPanel from './PositionsPanel';
import WatchlistPanel from './WatchlistPanel';
import ActivityPanel from './ActivityPanel';
import SystemHealthPanel from './SystemHealthPanel';

interface PanelCardProps {
  title: string;
  children: ReactNode;
  refreshing?: boolean;
}

function PanelCard({ title, children, refreshing }: PanelCardProps) {
  return (
    <div className="flex flex-col overflow-hidden rounded-lg border border-woden-border/50 bg-woden-surface/30 backdrop-blur-sm animate-woden-fadein">
      {/* Header */}
      <div className="flex items-center justify-between border-b border-woden-border/30 px-3 py-2">
        <span className="text-[11px] font-medium uppercase tracking-wider text-woden-muted">
          {title}
        </span>
        <span
          className={`h-1.5 w-1.5 rounded-full ${
            refreshing
              ? 'bg-woden-accent animate-woden-pulse'
              : 'bg-woden-profit/60'
          }`}
        />
      </div>
      {/* Content */}
      <div className="flex-1 overflow-y-auto overflow-x-hidden p-3">
        {children}
      </div>
    </div>
  );
}

export { PanelCard };

export default function DashboardGrid() {
  return (
    <div className="flex-1 grid grid-cols-1 lg:grid-cols-2 gap-3 p-3 min-h-0 overflow-y-auto">
      <PanelCard title="Positions & PnL">
        <PositionsPanel />
      </PanelCard>
      <PanelCard title="Live Watchlist">
        <WatchlistPanel />
      </PanelCard>
      <PanelCard title="Woden Activity">
        <ActivityPanel />
      </PanelCard>
      <PanelCard title="System Health">
        <SystemHealthPanel />
      </PanelCard>
    </div>
  );
}
