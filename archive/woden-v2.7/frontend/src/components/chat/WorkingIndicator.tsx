'use client';

import WodenAvatar from './WodenAvatar';

interface WorkingIndicatorProps {
  statusText?: string;
}

export function WorkingIndicator({
  statusText = 'Thinking...',
}: WorkingIndicatorProps) {
  return (
    <div className="flex gap-2.5 py-2 animate-woden-fadein">
      <WodenAvatar state="thinking" />
      <div className="flex items-center gap-2.5 rounded-lg border-l-2 border-woden-accent/30 bg-woden-surface/50 px-3 py-2">
        <div className="flex gap-1">
          <span
            className="w-1.5 h-1.5 rounded-full bg-woden-accent animate-bounce"
            style={{ animationDelay: '0ms', animationDuration: '0.8s' }}
          />
          <span
            className="w-1.5 h-1.5 rounded-full bg-woden-accent animate-bounce"
            style={{ animationDelay: '150ms', animationDuration: '0.8s' }}
          />
          <span
            className="w-1.5 h-1.5 rounded-full bg-woden-accent animate-bounce"
            style={{ animationDelay: '300ms', animationDuration: '0.8s' }}
          />
        </div>
        <span className="text-sm text-woden-muted italic">{statusText}</span>
      </div>
    </div>
  );
}

export default WorkingIndicator;
