'use client';

export type AvatarState = 'idle' | 'thinking' | 'confident' | 'concerned';

interface WodenAvatarProps {
  state?: AvatarState;
  size?: 'sm' | 'md';
}

// Ansuz rune (knowledge / Odin) as an SVG path
function RuneIcon({ className }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.8}
      strokeLinecap="round"
      strokeLinejoin="round"
      className={className}
    >
      {/* Ansuz rune - vertical staff with two angled branches */}
      <line x1="8" y1="4" x2="8" y2="20" />
      <line x1="8" y1="7" x2="16" y2="11" />
      <line x1="8" y1="13" x2="16" y2="17" />
    </svg>
  );
}

export default function WodenAvatar({ state = 'idle', size = 'sm' }: WodenAvatarProps) {
  const dim = size === 'sm' ? 'h-7 w-7' : 'h-9 w-9';
  const iconDim = size === 'sm' ? 'h-4 w-4' : 'h-5 w-5';

  const stateClasses: Record<AvatarState, string> = {
    idle: 'border-woden-accent/40 text-woden-accent',
    thinking: 'border-woden-accent/60 text-woden-accent animate-woden-pulse',
    confident: 'border-woden-accent text-woden-accent shadow-[0_0_8px_rgba(212,165,116,0.35)]',
    concerned: 'border-woden-muted/50 text-woden-muted',
  };

  return (
    <div
      className={`${dim} flex shrink-0 items-center justify-center rounded-full border ${stateClasses[state]} bg-woden-surface transition-all`}
    >
      <RuneIcon className={iconDim} />
    </div>
  );
}
