'use client';

import WodenAvatar from './WodenAvatar';
import type { AvatarState } from './WodenAvatar';

interface MessageBubbleProps {
  role: 'user' | 'assistant';
  content: string;
  timestamp: number;
  avatarState?: AvatarState;
}

function formatTime(ts: number): string {
  return new Date(ts).toLocaleTimeString('en-US', {
    hour: '2-digit',
    minute: '2-digit',
  });
}

export default function MessageBubble({
  role,
  content,
  timestamp,
  avatarState = 'idle',
}: MessageBubbleProps) {
  const isWoden = role === 'assistant';

  if (isWoden) {
    return (
      <div className="group flex gap-2.5 py-2 animate-woden-fadein">
        <WodenAvatar state={avatarState} />
        <div className="min-w-0 flex-1">
          <div className="mb-0.5 flex items-baseline gap-2">
            <span className="text-xs font-semibold text-woden-accent">Woden</span>
            <span className="text-[10px] text-woden-muted opacity-0 transition-opacity group-hover:opacity-100">
              {formatTime(timestamp)}
            </span>
          </div>
          <div className="rounded-lg border-l-2 border-woden-accent/50 bg-woden-surface/50 px-3 py-2 text-sm leading-relaxed text-woden-text">
            {content}
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="group flex justify-end py-2 animate-woden-fadein">
      <div className="max-w-[75%]">
        <div className="mb-0.5 flex justify-end">
          <span className="text-[10px] text-woden-muted opacity-0 transition-opacity group-hover:opacity-100">
            {formatTime(timestamp)}
          </span>
        </div>
        <div className="rounded-lg bg-woden-border/50 px-3 py-2 text-sm leading-relaxed text-woden-text">
          {content}
        </div>
      </div>
    </div>
  );
}
