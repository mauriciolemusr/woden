'use client';

import { useEffect, useRef } from 'react';
import { useActivityLog } from '@/hooks/useActivityLog';

const CATEGORY_STYLES: Record<string, string> = {
  trading: 'bg-woden-accent/20 text-woden-accent',
  system: 'bg-woden-border/60 text-woden-muted',
  broker: 'bg-blue-500/20 text-blue-400',
  ai: 'bg-purple-500/20 text-purple-400',
  persona: 'bg-purple-500/20 text-purple-400',
  messaging: 'bg-emerald-500/20 text-emerald-400',
  audit: 'bg-woden-loss/20 text-woden-loss',
};

function categoryStyle(category: string): string {
  return CATEGORY_STYLES[category.toLowerCase()] ?? CATEGORY_STYLES.system;
}

function formatTime(ts: string): string {
  try {
    return new Date(ts).toLocaleTimeString('en-US', {
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
      hour12: false,
    });
  } catch {
    return '';
  }
}

export default function ActivityPanel() {
  const { logs, loading, error } = useActivityLog();
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [logs]);

  if (error) {
    return <p className="text-xs text-woden-loss">{error}</p>;
  }

  if (loading && logs.length === 0) {
    return <p className="text-xs text-woden-muted animate-woden-pulse">Loading activity...</p>;
  }

  if (logs.length === 0) {
    return <p className="text-xs text-woden-muted py-4 text-center">No recent activity</p>;
  }

  // Show oldest first so new entries appear at bottom
  const chronological = [...logs].reverse();

  return (
    <div className="space-y-1">
      {chronological.map((entry) => (
        <div
          key={entry.id}
          className="flex items-start gap-2 rounded px-1.5 py-1 text-xs animate-woden-fadein"
        >
          <span className="shrink-0 font-tabular text-[10px] text-woden-muted leading-5">
            {formatTime(entry.timestamp)}
          </span>
          <span
            className={`shrink-0 rounded-full px-1.5 py-0.5 text-[9px] font-medium uppercase leading-none ${categoryStyle(entry.category)}`}
          >
            {entry.category}
          </span>
          <span className="text-woden-text/80 leading-5 break-words min-w-0">
            {entry.message}
          </span>
        </div>
      ))}
      <div ref={bottomRef} />
    </div>
  );
}
