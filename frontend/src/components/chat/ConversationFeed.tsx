'use client';

import { useEffect, useRef } from 'react';
import nextDynamic from 'next/dynamic';
import { useChatStore, type Message } from '@/stores/chatStore';
import WodenAvatar from './WodenAvatar';
import { ToolCallTree } from './ToolCallTree';
import { WorkingIndicator } from './WorkingIndicator';

const MarkdownContent = nextDynamic(() => import('./MarkdownContent'), {
  ssr: false,
  loading: () => <span className="text-woden-muted">...</span>,
});

function formatTime(ts: number): string {
  return new Date(ts).toLocaleTimeString('en-US', {
    hour: '2-digit',
    minute: '2-digit',
  });
}

function MessageContent({ message }: { message: Message }) {
  if (message.role === 'system') {
    const isError = message.messageType === 'error';
    return (
      <div className="py-2 animate-woden-fadein max-w-4xl mx-auto">
        <div
          className={`rounded-lg px-4 py-2.5 text-xs ${
            isError
              ? 'bg-woden-loss/10 border border-woden-loss/30 text-woden-loss'
              : 'bg-woden-surface/40 border border-woden-border/50 text-woden-muted'
          }`}
        >
          <div className="prose-woden text-xs">
            <MarkdownContent content={message.content} variant="system" />
          </div>
        </div>
      </div>
    );
  }

  const isAssistant = message.role === 'assistant';
  const hasActiveTools = message.toolCalls?.some((tc) => tc.status === 'running');

  if (isAssistant) {
    return (
      <div className="group flex gap-2.5 py-2 animate-woden-fadein">
        <WodenAvatar state={hasActiveTools ? 'thinking' : 'idle'} />
        <div className="min-w-0 flex-1 max-w-[85%]">
          <div className="mb-0.5 flex items-baseline gap-2">
            <span className="text-xs font-semibold text-woden-accent">Woden</span>
            <span className="text-[10px] text-woden-muted opacity-0 transition-opacity group-hover:opacity-100">
              {formatTime(message.createdAt)}
            </span>
          </div>
          <div className="rounded-lg border-l-2 border-woden-accent/50 bg-woden-surface/50 px-3 py-2 text-sm leading-relaxed">
            <div className="prose-woden">
              <MarkdownContent content={message.content} variant="assistant" />
            </div>

            {message.toolCalls && message.toolCalls.length > 0 && (
              <ToolCallTree toolCalls={message.toolCalls} />
            )}
          </div>
        </div>
      </div>
    );
  }

  // User message
  return (
    <div className="group flex justify-end py-2 animate-woden-fadein">
      <div className="max-w-[75%]">
        <div className="mb-0.5 flex justify-end">
          <span className="text-[10px] text-woden-muted opacity-0 transition-opacity group-hover:opacity-100">
            {formatTime(message.createdAt)}
          </span>
        </div>
        <div className="rounded-lg bg-woden-border/50 px-3 py-2 text-sm leading-relaxed text-woden-text whitespace-pre-wrap">
          {message.content}
        </div>
      </div>
    </div>
  );
}

export function ConversationFeed() {
  const messages = useChatStore((s) => s.messages);
  const isLoading = useChatStore((s) => s.isLoading);
  const fetchHistory = useChatStore((s) => s.fetchHistory);
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    fetchHistory();
  }, [fetchHistory]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, isLoading]);

  return (
    <div className="flex-1 overflow-y-auto px-4 py-6 space-y-1">
      {messages.length === 0 && !isLoading && (
        <div className="flex items-center justify-center h-full">
          <div className="text-center space-y-3">
            <WodenAvatar state="idle" size="md" />
            <p className="text-woden-muted text-sm">
              The patient hunter eats.
            </p>
          </div>
        </div>
      )}

      {messages.map((message) => (
        <MessageContent key={message.id} message={message} />
      ))}

      {isLoading && <WorkingIndicator />}

      <div ref={bottomRef} />
    </div>
  );
}

export default ConversationFeed;
