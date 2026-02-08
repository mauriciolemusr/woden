'use client';

import { useEffect, useRef } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { useChatStore, type Message } from '@/stores/chatStore';
import WodenAvatar from './WodenAvatar';
import { ToolCallTree } from './ToolCallTree';
import { WorkingIndicator } from './WorkingIndicator';

function formatDollar(value: number): string {
  return new Intl.NumberFormat('en-US', {
    style: 'currency',
    currency: 'USD',
    minimumFractionDigits: 2,
  }).format(value);
}

function formatFinancialContent(content: string): string {
  // $1234.56 → $1,234.56
  let formatted = content.replace(
    /\$([0-9]+(?:,[0-9]{3})*(?:\.[0-9]{1,2})?)/g,
    (match, num) => {
      const value = parseFloat(num.replace(/,/g, ''));
      if (isNaN(value)) return match;
      return formatDollar(value);
    },
  );

  // +2.3% green, -1.5% red
  formatted = formatted.replace(
    /([+-])(\d+(?:\.\d+)?)%/g,
    (_match, sign, num) => {
      const color = sign === '+' ? 'text-woden-profit' : 'text-woden-loss';
      return `<span class="${color} font-medium font-tabular">${sign}${num}%</span>`;
    },
  );

  return formatted;
}

function formatTime(ts: number): string {
  return new Date(ts).toLocaleTimeString('en-US', {
    hour: '2-digit',
    minute: '2-digit',
  });
}

function MessageContent({ message }: { message: Message }) {
  if (message.role === 'system') {
    return (
      <div className="text-center py-2 animate-woden-fadein">
        <span className="text-xs text-woden-muted italic">
          {message.content}
        </span>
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
              <ReactMarkdown
                remarkPlugins={[remarkGfm]}
                components={{
                  p: ({ children }) => {
                    if (typeof children === 'string') {
                      const formatted = formatFinancialContent(children);
                      if (formatted !== children) {
                        return (
                          <p
                            className="mb-2 last:mb-0"
                            dangerouslySetInnerHTML={{ __html: formatted }}
                          />
                        );
                      }
                    }
                    return <p className="mb-2 last:mb-0">{children}</p>;
                  },
                  code: ({ className, children }) => {
                    const isInline = !className;
                    if (isInline) {
                      return (
                        <code className="bg-woden-bg/50 px-1.5 py-0.5 rounded text-sm text-woden-accent">
                          {children}
                        </code>
                      );
                    }
                    return (
                      <code
                        className={`block bg-woden-bg/50 p-3 rounded text-sm overflow-x-auto ${className || ''}`}
                      >
                        {children}
                      </code>
                    );
                  },
                  pre: ({ children }) => (
                    <pre className="bg-woden-bg/50 rounded-lg overflow-hidden my-2">
                      {children}
                    </pre>
                  ),
                  table: ({ children }) => (
                    <div className="overflow-x-auto my-2">
                      <table className="w-full text-sm border-collapse">
                        {children}
                      </table>
                    </div>
                  ),
                  th: ({ children }) => (
                    <th className="text-left text-woden-muted text-xs font-medium px-2 py-1.5 border-b border-woden-border">
                      {children}
                    </th>
                  ),
                  td: ({ children }) => (
                    <td className="px-2 py-1.5 border-b border-woden-border/50 font-tabular">
                      {children}
                    </td>
                  ),
                  a: ({ children, href }) => (
                    <a
                      href={href}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="text-woden-accent underline underline-offset-2 hover:text-woden-accent-dim"
                    >
                      {children}
                    </a>
                  ),
                  ul: ({ children }) => (
                    <ul className="list-disc list-inside mb-2 space-y-0.5">
                      {children}
                    </ul>
                  ),
                  ol: ({ children }) => (
                    <ol className="list-decimal list-inside mb-2 space-y-0.5">
                      {children}
                    </ol>
                  ),
                  strong: ({ children }) => (
                    <strong className="font-semibold text-woden-text">
                      {children}
                    </strong>
                  ),
                }}
              >
                {message.content}
              </ReactMarkdown>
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
