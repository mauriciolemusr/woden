'use client';

import StatusLine from './StatusLine';
import MessageBubble from '@/components/chat/MessageBubble';
import { useWebSocket } from '@/hooks/useWebSocket';

// Placeholder messages to verify layout
const PLACEHOLDER_MESSAGES = [
  {
    id: '1',
    role: 'assistant' as const,
    content: 'Good morning. Markets are open. I have my eye on a few names today — NVDA showing relative strength, META pulling back to support. The patient hunter eats.',
    timestamp: Date.now() - 300_000,
  },
  {
    id: '2',
    role: 'user' as const,
    content: 'What are you watching most closely?',
    timestamp: Date.now() - 240_000,
  },
  {
    id: '3',
    role: 'assistant' as const,
    content: 'NVDA. RSI at 58 with volume picking up into the afternoon — not overbought, but building momentum. I like the setup above $880. Would size modestly given we already hold AMD exposure.',
    timestamp: Date.now() - 180_000,
  },
];

export default function HomeClient() {
  const { connectionState } = useWebSocket();

  return (
    <div className="flex h-screen flex-col">
      {/* Status Line */}
      <StatusLine connectionState={connectionState} />

      {/* Conversation Feed */}
      <main className="flex-1 overflow-y-auto px-4 py-4">
        <div className="mx-auto max-w-2xl space-y-1">
          {PLACEHOLDER_MESSAGES.map((msg) => (
            <MessageBubble
              key={msg.id}
              role={msg.role}
              content={msg.content}
              timestamp={msg.timestamp}
            />
          ))}
        </div>
      </main>

      {/* Input Bar */}
      <footer className="border-t border-woden-border bg-woden-surface/40 px-4 py-3 backdrop-blur-sm">
        <div className="mx-auto max-w-2xl">
          <div className="flex items-end gap-2">
            <textarea
              rows={1}
              placeholder="Message Woden..."
              className="flex-1 resize-none rounded-lg border border-woden-border bg-woden-bg/50 px-3 py-2 text-sm text-woden-text placeholder:text-woden-muted/50 focus:border-woden-accent/50 focus:outline-none"
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.shiftKey) {
                  e.preventDefault();
                }
              }}
            />
            <button className="rounded-lg bg-woden-accent/20 px-3 py-2 text-sm font-medium text-woden-accent transition-colors hover:bg-woden-accent/30">
              Send
            </button>
          </div>
        </div>
      </footer>
    </div>
  );
}
